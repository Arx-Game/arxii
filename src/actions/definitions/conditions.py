"""Condition-related player actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.constants import ActionCategory, TargetKind
from actions.errors import ActionDispatchError
from actions.types import ActionContext, ActionResult, TargetFilters, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.round_context import RoundContext
    from world.combat.round_context import CombatRoundContext
    from world.conditions.models import ConditionInstance

_RALLY_SPENT_MESSAGE = ActionDispatchError(ActionDispatchError.ANTI_SPAM_COOLDOWN).user_message
_RALLY_MISSED_MESSAGE = "Your words don't seem to reach them."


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
        from world.magic.constants import ResistResult  # noqa: PLC0415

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
        if not result.place_result:
            return ActionResult(
                success=result.broke_free or result.attempted,
                message=result.message,
            )
        # A Critical Failure against a place reads as a failure (#3771).
        return ActionResult(
            success=result.place_result != ResistResult.CRITICAL_FAILURE,
            message=result.message,
            data={
                "result": str(result.place_result),
                "result_name": str(ResistResult(result.place_result).label),
                "lines": list(result.lines),
            },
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


def _rally_target(actor: ObjectDB, kwargs: dict[str, Any]) -> tuple[ObjectDB | None, str]:
    """Who is being rallied and the name to call them, or None and why not.

    Telnet passes the character as ``target``. The web passes a persona id (``target`` or
    ``target_persona_id``), which is resolved here and must be someone the actor perceives;
    they are named by that persona, so a rally never unmasks anyone.
    """
    from actions.target_resolution import resolve_persona_pk_to_character  # noqa: PLC0415
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    target = kwargs.get("target")
    persona_id = kwargs.get("target_persona_id")
    if isinstance(target, int):
        persona_id, target = target, None
    if target is None:
        if persona_id is None:
            return None, "You must specify a target."
        target = resolve_persona_pk_to_character(persona_id)
        if target is None or not can_perceive(actor, target):
            return None, "They are not here."
        name = Persona.objects.get(pk=persona_id).name
    else:
        name = target.key
    if target == actor:
        return None, "You cannot rally yourself."
    return target, name


def _rally_condition_id(value: object) -> int | None:
    """The condition template id a rally names, or None when it names none."""
    if value is None or value == "":
        return None
    try:
        return int(str(value))
    except ValueError:
        return 0  # No template has this id, so the rally finds nothing to aim at.


def rally_fight_contexts(
    actor: ObjectDB, target: ObjectDB
) -> tuple[CombatRoundContext | None, CombatRoundContext | None]:
    """The helper's and the target's places in a fight (#3771).

    When either is set, a Rally of ``target`` by ``actor`` is the combat Rally. The action and
    the persona menu both read this.
    """
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    sheet = actor.character_sheet
    ally_sheet = target.character_sheet
    helping = None if sheet is None else resolve_combat_round_context(sheet)
    helped = None if ally_sheet is None else resolve_combat_round_context(ally_sheet)
    return helping, helped


def _rally_in_a_fight(actor: ObjectDB, target: ObjectDB) -> ActionResult | None:
    """The combat Rally, when a fight is on for the helper or the target (#3771), else None.

    Helping someone in a fight is a fight ability. A helper already fighting declares the
    combat Rally. A helper outside the fight joins it and declares in one step; when either
    is refused she gets that refusal and nothing else changes.
    """
    from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
        JOINED_FIGHT_MESSAGE,
        RALLY_DECLARED_MESSAGE,
    )
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.combat.services import declare_rally, join_and_declare_rally  # noqa: PLC0415

    sheet = actor.character_sheet
    ally_sheet = target.character_sheet
    helping, helped = rally_fight_contexts(actor, target)
    if helping is None and helped is None:
        return None
    if sheet is None:
        return ActionResult(success=False, message="You have no character to join with.")

    try:
        if helping is not None:
            ally = CombatParticipant.objects.filter(
                encounter=helping.participant.encounter, character_sheet=ally_sheet
            ).first()
            declare_rally(helping.participant, ally)
            return ActionResult(success=True, message=RALLY_DECLARED_MESSAGE)
        encounter = helped.participant.encounter
        if encounter.room_id is not None and encounter.room != actor.location:
            return ActionResult(success=False, message="There is no encounter to join here.")
        join_and_declare_rally(encounter, sheet, helped.participant)
    except ValueError as err:
        return ActionResult(success=False, message=str(err))
    return ActionResult(success=True, message=f"{JOINED_FIGHT_MESSAGE} {RALLY_DECLARED_MESSAGE}")


def _spend_rally_try(actor: ObjectDB, instance: ConditionInstance) -> str:
    """Take the helper's one Rally try, returning the refusal when there is none (#3771).

    A scene round gives each helper one Rally a round, kept as an ``is_rally`` declaration
    that costs no action. Otherwise the condition's own Rally limit applies, counted apart
    from the bearer's Break Free: once a minute. A fight never reaches here; the combat
    Rally takes the helper's social action instead.
    """
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        rally_attempt_spent,
        stamp_rally_attempt,
    )
    from world.scenes.round_context import SceneRoundContext  # noqa: PLC0415

    sheet = actor.character_sheet
    context: RoundContext | None = None if sheet is None else get_active_round_context(sheet)
    if isinstance(context, SceneRoundContext):
        return _record_scene_rally(context, actor)
    if rally_attempt_spent(instance, context):
        return _RALLY_SPENT_MESSAGE
    stamp_rally_attempt(instance)
    return ""


def _record_scene_rally(context: Any, actor: ObjectDB) -> str:
    """Write this scene round's Rally record for ``actor``, or refuse a second one."""
    from world.scenes.constants import SceneRoundParticipantStatus  # noqa: PLC0415
    from world.scenes.models import (  # noqa: PLC0415
        SceneActionDeclaration,
        SceneRoundParticipant,
    )

    scene_round = context.scene_round
    participant = SceneRoundParticipant.objects.get(
        scene_round=scene_round,
        character_sheet=actor.character_sheet,
        status=SceneRoundParticipantStatus.ACTIVE,
    )
    this_round = {
        "scene_round": scene_round,
        "round_number": scene_round.round_number,
        "participant": participant,
        "is_rally": True,
    }
    if SceneActionDeclaration.objects.filter(**this_round).exists():
        return _RALLY_SPENT_MESSAGE
    # Immediate, so it neither completes a strict round nor stands in for a declaration.
    SceneActionDeclaration.objects.create(**this_round, is_immediate=True)
    return ""


def _presented_name(character: ObjectDB) -> str:
    """The name others know ``character`` by now: their active persona's, else their key."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = character.character_sheet
    return character.key if sheet is None else active_persona_for_sheet(sheet).name


def _rally_against_place(
    actor: ObjectDB, target: ObjectDB, instance: ConditionInstance, name: str
) -> ActionResult:
    """Roll the resist check at the place's difficulty; landing moves one level (#3771).

    The helper rolls with her own abilities alone: no affinity skill and no fatigue. A
    failed rally never worsens anyone. A Rally that moves them tells both of them.
    """
    from world.checks.services import perform_check  # noqa: PLC0415
    from world.conditions.services import record_rally_landed  # noqa: PLC0415
    from world.magic.constants import PLACE_LINE_GOOD_TONE  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        move_one_level,
        place_difficulty_floor,
        rally_eased_lines,
        tell_condition_change,
    )
    from world.magic.services.resonance_environment import (  # noqa: PLC0415
        get_resonance_environment_config,
    )

    difficulty = place_difficulty_floor(target, instance.condition_id)
    check_type = get_resonance_environment_config().resist_check_type
    if difficulty is None or check_type is None:
        return ActionResult(success=False, message="Cannot determine how to rally them.")
    refusal = _spend_rally_try(actor, instance)
    if refusal:
        return ActionResult(success=False, message=refusal)

    result = perform_check(actor, check_type, target_difficulty=difficulty)
    if result.success_level <= 0:
        return ActionResult(success=False, message=_RALLY_MISSED_MESSAGE)

    # Read the template first: becoming Fortified deletes the instance.
    template = instance.condition
    record_rally_landed(instance)
    reached = move_one_level(target.character_sheet, template)
    if reached is None:
        return ActionResult(
            success=True, message=f"You rally {name}, but they cannot get further clear here."
        )
    rallier_line, ally_line = rally_eased_lines(
        _presented_name(actor), name, target, template, reached
    )
    tell_condition_change(target, ally_line, tone=PLACE_LINE_GOOD_TONE)
    return ActionResult(success=True, message=f"Your Rally succeeds. {rallier_line}")


def _rally_against_hold(actor: ObjectDB, instance: ConditionInstance, name: str) -> ActionResult:
    """Roll against a hold: a success lends a Break Free bonus, a critical one rolls it now."""
    from world.checks.services import perform_check  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        attempt_break_free,
        caster_opposition,
        held_step_points,
        record_rally_landed,
    )

    check_type = instance.condition.break_free_check_type or instance.condition.resist_check_type
    if check_type is None:
        return ActionResult(success=False, message="Cannot determine how to rally them.")
    refusal = _spend_rally_try(actor, instance)
    if refusal:
        return ActionResult(success=False, message=refusal)

    difficulty = held_step_points(
        instance, instance.condition.break_free_difficulty_tenths
    ) + caster_opposition(instance, check_type)

    result = perform_check(
        actor,
        check_type,
        target_difficulty=difficulty,
    )
    sl = result.success_level
    if sl <= 0:
        return ActionResult(success=False, message=_RALLY_MISSED_MESSAGE)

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
        # The break result speaks to the one held, so only they read it.
        instance.target.msg(break_result.message)
        return ActionResult(success=True, message="Your Rally is a Critical Success!")
    bonus = sl * 5
    instance.pending_rally_bonus = bonus
    instance.save(update_fields=["pending_rally_bonus"])
    return ActionResult(
        success=True,
        message=f"You rally {name}, granting them +{bonus} to their next attempt to break free.",
    )


@dataclass
class RallyAction(Action):
    """Rally an afflicted character to fight off a condition (#2706).

    Against a place condition a landed Rally moves them one level toward Fortified (#3771).
    When a fight is on for the helper or the target, this is the combat Rally instead, and a
    helper outside the fight joins it.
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
        from world.conditions.services import (  # noqa: PLC0415
            is_place_condition,
            rally_target_instance,
        )
        from world.magic.services.place_conditions import (  # noqa: PLC0415
            reconcile_where_they_stand,
        )

        target, name = _rally_target(actor, kwargs)
        if target is None:
            return ActionResult(success=False, message=name)

        fight_result = _rally_in_a_fight(actor, target)
        if fight_result is not None:
            return fight_result

        sheet = target.character_sheet
        if sheet is not None:
            reconcile_where_they_stand(sheet)

        condition_id = _rally_condition_id(kwargs.get("condition_id"))
        instance = rally_target_instance(target, condition_id=condition_id)
        if instance is None:
            return ActionResult(
                success=False,
                message="They don't seem to be fighting anything."
                if condition_id is None
                else "They don't seem to be fighting that.",
            )

        if is_place_condition(instance.condition_id):
            return _rally_against_place(actor, target, instance, name)
        return _rally_against_hold(actor, instance, name)


rally = RallyAction()
