"""The rally social verb."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from actions.errors import ActionDispatchError
from world.combat.constants import (
    ENTITY_TYPE_PC,
    RALLY_MISSED_MESSAGE,
    RALLY_RESULT_HEADING,
    ActionCategory,
    CombatAllegiance,
    OpponentStatus,
    ParticipantStatus,
    SurgeTriggerKind,
)
from world.combat.models import (
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    SustainedAction,
)
from world.combat.services.declarations.social_check import roll_social_check
from world.combat.services.encounter.participant import join_encounter, refuse_join
from world.combat.services.techniques.kindled_deed import award_rolled
from world.combat.surge_rolls import apply_rolled_surge, persona_name_of, surge_tuning_for
from world.combat.types import ActionOutcome
from world.fatigue.constants import EffortLevel
from world.magic.constants import KindlingActKind
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.combat.models import CombatEncounter, SurgeTuning
    from world.conditions.models import ConditionTemplate
    from world.magic.constants import PlaceStage
    from world.magic.models import KindledStrengthTier, Resonance
    from world.magic.types.kindling import KindledResonance
    from world.traits.models import CheckOutcome


def declare_rally(
    participant: CombatParticipant,
    ally: CombatParticipant | None,
    resonance: Resonance | None = None,
) -> CombatRoundAction:
    """Declare a Rally, which takes only the rallier's social action (#2015, #3771).

    The rallier may name one of the ALLY's resonances (#5124). It is recorded on the action;
    when the Rally resolves a kindled one surges more and an unkindled one is kindled for the
    fight. Naming a resonance the ally does not hold is refused. ``ally`` is None when the
    one being rallied has no seat in this fight, which is refused.

    The Rally is recorded as ``rally_target`` beside the rest of the round's declaration: a
    physical or mental focused action keeps its target, its passives and its ready flag, and
    only the social passive is cleared. A social focused action refuses the Rally, and so does
    a held sustained commitment. A whole-round maneuver declared earlier is replaced, because
    the newest declaration wins. A later declaration that takes the social action clears the
    Rally. This function only records the declaration.
    """
    encounter = participant.encounter
    _refuse_closed_declaration(encounter)

    if participant.status != ParticipantStatus.ACTIVE:
        msg = "Cannot rally: participant is no longer active in this encounter."
        raise ValueError(msg)

    _refuse_dead_rallier(participant.character_sheet)

    if ally is not None and ally.pk == participant.pk:
        msg = "Cannot rally yourself."
        raise ValueError(msg)
    _refuse_absent_ally(encounter, ally)

    if resonance is not None:
        from world.magic.services.kindling import holds_resonance  # noqa: PLC0415

        if not holds_resonance(ally.character_sheet, resonance):
            msg = "That is not one of their resonances."
            raise ValueError(msg)

    changes: dict[str, object] = {
        "rally_target": ally,
        "rally_resonance": resonance,
        "social_passive": None,
        **_changes_to_make_room(participant),
    }
    action, _ = CombatRoundAction.objects.update_or_create(
        participant=participant,
        round_number=encounter.round_number,
        defaults=changes,
        create_defaults={**changes, "effort_level": EffortLevel.LOW},
    )
    return action


def join_and_declare_rally(
    encounter: CombatEncounter,
    character_sheet: CharacterSheet,
    ally: CombatParticipant,
) -> CombatRoundAction:
    """Join the fight ``ally`` is in and declare a Rally on them (#3771).

    Helping someone who is in a fight puts the helper in it. Every refusal the join or the
    declaration can raise is checked before the join writes anything, so a refused helper
    neither joins nor declares. A fighter coming back keeps their row, so a commitment or a
    social action still on it refuses too.

    Raises:
        ValueError: The join or the Rally is refused.
    """
    refuse_join(encounter, character_sheet)
    _refuse_closed_declaration(encounter)
    _refuse_dead_rallier(character_sheet)
    _refuse_absent_ally(encounter, ally)
    returning = CombatParticipant.objects.filter(
        encounter=encounter, character_sheet=character_sheet
    ).first()
    if returning is not None:
        _changes_to_make_room(returning)
    return declare_rally(join_encounter(encounter, character_sheet), ally)


def _refuse_closed_declaration(encounter: CombatEncounter) -> None:
    """Raise unless ``encounter`` is taking declarations."""
    if encounter.status != RoundStatus.DECLARING:
        msg = (
            f"Cannot rally: encounter status is "
            f"'{encounter.get_status_display()}', expected 'Declaring'."
        )
        raise ValueError(msg)


def _refuse_dead_rallier(character_sheet: CharacterSheet) -> None:
    """Raise when the rallier is dead."""
    from world.vitals.services import is_dead  # noqa: PLC0415

    if is_dead(character_sheet):
        msg = "Cannot rally: character is dead."
        raise ValueError(msg)


def _refuse_absent_ally(encounter: CombatEncounter, ally: CombatParticipant | None) -> None:
    """Raise unless ``ally`` is fighting in ``encounter``."""
    if ally is None or ally.encounter_id != encounter.pk or ally.status != ParticipantStatus.ACTIVE:
        msg = "Rally target must be an active participant in this encounter."
        raise ValueError(msg)


def _changes_to_make_room(participant: CombatParticipant) -> dict[str, object]:
    """What this round's declaration has to give up so a Rally fits beside it.

    Nothing for a physical or mental declaration. A whole-round maneuver is replaced whole.

    Raises:
        ValueError: A held sustained commitment or a social focused action leaves no social
            action for the Rally.
    """
    round_number = participant.encounter.round_number
    held = SustainedAction.objects.filter(participant=participant, resolves_round__gte=round_number)
    if held.exists():
        msg = ActionDispatchError(ActionDispatchError.STILL_SUSTAINING).user_message
        raise ValueError(msg)

    existing = CombatRoundAction.objects.filter(
        participant=participant, round_number=round_number
    ).first()
    if existing is None:
        return {}
    if _takes_whole_round(existing.maneuver):
        return {
            "maneuver": None,
            "focused_action": None,
            "focused_category": None,
            "focused_opponent_target": None,
            "focused_ally_target": None,
            "effort_level": EffortLevel.LOW,
            "item_instance": None,
            "strike_thrown": False,
            "combo_upgrade": None,
            "cast_resonance": None,  # the replaced action's resonance goes with it (#5231)
            "is_ready": False,
        }
    if existing.focused_category == ActionCategory.SOCIAL:
        msg = "Cannot rally: your main action this round already uses your social action."
        raise ValueError(msg)
    return {}


def _takes_whole_round(maneuver: str | None) -> bool:
    """Whether ``maneuver`` resolves on its own and leaves no room for a Rally."""
    from world.combat.services.rounds.maneuvers import (  # noqa: PLC0415
        _STANDALONE_MANEUVER_RESOLVERS,
    )

    return maneuver in _STANDALONE_MANEUVER_RESOLVERS


def rally_survives(action: CombatRoundAction) -> bool:
    """Whether the round's declaration still holds its Rally (#3771).

    A later social passive, a social focused action or a whole-round maneuver takes the
    social action the Rally was using. Each of those declarations also clears
    ``rally_target``, so a declaration after it cannot bring the Rally back.
    """
    return (
        action.rally_target_id is not None
        and action.social_passive_id is None
        and action.focused_category != ActionCategory.SOCIAL
        and not _takes_whole_round(action.maneuver)
    )


def rally_resonance_choices(ally: CombatParticipant) -> list[KindledResonance]:
    """The ally's resonances a Rally may name, each with whether it is kindled now (#5124).

    Read in the ally's own round and mission, the same surroundings her panel and the Rally's
    resolution read. Callers show the name and the kindled flag, never the strength. This is
    one full kindling evaluation, so it is read for the one ally the rallier has picked, not
    for every fighter on the encounter payload.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        active_mission_for,
        kindled_resonances,
    )

    sheet = ally.character_sheet
    return kindled_resonances(
        sheet, resolution=CombatRoundContext(ally), mission=active_mission_for(sheet)
    )


