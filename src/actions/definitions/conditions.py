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
    """Accept or decline a nudge a healer's vow perk offered you (#5347).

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
    """Rally an afflicted character to fight off a behavior-altering condition (#2706)."""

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
        from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            attempt_break_free,
            break_free_check_type,
            break_free_difficulty,
            rally_target_instance,
            record_rally_landed,
            struggle_situation,
        )

        target = kwargs.get("target")
        if target is None:
            return ActionResult(success=False, message="You must specify a target.")

        instance = rally_target_instance(target)
        if instance is None:
            return ActionResult(
                success=False,
                message="They don't seem to be fighting anything.",
            )

        check_type = break_free_check_type(instance.condition)
        if check_type is None:
            return ActionResult(success=False, message="Cannot determine how to rally them.")

        difficulty = break_free_difficulty(instance, check_type)

        # Her conditions, gear and vow perks reach the rally like any struggle roll (#5353).
        result = perform_check_with_modifiers(
            actor,
            check_type,
            target_difficulty=difficulty,
            situation_ctx=struggle_situation(actor, target=target),
        )
        sl = result.success_level

        if sl > 0:
            # Kept for the instance's life: a talked-down self it holds may now change
            # back (#4887). The bonus below is consumed; this is not.
            record_rally_landed(instance)
        crit_threshold = 2
        if sl >= crit_threshold:
            break_result = attempt_break_free(
                instance,
                helper_bonus=sl * 5,
                in_combat_tick=True,
            )
            return ActionResult(
                success=True,
                message=f"Your voice cuts through! {break_result.message}",
            )
        if sl > 0:
            bonus = sl * 5
            instance.pending_rally_bonus = bonus
            instance.save(update_fields=["pending_rally_bonus"])
            return ActionResult(
                success=True,
                message=(
                    f"You rally {target.key}, granting them +{bonus}"
                    " to their next attempt to break free."
                ),
            )
        return ActionResult(success=False, message="Your words don't seem to reach them.")


rally = RallyAction()
