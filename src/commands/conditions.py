"""Telnet commands for condition treatment."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.definitions.conditions import answer_condition_consent
from commands.command import ArxCommand
from commands.exceptions import CommandError
from world.conditions.consent import held_nudges
from world.conditions.constants import TARGET_EFFECT_CONDITION, TARGET_EFFECT_WOUND
from world.conditions.serializers import condition_display_name
from world.conditions.services import get_treatment_candidates
from world.scenes.action_services import create_action_request
from world.scenes.interaction_services import get_active_scene
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from world.conditions.models import ConditionInstance
    from world.scenes.models import Persona

_NO_ARGS_MSG = "Usage: treat <character> [number]"
_NO_SCENE_MSG = "You are not in an active scene."
_NO_IDENTITY_MSG = "You have no character identity."
_TARGET_NO_IDENTITY_MSG = "{} has no character identity."
_INVALID_CANDIDATE_MSG = "Invalid candidate number."
_NUDGE_USAGE_MSG = "Usage: nudge [accept|decline <condition>]"
_NO_NUDGE_MSG = "No nudge is waiting for your answer."
_NUDGE_NAME_MSG = "More than one nudge is waiting. Name the one you mean."
_NO_SUCH_NUDGE_MSG = "No nudge named '{}' is waiting for your answer."
_NUDGE_ANSWERS = {"accept": True, "decline": False}
_NO_CANDIDATES_MSG = "There are no treatable conditions on that character in this scene."
_WOUNDS_USAGE_MSG = "Usage: wounds <name>"
_WOUNDS_NOT_SHARED_MSG = "You are not in a scene or a fight with {name}."
_NO_WOUNDS_MSG = "{name} has no wounds a heal can reach."


def _candidate_subject(candidate: dict[str, Any]) -> str:
    """What a treatment offer is aimed at, in words: the wound it mends, else the effect."""
    from world.vitals.wounds import wound_summary  # noqa: PLC0415

    wound = candidate["wound"]
    return wound_summary(wound) if wound is not None else str(candidate["target_effect"])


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
        wound = candidate["wound"]
        is_condition_target = candidate["target_effect_type"] in (
            TARGET_EFFECT_CONDITION,
            TARGET_EFFECT_WOUND,
        )

        request = create_action_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            action_key="treat_condition",
            treatment=treatment,
            target_condition_instance=(target_effect if is_condition_target else None),
            target_pending_alteration=(target_effect if not is_condition_target else None),
            target_wound=wound,
            thread_used=bond_thread,
        )

        self.msg(
            f"You offer to treat {target_persona.name} for {_candidate_subject(candidate)} "
            f"with {treatment.name}. "
            f"Awaiting their response (request #{request.pk})."
        )

    def _list_candidates(self, candidates: list[dict[str, Any]], target_persona: Persona) -> None:
        lines = [f"Treatable conditions on {target_persona.name}:"]
        for i, candidate in enumerate(candidates, start=1):
            treatment = candidate["treatment"]
            bond_note = " (requires bond thread)" if treatment.requires_bond else ""
            lines.append(f"{i}. {treatment.name} on {_candidate_subject(candidate)}{bond_note}")
        self.msg("\n".join(lines))


class CmdWounds(ArxCommand):
    """List the wounds a heal can mend on a character (#5436).

    Usage:
        wounds <name>

    Each line is numbered, with the wound's round, its size and how much of it a heal can
    still mend. A number is what ``cast <technique> at <name> wound=<n>`` takes to mend that
    wound. A heal with no wound named mends the wound with the most left to heal. A minor
    wound still collecting damage this round says it heals next round. Open to the person
    herself, to anyone in the same fight, and to anyone in the same scene.
    """

    key = "wounds"
    locks = "cmd:all()"
    action = None
    help_category = "Conditions"

    def _execute(self) -> None:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.vitals.wounds import (  # noqa: PLC0415
            listed_wounds_of,
            shares_scene_or_fight,
            wound_summary,
        )

        name = self.require_args(_WOUNDS_USAGE_MSG)
        target = self.search_or_raise(name)
        # A character's sheet shares its pk; an object that is not a character has none.
        sheet = CharacterSheet.objects.filter(pk=target.pk).first()
        if sheet is None:
            raise CommandError(_TARGET_NO_IDENTITY_MSG.format(target))
        if not shares_scene_or_fight(self.caller, sheet.pk):
            raise CommandError(
                _WOUNDS_NOT_SHARED_MSG.format(name=target.get_display_name(self.caller))
            )
        wounds = listed_wounds_of(sheet)
        if not wounds:
            self.msg(_NO_WOUNDS_MSG.format(name=target.get_display_name(self.caller)))
            return
        lines = [f"Wounds on {target.get_display_name(self.caller)}:"]
        for number, wound in enumerate(wounds, start=1):
            lines.append(f"{number}. {wound_summary(wound)}")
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


class CmdNudge(ArxCommand):
    """Answer a nudge another character's cast offered you.

    Usage:
        nudge
        nudge accept [<condition>]
        nudge decline [<condition>]

    A cast that would change how you act, such as a charm, offers it as a nudge: the
    technique itself, the caster's thread perks or their vow perks can carry it. A bare
    nudge lists the ones waiting for your answer. Accepting lets it take hold; declining
    removes it and the rest of the cast stays, a heal included. Name the condition when more
    than one waits.
    """

    key = "nudge"
    locks = "cmd:all()"
    help_category = "Conditions"
    action = answer_condition_consent

    def _execute(self) -> None:
        held = held_nudges(self.caller)
        words = (self.args or "").split(maxsplit=1)
        if not words:
            self._list_held(held)
            return
        verb = words[0].lower()
        if verb not in _NUDGE_ANSWERS:
            raise CommandError(_NUDGE_USAGE_MSG)
        name = words[1].strip() if len(words) > 1 else ""
        instance = self._pick(held, name)
        result = answer_condition_consent.run(
            actor=self.caller,
            condition_instance_id=instance.pk,
            accept=_NUDGE_ANSWERS[verb],
        )
        self.send_result(result.message or "", failed=not result.success)

    def _list_held(self, held: list[ConditionInstance]) -> None:
        if not held:
            self.msg(_NO_NUDGE_MSG)
            return
        lines = [f"- {condition_display_name(instance)}" for instance in held]
        self.msg("\n".join(["Nudges waiting for your answer:", *lines, _NUDGE_USAGE_MSG]))

    def _pick(self, held: list[ConditionInstance], name: str) -> ConditionInstance:
        """The held nudge the player named; the only one when none is named."""
        if not held:
            raise CommandError(_NO_NUDGE_MSG)
        if not name:
            if len(held) > 1:
                raise CommandError(_NUDGE_NAME_MSG)
            return held[0]
        for instance in held:
            if condition_display_name(instance).lower() == name.lower():
                return instance
        raise CommandError(_NO_SUCH_NUDGE_MSG.format(name))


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