def _surge_rallied_ally(  # noqa: PLR0913 - the surge's fixed inputs plus the kindled resonance
    rallier: CombatParticipant,
    ally: CombatParticipant,
    rally_outcome: CheckOutcome | None,
    tuning: SurgeTuning | None,
    difficulty: int,
    kindled_tier: KindledStrengthTier | None = None,
    resonance: Resonance | None = None,
) -> None:
    """The rallied ally's surge, banded by the Rally roll's outcome (#4737).

    A quiet no-op for an ally who left the encounter or died since the declaration.
    ``difficulty`` is the difficulty the Rally roll was made against, shown on the
    roll line; ``tuning`` is the already-read ``SurgeTuning`` (None looks it up).

    The band's intensity is scaled by the rallier's Rally surge intensity (the maneuver
    effect catalog, #4783: a percentage, base 100, plus the rallier's own modifiers such as
    a vow stat scaling row); the band's control change and condition are not scaled. When
    the scale is above 100% the roll line notes the extra intensity as ``surge +N``.

    ``kindled_tier`` is the strength at which the ally's named ``resonance`` was already
    kindled when the Rally was made (#5124): its ``dig_deep_scale_percent`` is added to the
    scale, and the cause names the resonance.
    """
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_value  # noqa: PLC0415
    from world.vitals.services import is_dead  # noqa: PLC0415

    if ally.status != ParticipantStatus.ACTIVE or is_dead(ally.character_sheet):
        return
    rallier_character = rallier.character_sheet.character
    intensity_scale = (
        effect_value(rallier.character_sheet, ManeuverEffectKey.RALLY_SURGE_INTENSITY) / 100
    )
    cause = f"{persona_name_of(rallier)} rallies {persona_name_of(ally)}."
    if kindled_tier is not None and resonance is not None:
        intensity_scale += kindled_tier.dig_deep_scale_percent / 100
        cause = f"{persona_name_of(rallier)} rallies {persona_name_of(ally)}'s {resonance.name}."
    apply_rolled_surge(
        encounter=rallier.encounter,
        participant=ally,
        trigger_kind=SurgeTriggerKind.RALLIED,
        outcome=rally_outcome,
        potency=difficulty,
        subject_sheet=rallier.character_sheet,
        intensity_scale=intensity_scale,
        source_character=rallier_character,
        tuning=tuning,
        cause=cause,
        vow_scaled=intensity_scale != 1,
    )


