"""Dramatic-moment suggestion telnet command — the ``moment`` namespace (#2183).

The telnet twin of the web ``GMPromptViewSet`` (``world/gm/views.py``; #4101 retired the
dedicated ``DramaticMomentSuggestionViewSet``, folding confirm/dismiss into the one GM
prompt queue): both converge on the account-authorized
``ConfirmDramaticMomentSuggestionAction`` / ``DismissDramaticMomentSuggestionAction``
(``actions/definitions/dramatic_moments.py``), mirroring ``CmdEvent``'s host-lifecycle
dispatch (``actor=None, account=self.caller.account``).

    moment suggestions   — list PENDING suggestions for the active scene here (GM/owner/staff only)
    moment confirm <id>  — confirm one (mints a DramaticMomentTag + resonance/renown)
    moment dismiss <id>  — dismiss one

No business logic lives here; the GM gate and resolution live entirely in the Actions
and service functions. ``moment suggestions`` lists via ``visible_prompts_for``
(#4101 fix round 1, ruling R12-2) — the ONE visibility source every GM-prompt
listing surface (REST and telnet alike) reads, so a GM who muted the
dramatic_moment group sees telnet match the web exactly. A non-GM's query is
simply empty (``account_can_gm_scene`` gates the dramatic_moment branch inside
it) — a non-GM player must never see pending suggestions about themselves
(oracle leak, #2183 review), just with no separate denial naming who may look.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.errors import not_found
from commands.command import ArxCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Resonance
    from world.magic.models.dramatic_moment import DramaticMomentTag, DramaticMomentType
    from world.scenes.models import Scene

_SUBVERB_SUGGESTIONS = "suggestions"
_SUBVERB_CONFIRM = "confirm"
_SUBVERB_DISMISS = "dismiss"
_SUBVERB_TAG = "tag"
_TAG_LIST_ARG = "list"
_USAGE = "Usage: moment suggestions|confirm <id>|dismiss <id>|tag <character>=<type>|tag list"


class CmdMoment(ArxCommand):  # noqa: COMMAND_FORMS - account-authorized actions; tag has no action
    """List and resolve dramatic-moment suggestions; tag dramatic moments.

    Usage:
        moment suggestions   - list PENDING suggestions for the active scene here
        moment confirm <id>  - confirm a suggestion (mints the dramatic-moment tag)
        moment dismiss <id>  - dismiss a suggestion
        moment tag <char>=<type> - tag a character's dramatic moment (GM)
        moment tag list      - list available dramatic-moment types (GM)

    GM-gated: only the active scene's GM, owner, or staff may list, confirm,
    dismiss, or tag. Only the scene's GM or staff may name a resonance the character does
    not already have, and nobody tags a character they play.
    """

    key = "moment"
    locks = "cmd:all()"
    action = None  # dispatches to multiple actions

    def func(self) -> None:
        """Route the leading subverb; bare ``moment`` shows usage."""
        try:
            self._dispatch()
        except CommandError as err:
            # Typed ``error`` with the structured frame, as ``ArxCommand.func`` sends
            # every refusal (#3657 tranche 11: this override sent a bare line the web
            # could not place, and an absent name got only Evennia's own bare line).
            self.msg((str(err), {"type": "error"}))
            self.msg(command_error={"error": str(err), "command": self.raw_string or ""})

    def _dispatch(self) -> None:
        raw = (self.args or "").strip()
        if not raw:
            raise CommandError(_USAGE)
        parts = raw.split(maxsplit=1)
        subverb = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ""
        if subverb == _SUBVERB_SUGGESTIONS:
            self._list_suggestions()
        elif subverb == _SUBVERB_CONFIRM:
            self._resolve(rest, confirm=True)
        elif subverb == _SUBVERB_DISMISS:
            self._resolve(rest, confirm=False)
        elif subverb == _SUBVERB_TAG:
            self._handle_tag(rest)
        else:
            raise CommandError(_USAGE)

    # -- resolution helpers ---------------------------------------------------

    def _active_scene(self) -> Scene:
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(self.caller.location)
        if scene is None:
            msg = "There is no active scene here."
            raise CommandError(msg)
        return scene

    def _account(self) -> AccountDB:
        """The caller's account (confirm/dismiss are account-authorized)."""
        account = self.caller.account
        if account is None:
            msg = "You must be logged in to do that."
            raise CommandError(msg)
        return account

    # -- subverb handlers -------------------------------------------------------

    def _list_suggestions(self) -> None:
        from world.gm.constants import GMPromptKind  # noqa: PLC0415
        from world.gm.prompt_services import visible_prompts_for  # noqa: PLC0415

        scene = self._active_scene()
        # #4101 fix round 1: reuses `visible_prompts_for` -- the ONE visibility
        # source for a GM-prompt listing (ruling R12-2) -- rather than a private
        # query, so a GM who muted the dramatic_moment group sees telnet match
        # the web exactly. The query itself already excludes anyone who isn't the
        # scene's GM/owner/staff (``account_can_gm_scene``), so a non-GM simply
        # sees an empty queue -- no separate denial message naming who may look.
        suggestions = list(
            visible_prompts_for(self.caller.account, scene=scene)
            .filter(kind=GMPromptKind.DRAMATIC_MOMENT)
            .select_related("character_sheet__character")
        )
        if not suggestions:
            self.msg("No pending dramatic-moment suggestions in this scene.")
            return
        lines = ["|wPending dramatic-moment suggestions:|n"]
        for suggestion in suggestions:
            sheet = suggestion.character_sheet
            char_name = sheet.character.db_key if sheet is not None else "?"
            lines.append(
                f"  #{suggestion.pk}: {suggestion.moment_type.label} — {char_name} "
                f"(success level {suggestion.success_level})"
            )
        lines.append("\nUse: moment confirm <id> / moment dismiss <id>")
        self.msg("\n".join(lines))

    def _resolve(self, rest: str, *, confirm: bool) -> None:
        from actions.definitions.dramatic_moments import (  # noqa: PLC0415
            ConfirmDramaticMomentSuggestionAction,
            DismissDramaticMomentSuggestionAction,
        )

        verb = _SUBVERB_CONFIRM if confirm else _SUBVERB_DISMISS
        if not rest or not rest.isdigit():
            msg = f"Usage: moment {verb} <id>"
            raise CommandError(msg)
        suggestion_id = int(rest)
        account = self._account()
        action_cls = (
            ConfirmDramaticMomentSuggestionAction
            if confirm
            else DismissDramaticMomentSuggestionAction
        )
        result = action_cls().run(actor=None, account=account, suggestion_id=suggestion_id)
        if result.message:
            self.msg(result.message)

    # -- tag subverb -----------------------------------------------------------

    @staticmethod
    def _split_tag_args(rest: str) -> tuple[str, str, str]:
        """Split ``<character>=<type label> [resonance=<name>]``.

        The optional trailing ``resonance=`` is the manual-GM fallback, for a
        flashy moment with no technique behind it. A technique-driven entrance
        resolves its own resonance from the woven thread and needs none.
        """
        name, type_label = (part.strip() for part in rest.split("=", 1))
        resonance_name = ""
        if " resonance=" in f" {type_label}":
            type_label, _, resonance_name = type_label.partition("resonance=")
            type_label = type_label.strip()
            resonance_name = resonance_name.strip()
        if not name or not type_label:
            raise CommandError(_USAGE)
        return name, type_label, resonance_name

    @staticmethod
    def _resolve_named_resonance(resonance_name: str) -> Resonance | None:
        """Resolve an explicit ``resonance=<name>``; None when none was given."""
        if not resonance_name:
            return None
        from world.magic.models import Resonance  # noqa: PLC0415

        resonance = Resonance.objects.filter(name__iexact=resonance_name).first()
        if resonance is None:
            msg = f"No resonance named '{resonance_name}'."
            raise CommandError(msg)
        return resonance

    def _report_tag_result(
        self,
        target_key: str,
        moment_type: DramaticMomentType,
        tag: DramaticMomentTag,
        *,
        named: bool,
    ) -> None:
        """Say what actually happened: renown always, resonance only if one was paid.

        ``named`` is true when the tagger named a resonance: the line then never claims none
        was named. A tag its payer was too worn to pay is refused before this runs, with its
        own line, so a missing resonance here means none resolved or the amount was 0.
        """
        granted = tag.resonance_grants.first()
        label = moment_type.label
        if granted is not None:
            self.msg(
                f"You tagged {target_key} with '{label}'. "
                f"{granted.amount} {granted.resonance.name} and renown awarded."
            )
        elif named:
            self.msg(f"You tagged {target_key} with '{label}'. Renown awarded; no resonance paid.")
        else:
            self.msg(
                f"You tagged {target_key} with '{label}'. Renown awarded; no resonance "
                "resolved (no technique behind it, and none named)."
            )

    def _handle_tag(self, rest: str) -> None:
        """``moment tag <character>=<type label> [resonance=<name>]``, or ``moment tag list``."""
        if not rest:
            raise CommandError(_USAGE)
        if rest.lower() == _TAG_LIST_ARG:
            self._handle_tag_list()
            return
        if "=" not in rest:
            raise CommandError(_USAGE)
        name, type_label, resonance_name = self._split_tag_args(rest)

        scene = self._active_scene()
        account = self._account()
        from actions.definitions.dramatic_moments import _account_can_gm_scene  # noqa: PLC0415
        from world.scenes.real_person import find_for_gm_tool  # noqa: PLC0415

        if not _account_can_gm_scene(account, scene):
            msg = "Only the scene's GM, owner, or staff may tag dramatic moments."
            raise CommandError(msg)

        # Quiet: the loud search had said "Could not find" as a bare untyped line and
        # the command then said nothing of its own (#3657 tranche 11).
        # A scene owner may tag too, but only GM standing finds a masked character by real name.
        matches = find_for_gm_tool(
            self.caller,
            name,
            gate_passed=account.is_staff or scene.is_gm(account),
            global_search=True,
            quiet=True,
        )
        if not matches:
            raise CommandError(not_found(name).user_message)
        if len(matches) > 1:
            msg = f"More than one match for '{name}' (please narrow target)."
            raise CommandError(msg)
        target = matches[0]

        sheet = target.character_sheet
        if sheet is None:
            self.msg("That is not a character.")
            return

        from world.magic.models.dramatic_moment import DramaticMomentType  # noqa: PLC0415

        moment_type = DramaticMomentType.objects.filter(label__iexact=type_label).first()
        if moment_type is None:
            available = ", ".join(
                str(m.label) for m in DramaticMomentType.objects.order_by("label")
            )
            self.msg(f"No dramatic-moment type named '{type_label}'. Available: {available}")
            return

        resonance = self._resolve_named_resonance(resonance_name)

        self._tag(sheet, target.get_display_name(self.caller), moment_type, scene, resonance)

    def _tag(
        self,
        sheet: CharacterSheet,
        target_key: str,
        moment_type: DramaticMomentType,
        scene: Scene,
        resonance: Resonance | None,
    ) -> None:
        """Tag ``sheet``'s moment and report what it paid, or why it was refused.

        The service decides who may name a resonance, whom nobody may tag and whether the payer
        is too worn: the same rules the web endpoint meets.
        """
        from world.magic.exceptions import (  # noqa: PLC0415
            DramaticMomentCapExceeded,
            EndorsementValidationError,
        )
        from world.magic.services.gain import create_dramatic_moment_tag  # noqa: PLC0415
        from world.scenes.services import sheet_is_in_scene  # noqa: PLC0415

        account = self._account()
        if not account.is_staff and not sheet_is_in_scene(sheet, scene):
            self.msg("That character is not part of this scene.")
            return
        try:
            tag = create_dramatic_moment_tag(
                character_sheet=sheet,
                moment_type=moment_type,
                tagged_by=account,
                scene=scene,
                resonance=resonance,
            )
        except (DramaticMomentCapExceeded, EndorsementValidationError) as exc:
            self.msg(exc.user_message)
            return
        self._report_tag_result(target_key, moment_type, tag, named=resonance is not None)

    def _handle_tag_list(self) -> None:
        """``moment tag list`` — show available DramaticMomentType rows."""
        scene = self._active_scene()
        account = self._account()
        from actions.definitions.dramatic_moments import _account_can_gm_scene  # noqa: PLC0415

        if not _account_can_gm_scene(account, scene):
            msg = "Only the scene's GM, owner, or staff may list dramatic-moment types."
            raise CommandError(msg)

        from world.magic.models.dramatic_moment import DramaticMomentType  # noqa: PLC0415

        types = list(DramaticMomentType.objects.select_related("resonance").order_by("label"))
        if not types:
            self.msg("No dramatic-moment types are defined.")
            return
        lines = ["|wAvailable dramatic-moment types:|n"]
        # A type with no resonance grants the character's own (#4323).
        lines.extend(
            f"  {mt.label} — {mt.resonance.name if mt.resonance else 'their own resonance'}"
            f" ({mt.resonance_amount})"
            for mt in types
        )
        lines.append("\nUse: moment tag <character>=<type>")
        self.msg("\n".join(lines))
