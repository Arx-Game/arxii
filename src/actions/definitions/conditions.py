"""Condition-related player actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.db import transaction

from actions.base import Action
from actions.constants import ActionCategory, TargetKind
from actions.errors import ActionDispatchError
from actions.types import ActionContext, ActionResult, TargetFilters, TargetType

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from actions.round_context import RoundContext
    from world.combat.round_context import CombatRoundContext
    from world.conditions.models import ConditionInstance

_RALLY_SPENT_MESSAGE = ActionDispatchError(ActionDispatchError.ANTI_SPAM_COOLDOWN).user_message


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
class AnswerConditionConsentAction(Action):
    """Accept or decline a nudge a cast offered you (#5347).

    A nudge is a behaviour-changing condition a cast landed held on you: the technique's own,
    the caster's thread perks, or a vow perk's.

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

    objectdb_target_kwargs: ClassVar[frozenset[str]] = frozenset({"target"})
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
                message=(
                    f"You sense that {target.get_display_name(actor)} is under the influence "
                    f"of {template.name}!"
                ),
            )
        return ActionResult(success=False, message="You can't quite put your finger on it.")


reveal_condition = RevealConditionAction()


_RALLY_NOT_HERE = "They are not here."


def _rally_target(actor: ObjectDB, kwargs: dict[str, Any]) -> tuple[ObjectDB | None, str]:
    """Who is being rallied and the name to call them, or None and why not.

    Telnet passes the character as ``target``. The web passes a persona id (``target`` or
    ``target_persona_id``), which is resolved here and must be someone the actor perceives;
    they are named by that persona, so a rally never unmasks anyone.
    """
    from actions.target_resolution import resolve_persona_pk_to_character  # noqa: PLC0415
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.scenes.known_faces import known_persona  # noqa: PLC0415

    target = kwargs.get("target")
    persona_id = kwargs.get("target_persona_id")
    if isinstance(target, int):
        persona_id, target = target, None
    if target is None:
        if persona_id is None:
            return None, "You must specify a target."
        target = resolve_persona_pk_to_character(persona_id)
        if target is None or not can_perceive(actor, target):
            return None, _RALLY_NOT_HERE
        name = known_persona(persona_id).name
    else:
        name = target.get_display_name(actor)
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