def _grant_free_dig_deeps(rallier: CombatParticipant, ally: CombatParticipant) -> None:
    """A successful Rally gives the ally free dig deeps, and tells her (#4738).

    The count is ``StrainConfig.free_dig_deeps_per_encouragement``. A quiet no-op for an ally
    with no combat engagement here or when the count is 0.

    The grant, the cached engagement and the message all wait for the round's transaction
    to commit (``transaction.on_commit``). The round resolves inside one atomic block, and a
    round that rolls back would leave the identity-mapped engagement holding a free dig deep
    the database never kept; written after the commit, nothing is there to undo and a player
    never sees or spends a free dig deep the database does not hold.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.combat.dig_deep import combat_engagement_of, grant_free_dig_deeps  # noqa: PLC0415
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415

    count = get_strain_config().free_dig_deeps_per_encouragement
    if count <= 0:
        return
    giver_sheet = rallier.character_sheet
    giver_name = persona_name_of(rallier)

    def _grant() -> None:
        engagement = combat_engagement_of(ally)
        if engagement is None:
            return
        grant_free_dig_deeps(engagement, count, giver_sheet)
        noun = "a free dig deep" if count == 1 else f"{count} free dig deeps"
        ally.character_sheet.character.msg(f"{giver_name}'s encouragement gives you {noun}.")

    transaction.on_commit(_grant)


def _resolve_rally(
    participant: CombatParticipant,
    action: CombatRoundAction,
) -> ActionOutcome:
    """Resolve a declared Rally: the one Rally action's fight half (#2015, #3771, #5353, #5354).

    The Rally was declared on the rallier's social action (``rally_target``, #3771). The roll
    is the one Rally roll (``world.conditions.rally.rally_check``): against the worst hold on
    the ally, its Break Free check at its Break Free difficulty; with no hold, the RALLIED
    surge tuning's check at the base rally difficulty. With neither nothing is rolled and
    nothing happens; the Required content dashboard lists a missing tuning. Against an ally
    carrying a place condition (#3771) the roll meets at least the place's difficulty, and a
    success also moves that condition (the worse stage first) one level and tells both of
    them; the place condition is moved by that rule and not by the outcome rows.

    The outcome's ``RallyOutcomeAward`` row says what lands: on the hold, the same ease and
    Break Free bonus a Rally outside a fight gives; in the fight, the Rally success condition
    (Inspired), free dig deeps, and allied summons' morale. Whatever the roll, the ally then
    gets a rolled surge (#4737): the outcome picks the band, so a better rally never surges
    her less.
    """
    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))
    ally = action.rally_target
    if ally is not None:
        _resolve_rolled_rally(participant, action, ally)
    return outcome


def _resolve_rolled_rally(
    participant: CombatParticipant, action: CombatRoundAction, ally: CombatParticipant
) -> None:
    """Roll the one Rally roll and apply its outcome row in the fight."""
    from world.combat.services.encounter.config import (  # noqa: PLC0415
        get_social_maneuver_config,
    )
    from world.conditions.rally import apply_rally_to_hold, rally_check  # noqa: PLC0415
    from world.conditions.services import apply_condition  # noqa: PLC0415
    from world.conditions.struggle_outcomes import rally_outcome_for  # noqa: PLC0415

    ally_character = ally.character_sheet.character
    place_condition, place_difficulty = _place_hold_on(ally)
    check = rally_check(ally_character)
    if check is None:
        return
    hold = check.hold
    if hold is not None and place_condition is not None and hold.condition_id == place_condition.pk:
        hold = None  # a place condition moves by its own rule (#3771), not by outcome rows
    difficulty = max(check.difficulty, place_difficulty)
    rally_result = roll_social_check(
        participant,
        check.check_type,
        difficulty,
        # A strained compulsion resist (#4802) lands its penalty on the rally roll.
        extra_modifiers=-action.compulsion_penalty,
    )
    success_level = rally_result.success_level or 0
    # #5124: the Rally's own roll earns what the act feeds (an ally encouraged).
    award_rolled(
        participant,
        action,
        kind=KindlingActKind.SOCIAL,
        what="Rallied",
        outcome=rally_result.outcome,
        check_type=rally_result.check_type,
        target=ally.character_sheet if ally is not None else None,
    )
    # Read before this Rally writes anything: a resonance she kindles does not surge itself.
    named = action.rally_resonance
    kindled_tier = _kindled_tier_of(ally, named) if named else None
    row = rally_outcome_for(rally_result.outcome, success_level)
    rallier_character = participant.character_sheet.character
    if hold is not None:
        rallier_character.msg(
            apply_rally_to_hold(rallier_character, hold, row, name=persona_name_of(ally))
        )
    if row.inspires:
        inspired = get_social_maneuver_config().rally_success_condition
        if inspired is not None:
            apply_condition(
                ally_character,
                inspired,
                source_character=rallier_character,
                source_description="Rallied in combat.",
            )
    if row.grants_free_dig_deeps:
        _grant_free_dig_deeps(participant, ally)
    if row.restores_summon_morale:
        _restore_ally_summon_morale(participant, success_level)
    if place_condition is not None:
        if success_level >= 1:
            _ease_place_hold(participant, ally, place_condition, rally_result)
        else:
            _tell_of_miss(participant, ally, rally_result.outcome, at_a_place=True)
    _surge_rallied_ally(
        participant,
        ally,
        rally_result.outcome,
        surge_tuning_for(SurgeTriggerKind.RALLIED, warn=False),
        difficulty,
        kindled_tier=kindled_tier,
        resonance=named,
    )
    _kindle_rallied_resonance(participant, ally, named, rally_result.outcome)


def _ease_place_hold(
    participant: CombatParticipant,
    ally: CombatParticipant,
    place_condition: ConditionTemplate,
    rally_result: CheckResult,
) -> None:
    """A landed Rally moves the ally's place condition one level and tells both (#3771)."""
    from world.conditions.services import (  # noqa: PLC0415
        rally_target_instance,
        record_rally_landed,
    )
    from world.magic.services.place_conditions import move_one_level  # noqa: PLC0415

    reached = rally_target_instance(ally.character_sheet.character, condition_id=place_condition.pk)
    if reached is not None:
        record_rally_landed(reached)
    reached_stage = move_one_level(ally.character_sheet, place_condition)
    if reached_stage is not None:
        _tell_of_eased_hold(participant, ally, place_condition, reached_stage, rally_result.outcome)


def _place_hold_on(ally: CombatParticipant) -> tuple[ConditionTemplate | None, int]:
    """The place condition a Rally on ``ally`` moves, and the least difficulty it rolls.

    Reconciles the ally first, so a scene that started after they arrived is honoured. Of two
    place conditions the worse stage is the one moved. ``(None, 0)`` when they carry none.
    """
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        place_difficulty_floor,
        reconcile_where_they_stand,
        strongest_place_instance,
    )

    sheet = ally.character_sheet
    character = sheet.character
    reconcile_where_they_stand(sheet)
    instance = strongest_place_instance(character)
    if instance is None:
        return None, 0
    return instance.condition, place_difficulty_floor(character, instance.condition_id) or 0


def _rally_heading(ally: CombatParticipant, outcome: CheckOutcome | None) -> str:
    """The line that heads what a Rally on ``ally`` tells the rallier, with the result."""
    heading = RALLY_RESULT_HEADING.format(name=persona_name_of(ally))
    return heading if outcome is None else f"{heading}: {outcome.name}"


def _tell_of_eased_hold(
    rallier: CombatParticipant,
    ally: CombatParticipant,
    place_condition: ConditionTemplate,
    reached: PlaceStage,
    outcome: CheckOutcome | None,
) -> None:
    """Tell the rallier and the ally which level the Rally moved the ally to (#3771).

    ``tell_condition_change`` sends them once the round's transaction commits, so a
    rolled-back round says nothing.
    """
    from world.magic.constants import PLACE_LINE_GOOD_TONE  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        rally_eased_lines,
        tell_condition_change,
    )

    ally_character = ally.character_sheet.character
    rallier_character = rallier.character_sheet.character
    rallier_line, ally_line = rally_eased_lines(
        persona_name_of(rallier),
        persona_name_of(ally),
        ally_character,
        place_condition,
        reached,
    )
    for line in (_rally_heading(ally, outcome), rallier_line):
        tell_condition_change(rallier_character, line, tone=PLACE_LINE_GOOD_TONE)
    tell_condition_change(ally_character, ally_line, tone=PLACE_LINE_GOOD_TONE)


