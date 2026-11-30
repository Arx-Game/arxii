"""Condition-related player actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.constants import ActionCategory, TargetKind
from actions.types import ActionContext, ActionResult, TargetFilters, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass
class TreatConditionAction(Action):
    """Offer to treat another character's condition or pending alteration."""

    key: str = "treat_condition"
    name: str = "Treat Condition"
    icon: str = "heart-pulse"
    category: str = "condition"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    target_filters: TargetFilters | None = None
    action_category: ActionCategory | None = ActionCategory.SOCIAL
    costs_turn: bool = True

    def __post_init__(self) -> None:
        self.target_filters = TargetFilters(in_same_scene=True, exclude_self=True)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Direct execution path is not used by the consent flow.

        The telnet/web surfaces create a SceneActionRequest via
        create_action_request. If something calls run() directly, fail clearly.
        """
        return ActionResult(
            success=False,
            message="Use the scene treatment request flow to treat another character.",
        )


treat_condition = TreatConditionAction()


@dataclass
class BreakFreeAction(Action):
    """Attempt to break free from a behavior-altering condition (#2706)."""

    key: str = "break_free"
    name: str = "Break Free"
    icon: str = "shield-off"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.models import ConditionInstance  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            attempt_break_free,
            breakable_condition_filter,
        )

        condition_name = kwargs.get("condition_name")

        instances = (
            ConditionInstance.objects.select_related("condition", "condition__category")
            .filter(
                breakable_condition_filter(),
                target=actor,
                resolved_at__isnull=True,
            )
            .exclude(condition__break_free_mode="none")
        )
        if condition_name:
            instances = instances.filter(condition__name__iexact=condition_name)

        if not instances.exists():
            return ActionResult(
                success=False,
                message="You have nothing you can fight off.",
            )

        instance = max(
            instances,
            key=lambda i: (i.severity, i.condition.break_free_difficulty_tenths),
        )

        result = attempt_break_free(instance, in_combat_tick=False)
        return ActionResult(
            success=result.broke_free or result.attempted,
            message=result.message,
        )


break_free = BreakFreeAction()


@dataclass
class TakeBreathAction(Action):
    """Take a breath, ending every held-breath condition on yourself (#4741).

    Always succeeds and never rolls: holding her breath is the bearer's choice, so
    ending it is too. Ends her smoke form, surfaces her from underwater, and so on.
    """

    key: str = "take_breath"
    name: str = "Take a Breath"
    icon: str = "wind"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.services import take_breath as end_held_breath  # noqa: PLC0415

        ended = end_held_breath(actor)
        if not ended:
            return ActionResult(success=False, message="You aren't holding your breath.")
        names = ", ".join(template.name for template in ended)
        verb = "ends" if len(ended) == 1 else "end"
        return ActionResult(success=True, message=f"You take a breath; {names} {verb}.")


take_breath = TakeBreathAction()


@dataclass
class AnswerConditionConsentAction(Action):
    """Accept or decline a nudge a cast offered you (#5347).

    A nudge is a behaviour-changing condition a cast landed held on you: the technique's own,
    the caster's signature's, or a vow perk's.

    Only the bearer answers: an instance on anyone else's character is refused.
    """

    key: str = "answer_condition_consent"
    name: str = "Answer a Nudge"
    icon: str = "hand-heart"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.consent import (  # noqa: PLC0415
            ConsentNotPending,
            answer_condition_consent,
        )
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        instance = (
            ConditionInstance.objects.select_related("condition", "condition__category")
            .filter(pk=kwargs.get("condition_instance_id"), target=actor, awaiting_consent=True)
            .first()
        )
        if instance is None:
            return ActionResult(success=False, message=ConsentNotPending.user_message)
        answer = answer_condition_consent(instance, accept=bool(kwargs.get("accept")))
        return ActionResult(success=True, message=answer.line, data={"accepted": answer.accepted})


answer_condition_consent = AnswerConditionConsentAction()


@dataclass
class RevealConditionAction(Action):
    """Reveal a subtle behavior-altering condition to an unaware target (#2706)."""

    key: str = "reveal_condition"
    name: str = "Reveal Condition"
    icon: str = "eye"
    category: str = "condition"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    action_category: ActionCategory | None = ActionCategory.SOCIAL

    def __post_init__(self) -> None:
        self.target_filters = TargetFilters(in_same_scene=True, exclude_self=True)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.checks.services import perform_check  # noqa: PLC0415
        from world.conditions.models import ConditionInstance  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            caster_opposition,
            held_step_points,
        )
        from world.magic.constants import MagicActivity  # noqa: PLC0415
        from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

        target = kwargs.get("target")
        if target is None:
            return ActionResult(success=False, message="You must specify a target.")

        instances = ConditionInstance.objects.select_related(
            "condition", "condition__category"
        ).filter(
            target=target,
            resolved_at__isnull=True,
            is_aware=False,
            # Revealing is about behaviour-altering effects only: a self-shakeable
            # condition (Resonance Conflict) alters nothing she would hide.
            condition__category__alters_behavior=True,
        )
        if not instances.exists():
            return ActionResult(
                success=False,
                message="You don't notice anything amiss with them.",
            )

        instance = instances.first()
        template = instance.condition

        check_type = template.break_free_check_type or template.resist_check_type
        if check_type is None:
            return ActionResult(success=False, message="Cannot determine how to detect this.")

        difficulty = held_step_points(instance, template.subtlety_tenths) + caster_opposition(
            instance, check_type
        )

        # Spotting a loss of self (corruption, atavism, possession) is sensing magic.
        sensing = (
            activity_skill_terms(MagicActivity.SENSING_MAGIC)
            if template.category.adds_loss_of_self_skills
            else ()
        )
        result = perform_check(
            actor,
            check_type,
            target_difficulty=difficulty,
            extra_traits=sensing,
        )
        if result.success_level > 0:
            instance.is_aware = True
            instance.save(update_fields=["is_aware"])
            return ActionResult(
                success=True,
                message=f"You sense that {target.key} is under the influence of {template.name}!",
            )
        return ActionResult(success=False, message="You can't quite put your finger on it.")


