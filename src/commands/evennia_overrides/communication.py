"""Evennia command overrides for communication."""

from __future__ import annotations

from typing import Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from evennia import Command
from evennia.accounts.models import AccountDB

from actions.definitions.communication import (
    EmitAction,
    MutterAction,
    OOCSayAction,
    PemitAction,
    PoseAction,
    SayAction,
    WhisperAction,
)
from actions.errors import not_found
from actions.types import ActionRef
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.frontend import FrontendMetadataMixin
from commands.frontend_types import UsageEntry
from commands.parsing import parse_targets_from_text
from commands.syntax.forms import Form
from commands.utils.argsplit import split_bracketed_prefix
from world.scenes.place_models import Place
from world.scenes.real_person import objects_for_page
from world.species.models import Language

_CMD_ALL_LOCK = "cmd:all()"
_SWITCH_REFLECT = "reflect"


def _flag_page_contact(sender_char: object, target_char: object) -> None:
    """Fire BlockContactFlag for a page from a blocked player to the blocker (#1278/#2088).

    Page is OOC (no scene); ``BlockContactFlag.scene`` is nullable. The service
    no-ops when no active block exists, and dedupes per (blocker, blocked, scene=None).
    """
    if sender_char is None or target_char is None:
        return
    try:
        initiator_persona = sender_char.sheet_data.primary_persona
        target_persona = target_char.sheet_data.primary_persona
    except (AttributeError, ObjectDoesNotExist):
        return
    if initiator_persona is None or target_persona is None:
        return
    from world.scenes.block_services import flag_blocked_contact_attempt  # noqa: PLC0415

    flag_blocked_contact_attempt(
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        scene=None,
    )


def _page_persona(char: object) -> object | None:
    """The persona a page is attributed to: the character's primary face, or None.

    A page is OOC, so the face is the character's own (the same identity the
    mute and block checks read), never a mask.
    """
    try:
        return char.sheet_data.primary_persona
    except (AttributeError, ObjectDoesNotExist):
        return None


def _page_frame(text: str, correspondent: object | None, *, outgoing: bool = False) -> tuple:
    """A page line in Evennia's tuple form, typed ``page`` for the web client (#4129).

    The web client sorts the line as a page by ``type`` and lists it in the
    rail under its correspondent by ``from_persona_id``/``from_name``: the
    sender on the line a character receives, the recipient on the sender's own
    echo (``outgoing``), so both sides of one exchange sit under one row. Telnet
    ignores the dict. Without a resolvable correspondent the line is still
    typed, so it still sorts as a page; it just joins no row.
    """
    kwargs: dict[str, object] = {"type": "page"}
    if correspondent is not None:
        kwargs["from_persona_id"] = correspondent.pk
        kwargs["from_name"] = correspondent.name
    if outgoing:
        kwargs["outgoing"] = True
    return (text, kwargs)


def _ooc_muted_by(*, receiver_account: object, sender_char: object) -> bool:
    """True if the receiver has OOC-muted the sender's active persona (#2087).

    Page delivery check: if the receiver muted the sender's OOC, the page is
    silently dropped (the muter chose not to see this persona's OOC content).
    """
    try:
        sender_persona = sender_char.sheet_data.primary_persona
    except (AttributeError, ObjectDoesNotExist):
        return False
    if sender_persona is None:
        return False
    from world.scenes.mute_services import ooc_muted_persona_ids_for_viewer  # noqa: PLC0415

    muted_ids = ooc_muted_persona_ids_for_viewer(viewer_account=receiver_account)
    return sender_persona.pk in muted_ids


def _account_blocked_for_page(*, sender_char: object, receiver_account: object) -> bool:
    """True if an active account-level Block sits between the sender and receiver (#2996).

    Page delivery upgrade (Decision 2): a blocked pair's pages are now delivered-suppressed,
    not merely flagged — this reuses the exact drop mechanism ``_ooc_muted_by`` already uses
    (the caller skips only the recipient's ``character.msg`` call; the sender's own surface,
    INCLUDING the existing ``_flag_page_contact`` staff signal below, stays byte-identical
    write-then-filter, never skip-the-write).
    """
    try:
        sender_player = sender_char.sheet_data.roster_entry.current_tenure.player_data
    except (AttributeError, ObjectDoesNotExist):
        return False
    if sender_player is None:
        return False
    try:
        receiver_player = receiver_account.player_data
    except AttributeError:
        return False

    from world.scenes.block_services import account_block_active  # noqa: PLC0415

    return account_block_active(player_a=sender_player, player_b=receiver_player)