def _tell_of_miss(
    rallier: CombatParticipant,
    ally: CombatParticipant,
    outcome: CheckOutcome | None,
    *,
    at_a_place: bool,
) -> None:
    """Tell the rallier their Rally missed, once the round's transaction commits (#3771).

    A miss against a place condition reads as a place warning, its heading as harm on a
    Critical Failure.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX  # noqa: PLC0415
    from world.magic.constants import PLACE_LINE_BAD_TONE, PLACE_LINE_FEED_KIND  # noqa: PLC0415

    character = rallier.character_sheet.character
    heading = _rally_heading(ally, outcome)
    if not at_a_place:
        lines = [heading, RALLY_MISSED_MESSAGE]
    else:
        warning = {"type": PLACE_LINE_FEED_KIND}
        botched = outcome is not None and outcome.success_level <= BOTCH_SUCCESS_LEVEL_MAX
        headed = {**warning, "tone": PLACE_LINE_BAD_TONE} if botched else warning
        lines = [(heading, headed), (RALLY_MISSED_MESSAGE, warning)]
    for line in lines:
        transaction.on_commit(partial(character.msg, line))


def _restore_ally_summon_morale(participant: CombatParticipant, success_level: int) -> None:
    """Restore allied summons' morale on a great rally."""
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_value  # noqa: PLC0415

    # Each success level restores the rallier's Rally morale (the maneuver effect
    # catalog, #4783: base 15, plus the rallier's own modifiers).
    restore = success_level * effect_value(
        participant.character_sheet, ManeuverEffectKey.RALLY_MORALE
    )
    ally_summons = CombatOpponent.objects.filter(
        encounter=participant.encounter,
        status=OpponentStatus.ACTIVE,
        allegiance=CombatAllegiance.ALLY,
    )
    for opp in ally_summons:
        opp.morale = min(opp.max_morale, opp.morale + restore)
        opp.save(update_fields=["morale"])