def _spend_rally_try(actor: ObjectDB, holds: Sequence[ConditionInstance]) -> str:
    """Take the helper's one Rally try, returning the refusal when there is none (#3771).

    A scene round gives each helper one Rally a round, kept as an ``is_rally`` declaration
    that costs no action. Otherwise each condition's own Rally limit applies, counted apart
    from the bearer's Break Free: once a minute. One Rally reaches every hold (#5347), so it
    is refused only when every hold has had its try, and it stamps them all. A fight never
    reaches here; the combat Rally takes the helper's social action instead.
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
    if all(rally_attempt_spent(hold, context) for hold in holds):
        return _RALLY_SPENT_MESSAGE
    for hold in holds:
        stamp_rally_attempt(hold)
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


@dataclass
class RallyAction(Action):
    """Rally a friend: one action in a scene or a fight (#2706, #2015, #3771, #5353, #5354).

    In a fight it is declared for the round and takes only the helper's social action
    (#3771), rolled at resolution with the fight's extras
    (``world.combat.services.declarations.rally``); a Rally on a compelled ally also steadies
    her. When a fight is on for the target and not the helper, the helper joins it and
    declares in one step (#3771). Outside a fight it rolls at once. Both read one roll
    (``world.conditions.rally.rally_check``) and one set of outcome rows
    (``RallyOutcomeAward``); a landed Rally moves a place condition one level toward
    Fortified (#3771) and acts on any other hold by its row. A scene round allows one Rally a
    round per helper, and outside turns a hold can be rallied once a minute.

    Kwargs: ``target`` (the character from telnet, or a persona id from the web),
    ``target_persona_id``, ``condition_id`` (the condition to aim at), or
    ``ally_participant_id`` (the fight's web client), and ``resonance_id``, one of her
    resonances to kindle (a fight only).
    """

    # The web persona menu sends the face as an integer ``target`` (#5403).
    persona_target_kwargs: ClassVar[frozenset[str]] = Action.persona_target_kwargs | {"target"}

    key: str = "rally"
    name: str = "Rally"
    icon: str = "megaphone"
    category: str = "condition"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    action_category: ActionCategory | None = ActionCategory.SOCIAL

    def __post_init__(self) -> None:
        self.target_filters = TargetFilters(in_same_scene=True, exclude_self=True)

    def persona_not_worn_refusal(self, actor: ObjectDB, kwargs: dict[str, Any]) -> str | None:
        """A face not worn now is answered as somebody who is elsewhere is (#5403)."""
        if super().persona_not_worn_refusal(actor, kwargs) is None:
            return None
        return _RALLY_NOT_HERE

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
        if fighting is not None and fighting.encounter.status != RoundStatus.DECLARING:
            return ActionResult(success=False, message=NOT_IN_ACTIVE_ROUND_MESSAGE)
        if fighting is not None and kwargs.get("ally_participant_id") is not None:
            return _declare_rally_in_fight(fighting, kwargs)

        target, name = _rally_target(actor, kwargs)
        if target is None:
            return ActionResult(success=False, message=name)
        if fighting is not None:
            return _declare_rally_in_fight(fighting, {**kwargs, "target": target})
        # A helper outside the fight who rallies a fighter joins it (#3771).
        fight_result = _rally_in_a_fight(actor, target)
        if fight_result is not None:
            return fight_result
        return _rally_with_no_fight(actor, target, name, kwargs)


def _rally_with_no_fight(
    actor: ObjectDB, target: ObjectDB, name: str, kwargs: dict[str, Any]
) -> ActionResult:
    """A Rally with no fight on: the condition it names, else the worst hold on her."""
    from world.conditions.services import rally_target_instance  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        reconcile_where_they_stand,
    )

    sheet = target.character_sheet
    if sheet is not None:
        reconcile_where_they_stand(sheet)

    condition_id = _rally_condition_id(kwargs.get("condition_id"))
    instance = None
    if condition_id is not None:
        instance = rally_target_instance(target, condition_id=condition_id)
        if instance is None:
            return ActionResult(success=False, message="They don't seem to be fighting that.")
    return _rally_out_of_fight(actor, target, name, instance)


def _declare_rally_in_fight(participant: Any, kwargs: dict[str, Any]) -> ActionResult:
    """A Rally in a fight is declared now, on the helper's social action, rolled at resolution."""
    from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
        _NO_SUCH_ALLY_MSG,
        _NO_SUCH_RESONANCE_MSG,
        RALLY_DECLARED_MESSAGE,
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
    return ActionResult(success=True, message=RALLY_DECLARED_MESSAGE)


@transaction.atomic
def _rally_out_of_fight(
    actor: ObjectDB, target: ObjectDB, name: str, aimed: ConditionInstance | None = None
) -> ActionResult:
    """A Rally outside a fight rolls now and eases every hold on her (#5347).

    It rolls against the hold it names, else the worst. The one limit is the turn-aware try
    (``_spend_rally_try``): one a scene round, else once a minute per condition on
    ``ConditionInstance.last_rally_attempt_at``.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.conditions.rally import (  # noqa: PLC0415
        apply_rally_to_holds,
        rally_check,
        rally_outcome_name,
    )
    from world.conditions.services import struggle_situation  # noqa: PLC0415
    from world.conditions.struggle_outcomes import rally_outcome_for  # noqa: PLC0415

    check = rally_check(target, aimed=aimed)
    if check is None or check.hold is None:
        return ActionResult(success=False, message="They don't seem to be fighting anything.")
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.conditions.services import available_rally_holds  # noqa: PLC0415

    # The helper's own round decides the limit, as in ``_spend_rally_try``.
    helper_sheet = actor.character_sheet
    helper_round = None if helper_sheet is None else get_active_round_context(helper_sheet)
    available = available_rally_holds(check.holds, helper_round)
    if not available or (aimed and aimed not in available):
        return ActionResult(success=False, message=_RALLY_SPENT_MESSAGE)
    refusal = _spend_rally_try(actor, available)
    if refusal:
        return ActionResult(success=False, message=refusal)
    # Her conditions, gear and vow perks reach the rally like any struggle roll (#5353).
    result = perform_check_with_modifiers(
        actor,
        check.check_type,
        target_difficulty=check.difficulty,
        situation_ctx=struggle_situation(actor, target=target),
    )
    row = rally_outcome_for(result.outcome, result.success_level)
    message = apply_rally_to_holds(
        actor,
        available,
        row,
        name=name,
        outcome_name=rally_outcome_name(result.outcome, result.success_level),
    )
    return ActionResult(success=row.lands, message=message)


rally = RallyAction()