class _ScenePrefixed(ArxCommand):
    """The commands whose line may open with the ``@Nyx,@Bob`` target list: ``say``, ``pose``,
    ``tt`` and ``emit``.

    The words are one Text input, the rest of the line, so a clause word in them is never read as
    one. The list is taken off the front afterwards, by ``parse_targets_from_text``, which
    ``src/commands/CLAUDE.md`` describes: a leading ``@@`` is the escape, and a list is stripped
    even when no name in it resolves.
    """

    def parse_forms(self) -> tuple[ActionRef, dict[str, Any]]:
        ref, kwargs = super().parse_forms()
        text = kwargs.get("text")
        if text:
            remaining, targets = parse_targets_from_text(
                text, self.caller.location, viewer=self.caller
            )
            kwargs["text"] = remaining or text
            if targets:
                kwargs["targets"] = targets
        return ref, kwargs


class CmdSay(_ScenePrefixed):
    """Speak aloud to the room.

    A leading ``(tongue)`` says just this line in that language; a leading ``@Nyx,@Bob`` directs
    the line to them.
    """

    key = "say"
    locks = _CMD_ALL_LOCK
    action = SayAction()
    forms = (Form("<text>", SayAction),)

    def parse_forms(self) -> tuple[ActionRef, dict[str, Any]]:
        # A per-say language tag (#2993) comes before the target list: "(tongue) rest of the
        # line" switches just this one utterance's language without touching the default.
        tag_match = split_bracketed_prefix((self.args or "").strip(), "(", ")")
        if tag_match is None:
            return super().parse_forms()
        tongue_name, rest = tag_match
        language = Language.objects.filter(name__iexact=tongue_name).first()
        if language is None:
            raise CommandError(not_found(tongue_name).user_message)
        self.args = rest
        ref, kwargs = super().parse_forms()
        kwargs["language_id"] = language.pk
        return ref, kwargs


class CmdOOC(ArxCommand):
    """Speak out of character to the room.

    Everyone here sees "<OOC> Name says: <message>": for anything that is
    not your character talking, like a hello, a question about the scene or
    a call for a GM.
    """

    key = "ooc"
    locks = _CMD_ALL_LOCK
    action = OOCSayAction()
    forms = (Form("<text>", OOCSayAction),)


class CmdWhisper(ArxCommand):
    """Whisper something to a target."""

    key = "whisper"
    locks = _CMD_ALL_LOCK
    action = WhisperAction()
    forms = (Form("<target>=<text>", WhisperAction),)


def _not_online(charname: str) -> str:
    """The one line for a player who cannot be paged, whether away or hidden (#1463)."""
    return f"Character '{charname}' is not online."