def _kindled_tier_of(ally: CombatParticipant, resonance: Resonance) -> KindledStrengthTier | None:
    """The strength the ally's named resonance is kindled at now, in her round, or None."""
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services.kindling import active_mission_for, kindled_for  # noqa: PLC0415

    sheet = ally.character_sheet
    return kindled_for(
        sheet,
        resonance,
        resolution=CombatRoundContext(ally),
        mission=active_mission_for(sheet),
    ).tier


def _kindle_rallied_resonance(
    rallier: CombatParticipant,
    ally: CombatParticipant,
    resonance: Resonance | None,
    outcome: CheckOutcome | None,
) -> None:
    """Kindle the ally's named resonance for this fight at the strength the roll earned (#5124).

    A quiet no-op with no named resonance, for an ally who left or died since the
    declaration, or when the roll's outcome has no ``RallyKindlingStrength`` row.
    """
    from world.magic.services.kindling import record_rally_kindling  # noqa: PLC0415
    from world.vitals.services import is_dead  # noqa: PLC0415

    if resonance is None or ally.status != ParticipantStatus.ACTIVE:
        return
    if is_dead(ally.character_sheet):
        return
    record_rally_kindling(
        ally=ally.character_sheet,
        resonance=resonance,
        rallier=rallier.character_sheet,
        encounter=rallier.encounter,
        outcome=outcome,
    )
