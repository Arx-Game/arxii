"""Evennia command overrides for communication."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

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

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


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

    To say one line in another language, start it with the language in parentheses, such as
    '(tongue)'. To direct a line to people, start it with their names, as in '@Nyx,@Bob'.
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

    Everyone here sees "<OOC> Name says: <message>". Use it for anything that is not your
    character talking, such as a hello, a question about the scene or a call for a GM.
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


class CmdPage(FrontendMetadataMixin, Command):  # ty: ignore[invalid-base] # noqa: COMMAND_FORMS - an account command with no action
    """
    Send a private message to the player of a character.

    Usage:
      page <character>=<message>
    """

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

    def _quiet_mode_refusal(self, sender_char: object | None, account: Any) -> str | None:
        """A hidden character can only page people on their own allowlist (#1463), so they
        never strand a friend who then cannot reply. The refusal explains itself, since the
        sender may have forgotten.

        CmdPage sits in the AccountCmdSet, but a player typing it through a puppet reaches here
        with the character as ``self.caller`` (only a session with no puppet gives the
        account), so the allowlist is keyed off the caller's account either way (#3657).
        """
        from world.scenes.presence import (  # noqa: PLC0415
            account_on_allowlist,
            character_appears_offline,
        )

        if (
            sender_char is not None
            and character_appears_offline(sender_char)
            and not account_on_allowlist(
                owner_account=self._sender_account(), viewer_account=account
            )
        ):
            return (
                "You're hidden (appearing offline), so you can only page people on your "
                "allowlist. Use 'online' to come back online first."
            )
        return None

    def _sender_account(self) -> Any:
        return self.caller if isinstance(self.caller, AccountDB) else self.caller.account

    def _hides_in_quiet_mode(self, character: Any, account: Any) -> bool:
        """Whether the target appears offline and has not allowed the sender (#1463)."""
        from world.scenes.presence import (  # noqa: PLC0415
            account_on_allowlist,
            character_appears_offline,
        )

        return character_appears_offline(character) and not account_on_allowlist(
            owner_account=account, viewer_account=self._sender_account()
        )

    def _seems_online(self, character: Any, sender_char: Any) -> bool:
        """Whether the sender can tell that ``character`` is in the game.

        Not while no session plays them, while they are concealed from the sender, or while
        they wear a face that the sender has not traced to them.
        """
        from world.conditions.services import can_perceive, is_concealed  # noqa: PLC0415
        from world.roster.services.presence import session_count  # noqa: PLC0415
        from world.scenes.persona_display import identity_revealed_to_viewer  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        if not session_count(character):
            return False
        if is_concealed(character) and not (sender_char and can_perceive(sender_char, character)):
            return False
        return identity_revealed_to_viewer(
            active_persona_for_sheet(character.sheet_data),
            viewer_sheet=sender_char.character_sheet if sender_char else None,
        )

    def _page_sender(self) -> ObjectDB | None:
        # Suppression justified: Evennia cmdhandler sets .session at runtime.
        session = getattr(self, "session", None)  # noqa: GETATTR_LITERAL
        sender_char = session.puppet if session is not None else None
        if sender_char is None and not isinstance(self.caller, AccountDB):
            # Typed through a character with no session on the line (#3657): the
            # character is the sender, and the block and mute checks below need it.
            sender_char = self.caller
        return sender_char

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

        sender_char = self._page_sender()
        refusal = self._quiet_mode_refusal(sender_char, account)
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

        appears_offline = self._hides_in_quiet_mode(character, account)

        if not (blocked or muted or appears_offline):
            character.msg(
                _page_frame(f"{self.caller.key} pages: {text}", _page_persona(sender_char))
            )
        self.caller.msg(
            _page_frame(
                f"You page {character.key}: {text}", _page_persona(character), outgoing=True
            )
        )
        # Said from what the sender can see and from nothing else. One line serves whoever is
        # away, hidden or in quiet mode, whether the page was delivered or held back: any
        # difference would tell the sender which it was.
        if appears_offline or not self._seems_online(character, sender_char):
            self.caller.msg(f"{character.key} does not seem to be online. This may not reach them.")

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
        from world.scenes.place_services import current_place_for  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        try:
            persona = active_persona_for_sheet(self.caller.sheet_data)
        except (AttributeError, ObjectDoesNotExist):
            return None
        return current_place_for(persona)


class CmdPose(_ScenePrefixed):
    """Pose an action to the room. Your name starts the line.

    'emote' is another name for 'pose'. To write a line without your name in front, use 'emit'.

    'pose/reflect <deed or resonance>:<choice>=<text>' poses your text and records that it
    reflects on something. It can be a deed, by the number 'reflect' lists. It can be the
    resonance that unsettles you, by its name, which you embrace or disown. It can be the Mire
    you carry for a Sinner, typed 'mire:' and their name, which you absolve, condemn or succumb
    to. The room sees only the pose.

    'pose/entreat <sineater>:<units>=<text>' poses your text and asks your Sineater to take on
    that many units of your sins. 'pose/sineat <sinner>:<units>=<text>' answers a Sinner whose
    plea is waiting. You take on that many of the units offered and roll for it. 'sineater
    pleas' lists the pleas. A pose can carry only one of these, and the room sees only the pose.

    'pose/reach <resonance>=<text>' names a resonance for your pose, even one you do not have.
    When someone endorses the pose, they confirm that resonance. If you add ':<act number>', the
    pose marks that act from your 'acts' list instead, and the resonance grows at once.
    'pose/reach' cannot be combined with another switch.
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
    """Mutter to the listeners you name. The rest of the room catches only a fragment."""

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
    """Add a line of text to the room without your name in front.

    The game still records who wrote it.

    A GM can add 'prompt=<id>' to mark the line as the narration that answers a GM prompt. 'gm
    prompts' lists the prompts.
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