class CmdPage(FrontendMetadataMixin, Command):  # ty: ignore[invalid-base] # noqa: COMMAND_FORMS - an account command with no action
    """Send a private message to the player of a character."""

    usage: ClassVar[list[UsageEntry]] = [
        {
            "prompt": "page character=message",
            "params_schema": {
                "character": {
                    "type": "string",
                    "widget": "character-search",
                    "options_endpoint": "/api/characters/online/",
                },
                "message": {"type": "string"},
            },
        },
    ]

    key = "page"
    locks = _CMD_ALL_LOCK
    help_category = "Account"

    def _resolve_target(self, charname: str) -> Any | None:
        """Resolve *charname* to a rostered character, messaging the caller on any miss."""
        characters = objects_for_page(charname)
        if not characters:
            self.caller.msg(f"Could not find character '{charname}'.")
            return None
        if len(characters) > 1:
            self.caller.msg(f"Multiple characters found matching '{charname}'.")
            return None
        character = characters[0]
        try:
            _ = character.sheet_data.roster_entry
        except ObjectDoesNotExist:
            self.caller.msg(f"Character '{charname}' is not on the roster.")
            return None
        return character

    def _quiet_mode_refusal(
        self, sender_char: object | None, character: Any, account: Any, charname: str
    ) -> str | None:
        """Quiet-mode (#1463) reach gating, both directions, keyed off the account↔account
        allowlist. CmdPage sits in the AccountCmdSet, but a player typing it through a
        puppet reaches here with the character as ``self.caller`` (only a session with no
        puppet gives the account), so the allowlist is keyed off the caller's account either
        way (#3657: compared by the character's pk, no allow-list ever matched, and a hidden
        player was unreachable to the very people they had allowed). The per-character
        hidden flag is read on the sender's puppet and on the resolved target.
        """
        from world.scenes.presence import (  # noqa: PLC0415
            account_on_allowlist,
            character_appears_offline,
        )

        sender_account = self._sender_account()
        # (a) A hidden character can only page people on their own allowlist — so they never
        #     strand a non-whitelisted friend who then can't reply (the friend would just see
        #     "offline"). Self-explaining refusal, since the sender may have forgotten.
        if (
            sender_char is not None
            and character_appears_offline(sender_char)
            and not account_on_allowlist(owner_account=sender_account, viewer_account=account)
        ):
            return (
                "You're hidden (appearing offline), so you can only page people on your "
                "allowlist. Use 'online' to come back online first."
            )
        # (b) A hidden target is unreachable to anyone off their allowlist — the SAME message
        #     as if they were simply offline, so quiet mode never leaks.
        if character_appears_offline(character) and not account_on_allowlist(
            owner_account=account, viewer_account=sender_account
        ):
            return _not_online(charname)
        return None

    def _sender_account(self) -> Any:
        return self.caller if isinstance(self.caller, AccountDB) else self.caller.account

    def _reads_as_away(self, character: Any, sender_char: Any, *, dropped: bool) -> bool:
        """Whether the sender is told that ``character`` is not online.

        So they are when no session plays them. A ``dropped`` page, one that a block or a mute
        keeps from them, is one they never learn of, so its answer says no more than ``who``
        does: they read as away while they are concealed, or wear a face that the sender has
        not traced to them.
        """
        from world.roster.services.presence import session_count  # noqa: PLC0415
        from world.scenes.persona_display import identity_revealed_to_viewer  # noqa: PLC0415
        from world.scenes.presence import who_listing  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        if not session_count(character):
            return True
        if not dropped:
            return False
        worn = active_persona_for_sheet(character.sheet_data)
        shown = {entry.persona_id for entry in who_listing(self._sender_account())}
        return worn.pk not in shown or not identity_revealed_to_viewer(
            worn, viewer_sheet=sender_char.sheet_data
        )

    def func(self) -> None:
        """Execute the page command."""
        if not self.args or "=" not in self.args:
            self.caller.msg("Usage: page <character>=<message>")
            return

        charname, text = [part.strip() for part in self.args.split("=", 1)]
        if not charname or not text:
            self.caller.msg("Usage: page <character>=<message>")
            return

        character = self._resolve_target(charname)
        if character is None:
            return

        account = character.active_account
        if not account:
            self.caller.msg(f"Character '{charname}' has no active player.")
            return

        # Suppression justified: Evennia cmdhandler sets .session at runtime.
        session = getattr(self, "session", None)  # noqa: GETATTR_LITERAL
        sender_char = session.puppet if session is not None else None
        if sender_char is None and not isinstance(self.caller, AccountDB):
            # Typed through a character with no session on the line (#3657): the
            # character is the sender, and the block and mute checks below need it.
            sender_char = self.caller
        refusal = self._quiet_mode_refusal(sender_char, character, account, charname)
        if refusal is not None:
            self.caller.msg(refusal)
            return

        # #2996 Decision 2 — an account-level block upgrades page delivery from flag-only to
        # delivered-suppressed: the recipient never receives it, but the sender's own surface
        # (including the staff-flagging below) stays unchanged. Reuses the #2087 OOC-mute drop
        # mechanism (skip only the recipient's character.msg call).
        blocked = sender_char is not None and _account_blocked_for_page(
            sender_char=sender_char, receiver_account=account
        )

        # #2087 — OOC mute: if the receiving account has OOC-muted the sender's persona,
        # silently drop the page too (the muter chose not to see this persona's OOC content).
        muted = sender_char is not None and _ooc_muted_by(
            receiver_account=account, sender_char=sender_char
        )

        if self._reads_as_away(character, sender_char, dropped=blocked or muted):
            # Nothing is delivered, so nothing may read as sent. The same words as for a hidden
            # player. The attempt still reaches staff as below.
            self.caller.msg(_not_online(charname))
            _flag_page_contact(sender_char, character)
            return

        echo = _page_frame(
            f"You page {character.key}: {text}", _page_persona(character), outgoing=True
        )
        if blocked or muted:
            self.caller.msg(echo)
        else:
            character.msg(
                _page_frame(f"{self.caller.key} pages: {text}", _page_persona(sender_char))
            )
            self.caller.msg(echo)

        # #1278/#2088 — flag circumvention: a blocked player paging the blocker via
        # another identity. OOC (no scene); the service no-ops when no active block
        # exists, and dedupes per (blocker, blocked, scene=None). Fires regardless of the
        # blocked/muted branch above — the sender's surface (including this staff signal)
        # is never changed by suppression (#2996).
        _flag_page_contact(sender_char, character)


class CmdTabletalk(_ScenePrefixed):
    """Send a message to everyone at your current place (table, corner, etc.).

    A leading ``@Nyx,@Bob`` directs the line to them.
    """

    key = "tt"
    aliases: ClassVar[list[str]] = ["tabletalk"]
    locks = _CMD_ALL_LOCK
    action = PoseAction()
    forms = (Form("<text>", PoseAction),)

    def parse_forms(self) -> tuple[ActionRef, dict[str, Any]]:
        ref, kwargs = super().parse_forms()
        if not kwargs.get("text"):
            msg = "Tabletalk what?"
            raise CommandError(msg)
        place = self._get_current_place()
        if place is None:
            msg = "You are not at a place. Join one first."
            raise CommandError(msg)
        return ref, {**kwargs, "place": place}

    def _get_current_place(self) -> Place | None:
        """Get the place the character is currently at, under the face they wear (#5774)."""
        from world.scenes.action_services import current_place_for  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        try:
            persona = active_persona_for_sheet(self.caller.sheet_data)
        except (AttributeError, ObjectDoesNotExist):
            return None
        return current_place_for(persona)