reveal_condition = RevealConditionAction()


@dataclass
class RallyAction(Action):
    """Rally a friend: one action in a scene or a fight (#2706, #2015, #5353, #5354).

    In a fight it is the round's declared action (once a round), rolled at resolution with
    the fight's extras (``world.combat.services.declarations.rally``); a Rally on a
    compelled ally also steadies her. Outside a fight it rolls at once against the worst
    hold on her, once a minute per hold. Both read one roll (``world.conditions.rally
    .rally_check``) and one set of outcome rows (``RallyOutcomeAward``).

    Kwargs: ``target`` (the character, from telnet or the scene) or ``ally_participant_id``
    (the fight's web client), and ``resonance_id``, one of her resonances to kindle (a
    fight only).
    """

    key: str = "rally"
    name: str = "Rally"
    icon: str = "megaphone"
    category: str = "condition"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    action_category: ActionCategory | None = ActionCategory.SOCIAL

    def __post_init__(self) -> None:
        self.target_filters = TargetFilters(in_same_scene=True, exclude_self=True)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
            NOT_IN_ACTIVE_ROUND_MESSAGE,
            _active_combat_participant,
        )
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        fighting = _active_combat_participant(
            actor, {RoundStatus.DECLARING, RoundStatus.RESOLVING, RoundStatus.BETWEEN_ROUNDS}
        )
        if fighting is not None:
            if fighting.encounter.status != RoundStatus.DECLARING:
                return ActionResult(success=False, message=NOT_IN_ACTIVE_ROUND_MESSAGE)
            return _declare_rally_in_fight(fighting, kwargs)
        target = kwargs.get("target")
        if target is None:
            return ActionResult(success=False, message="You must specify a target.")
        return _rally_out_of_fight(actor, target)


def _declare_rally_in_fight(participant: Any, kwargs: dict[str, Any]) -> ActionResult:
    """A Rally in a fight is the round's action, declared now and rolled at resolution."""
    from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
        _NO_SUCH_ALLY_MSG,
        _NO_SUCH_RESONANCE_MSG,
        _resolve_ally,
        _resolve_resonance,
    )
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.combat.services import declare_rally  # noqa: PLC0415

    ally_id = kwargs.get("ally_participant_id")
    target = kwargs.get("target")
    if ally_id is None and target is not None:
        ally_id = (
            CombatParticipant.objects.filter(
                encounter=participant.encounter, character_sheet_id=target.pk
            )
            .values_list("pk", flat=True)
            .first()
        )
    if ally_id is None and target is None:
        return ActionResult(success=False, message="Rally requires an ally to inspire.")
    ally = _resolve_ally(participant, ally_id)
    if ally is None:
        return ActionResult(success=False, message=_NO_SUCH_ALLY_MSG)
    resonance_id = kwargs.get("resonance_id")
    resonance = _resolve_resonance(resonance_id)
    if resonance_id is not None and resonance is None:
        return ActionResult(success=False, message=_NO_SUCH_RESONANCE_MSG)
    try:
        declare_rally(participant, ally, resonance)
    except ValueError as err:
        return ActionResult(success=False, message=str(err))
    return ActionResult(success=True, message="You rally your ally.")


def _rally_out_of_fight(actor: ObjectDB, target: ObjectDB) -> ActionResult:
    """A Rally outside a fight rolls now against the worst hold on her, once a minute."""
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.conditions.rally import (  # noqa: PLC0415
        apply_rally_to_hold,
        rallied_too_recently,
        rally_check,
        stamp_rallied,
    )
    from world.conditions.services import struggle_situation  # noqa: PLC0415
    from world.conditions.struggle_outcomes import rally_outcome_for  # noqa: PLC0415

    check = rally_check(target)
    if check is None or check.hold is None:
        return ActionResult(success=False, message="They don't seem to be fighting anything.")
    hold = check.hold
    if rallied_too_recently(hold):
        return ActionResult(
            success=False, message="They were rallied a moment ago. Give it a moment."
        )
    stamp_rallied(hold)
    # Her conditions, gear and vow perks reach the rally like any struggle roll (#5353).
    result = perform_check_with_modifiers(
        actor,
        check.check_type,
        target_difficulty=check.difficulty,
        situation_ctx=struggle_situation(actor, target=target),
    )
    row = rally_outcome_for(result.outcome, result.success_level)
    message = apply_rally_to_hold(actor, hold, row, name=target.key)
    return ActionResult(success=row.lands, message=message)


rally = RallyAction()
