"""Telnet commands for condition treatment."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from commands.command import ArxCommand
from commands.exceptions import CommandError
from world.conditions.constants import TARGET_EFFECT_CONDITION
from world.conditions.services import get_treatment_candidates
from world.scenes.action_services import create_action_request
from world.scenes.interaction_services import get_active_scene
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from world.scenes.models import Persona

_NO_ARGS_MSG = "Usage: treat <character> [number]"
_NO_SCENE_MSG = "You are not in an active scene."
_NO_IDENTITY_MSG = "You have no character identity."
_TARGET_NO_IDENTITY_MSG = "{} has no character identity."
_INVALID_CANDIDATE_MSG = "Invalid candidate number."
_NO_CANDIDATES_MSG = "There are no treatable conditions on that character in this scene."


class CmdTreatCondition(ArxCommand):
    """Offer to treat another character's condition or pending alteration.

    Usage:
        treat <character>
        treat <character> <number>

    The first form lists candidates. The second attempts the numbered candidate.
    """

    key = "treat"
    locks = "cmd:all()"
    action = None

    def _execute(self) -> None:
        caller = self.caller
        args = self.require_args(_NO_ARGS_MSG)
        # The name is everything but a trailing number (#5363): a character's name may be
        # more than one word. ``search_or_raise`` is then the one lookup, as for any command.
        target_name, _, candidate_number = args.rpartition(" ")
        if not candidate_number.isdigit() or not target_name.strip():
            target_name, candidate_number = args, ""
        target_name = target_name.strip()

        scene = get_active_scene(caller.location)
        if scene is None:
            raise CommandError(_NO_SCENE_MSG)

        helper_sheet = caller.sheet_data
        if helper_sheet is None:
            raise CommandError(_NO_IDENTITY_MSG)
        initiator_persona = active_persona_for_sheet(helper_sheet)

        target = self.search_or_raise(target_name)
        target_sheet = target.sheet_data
        if target_sheet is None:
            raise CommandError(_TARGET_NO_IDENTITY_MSG.format(target))
        target_persona = active_persona_for_sheet(target_sheet)

        candidates = get_treatment_candidates(helper_sheet, target_sheet, scene)
        if not candidates:
            self.msg(_NO_CANDIDATES_MSG)
            return

        if not candidate_number:
            self._list_candidates(candidates, target_persona)
            return

        try:
            index = int(candidate_number) - 1
            candidate = candidates[index]
        except (ValueError, IndexError):
            raise CommandError(_INVALID_CANDIDATE_MSG) from None

        treatment = candidate["treatment"]
        target_effect = candidate["target_effect"]
        bond_thread = candidate.get("bond_thread")
        is_condition_target = candidate["target_effect_type"] == TARGET_EFFECT_CONDITION

        request = create_action_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            action_key="treat_condition",
            treatment=treatment,
            target_condition_instance=(target_effect if is_condition_target else None),
            target_pending_alteration=(target_effect if not is_condition_target else None),
            thread_used=bond_thread,
        )

        self.msg(
            f"You offer to treat {target_persona.name} for {target_effect} with {treatment.name}. "
            f"Awaiting their response (request #{request.pk})."
        )

    def _list_candidates(self, candidates: list[dict[str, Any]], target_persona: Persona) -> None:
        lines = [f"Treatable conditions on {target_persona.name}:"]
        for i, candidate in enumerate(candidates, start=1):
            treatment = candidate["treatment"]
            effect = candidate["target_effect"]
            bond_note = " (requires bond thread)" if treatment.requires_bond else ""
            lines.append(f"{i}. {treatment.name} on {effect}{bond_note}")
        self.msg("\n".join(lines))


class CmdBreakFree(ArxCommand):
    """Attempt to break free from a behavior-altering condition.

    Usage:
        breakfree [<condition name>]

    If no condition name is given, fights the most severe one affecting you.
    """

    key = "breakfree"
    help_category = "Conditions"

    def func(self) -> None:
        from actions.definitions.conditions import break_free  # noqa: PLC0415

        args = self.args.strip()
        kwargs: dict[str, Any] = {}
        if args:
            kwargs["condition_name"] = args
        result = break_free.run(self.caller, **kwargs)
        self.msg(result.message)


class CmdRevealCondition(ArxCommand):
    """Reveal a subtle condition affecting someone.

    Usage:
        reveal <target>

    Makes a check to detect if the target is under a subtle behavior-altering
    effect they may not be aware of.
    """

    key = "reveal"
    help_category = "Conditions"

    def func(self) -> None:
        from actions.definitions.conditions import reveal_condition  # noqa: PLC0415

        if not self.args.strip():
            self.msg("Usage: reveal <target>")
            return
        target = self.caller.search(self.args.strip())
        if target is None:
            return
        result = reveal_condition.run(self.caller, target=target)
        self.msg(result.message)


class CmdRally(ArxCommand):
    """Rally someone to fight off a behavior-altering condition.

    Usage:
        rally <target>

    The classic 'fight it, I know you're in there' moment.
    """

    key = "rally"
    help_category = "Conditions"

    def func(self) -> None:
        from actions.definitions.conditions import rally  # noqa: PLC0415

        if not self.args.strip():
            self.msg("Usage: rally <target>")
            return
        target = self.caller.search(self.args.strip())
        if target is None:
            return
        result = rally.run(self.caller, target=target)
        self.msg(result.message)


class CmdBreathe(ArxCommand):
    """Take a breath, ending anything that lasts only while you hold it.

    Usage:
        breathe
    """

    key = "breathe"
    help_category = "Conditions"

    def func(self) -> None:
        from actions.definitions.conditions import take_breath  # noqa: PLC0415

        result = take_breath.run(self.caller)
        self.msg(result.message)