class CmdPose(_ScenePrefixed):
    """Pose an action to the room; the actor's name opens the line (#3858).

    Traditional MUSH convention: ``emote`` is an alias for pose (name-prefixed).
    Use ``emit`` for raw text with no automatic name prefix.

    ``pose/reflect <deed or resonance>:<choice>=<text>`` poses ``<text>`` and records that it
    reflects on a deed (the number ``reflect`` lists), on the resonance unsettling you (its
    name), embracing or disowning it, or on the Mire you carry for a Sinner (``mire:`` and their
    name), absolving, condemning or succumbing to it. The room sees only the pose.

    ``pose/entreat <sineater>:<units>=<text>`` poses ``<text>`` and asks your Sineater to take
    on that many units of your sins. ``pose/sineat <sinner>:<units>=<text>`` poses ``<text>``
    and performs Sineating for the Sinner whose plea waits (``sineater pleas``), taking on that
    many of the units offered, and rolls for it. A pose carries one of these, and the room sees
    only the pose.

    ``pose/reach <resonance>=<text>`` poses ``<text>`` and names the resonance the pose reaches
    for, one you hold or not. When someone endorses the pose, that is the resonance they
    confirm. With ``:<act number>`` it marks that act from your ``acts`` list instead: the
    resonance grows at once. It stands alone: it combines with no other switch.
    """

    key = "pose"
    aliases: ClassVar[list[str]] = ["emote"]
    locks = _CMD_ALL_LOCK
    action = PoseAction()
    # An attachment is a switch and a pair: the thing and its second half joined by a colon, so
    # ``pose/reflect 3:embrace=<text>`` and ``pose/entreat Bob:2=<text>``.
    forms = (
        Form("<reach>=<text>", PoseAction, sub_verb="reach"),
        Form("<reflection>=<text>", PoseAction, sub_verb="reflect"),
        Form("<entreat>=<text>", PoseAction, sub_verb="entreat"),
        Form("<sineat>=<text>", PoseAction, sub_verb="sineat"),
        Form("<text>", PoseAction),
    )


class CmdMutter(ArxCommand):
    """Mutter to specific listeners; the room catches a fragment (#905).

    ``mutter <name>[,<name>...]=<text>``
    """

    key = "mutter"
    locks = _CMD_ALL_LOCK
    action = MutterAction()
    forms = (Form("<receivers>=<text>", MutterAction),)


class CmdPemit(ArxCommand):
    """GM private narrative emit to specific characters (#906).

    Delivers GM narration only to the listed characters; the persisted
    interaction is receiver-scoped, so nobody else (or the log) sees more
    than the receivers heard. Works in and out of scenes.

    Requires STARTING-tier GM trust or higher (or staff) -- gated by
    ``PemitAction``'s ``MinimumGMLevelPrerequisite`` (#2117). The command
    lock is ``cmd:all()``; real authorization lives entirely in the Action.

    ``prompt=<id>`` (#4101) links the delivered line to the named GM prompt
    (``gm prompts``) as the narration that covers it -- see
    ``world.gm.prompt_services`` for the linking/closing rules.
    """

    key = "pemit"
    locks = _CMD_ALL_LOCK
    action = PemitAction()
    forms = (Form("<receivers>=<text>", PemitAction),)


class CmdEmit(_ScenePrefixed):
    """Emit raw text to the room (no character name prepended).

    Classic MUSH emit: the text appears as-is. The interaction metadata
    still records who wrote it, but the content has no automatic prefix.

    ``prompt=<id>`` (#4101) links the delivered line to the named GM prompt
    (``gm prompts``) as the narration that covers it -- see
    ``world.gm.prompt_services`` for the linking/closing rules.
    """

    key = "emit"
    locks = _CMD_ALL_LOCK
    action = EmitAction()
    forms = (Form("<text>", EmitAction),)

    def parse_forms(self) -> tuple[ActionRef, dict[str, Any]]:
        ref, kwargs = super(_ScenePrefixed, self).parse_forms()
        text = kwargs.get("text")
        # A line that narrates a prompt is raw text, never directed at a list.
        if text and kwargs.get("prompt") is None:
            remaining, targets = parse_targets_from_text(
                text, self.caller.location, viewer=self.caller
            )
            kwargs["text"] = remaining or text
            if targets:
                kwargs["targets"] = targets
        return ref, kwargs
