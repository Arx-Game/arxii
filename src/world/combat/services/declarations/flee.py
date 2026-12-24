"""Declaring and resolving flight."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.constants import ModifierSourceKind
from world.checks.services import (
    difficulty_points,
    difficulty_step_points,
    record_consequence_outcome,
)
from world.checks.types import ModifierContribution
from world.combat import services as _svc
from world.combat.constants import (
    ENTITY_TYPE_PC,
    FLEE_PARTIAL_SUCCESS_LEVEL,
    CombatAllegiance,
    CombatManeuver,
    EngagementLockStatus,
    OpponentStatus,
    ParticipantStatus,
)
from world.combat.models import (
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    EngagementLock,
    FleeTierModifier,
)
from world.combat.services.declarations.round_action import upsert_round_action
from world.combat.services.declarations.social_check import _record_combat_consequence
from world.combat.services.encounter.config import get_flee_config
from world.combat.services.techniques.kindled_deed import award_rolled
from world.combat.types import ActionOutcome
from world.conditions.services import spend_contributing_conditions
from world.fatigue.constants import EffortLevel
from world.magic.constants import KindlingActKind
from world.mechanics.constants import ManeuverEffectKey
from world.mechanics.effect_targets import effect_values
from world.scenes.constants import RoundStatus
from world.scenes.level_services import scene_level
from world.scenes.services import persona_names_for_sheets

if TYPE_CHECKING:
    from world.combat.models import CombatEncounter, FleeConfig
    from world.scenes.models import Interaction


def declare_flee(participant: CombatParticipant) -> CombatRoundAction:
    """Declare intent to flee -- passives-only maneuver, auto-ready.

    Creates or replaces the current round's CombatRoundAction with no
    focused action and maneuver=FLEE. Flee resolves as a real check at
    round resolution (_resolve_flee); the participant remains ACTIVE until
    the check succeeds.
    """
    from world.vitals.services import is_dead  # noqa: PLC0415

    encounter = participant.encounter

    # Encounter status check
    if encounter.status != RoundStatus.DECLARING:
        msg = (
            f"Cannot flee: encounter status is "
            f"'{encounter.get_status_display()}', expected 'Declaring'."
        )
        raise ValueError(msg)

    if participant.status != ParticipantStatus.ACTIVE:
        msg = "Cannot flee: participant is no longer active in this encounter."
        raise ValueError(msg)

    # Vitality check — dead characters cannot flee. Unconscious / dying
    # characters may still be dragged out (flee is passives-only).
    if is_dead(participant.character_sheet):
        msg = "Cannot flee: character is dead."
        raise ValueError(msg)
    action, _ = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": None,
            "focused_category": None,
            "effort_level": EffortLevel.VERY_LOW,
            "focused_opponent_target": None,
            "focused_ally_target": None,
            "maneuver": CombatManeuver.FLEE,
            "rally_target": None,  # a whole-round maneuver drops the Rally (#3771)
            "rally_resonance": None,
            "physical_passive": None,
            "social_passive": None,
            "mental_passive": None,
            "combo_upgrade": None,
            "cast_resonance": None,  # a re-declaration drops the last cast's resonance (#5231)
            "is_ready": True,
        },
    )
    return action


def _take_the_struck_body_out(participant: CombatParticipant) -> None:
    """A hostile cast made its target an opponent; one who flees leaves as that too (#5753).

    A duelist's body (``mirrors_participant``) stays: ``resolve_duel_end`` reads the flight.
    """
    for body in CombatOpponent.objects.filter(
        encounter=participant.encounter,
        objectdb=participant.character_sheet.character,
        mirrors_participant__isnull=True,
        status=OpponentStatus.ACTIVE,
    ):
        body.status = OpponentStatus.FLED
        body.save(update_fields=["status"])


def _create_flee_interaction(
    participant: CombatParticipant, action: CombatRoundAction
) -> Interaction | None:
    """The flee's ACTION-mode Interaction anchor, linked to ``action`` (mirrors the tail of
    _resolve_pc_action). None when the sheet has no persona to sign it."""
    from world.combat.interaction_services import (  # noqa: PLC0415
        create_action_interaction,
        link_round_action,
    )

    interaction = create_action_interaction(
        participant=participant,
        round_number=action.round_number,
        summary_label="Flee",
    )
    if interaction is not None:
        link_round_action(action, interaction)
    return interaction


def _deliver_flee_interaction(interaction: Interaction, encounter: CombatEncounter) -> None:
    """Push the flee row live; telnet reads the roll's line now, ahead of the narration."""
    from world.mechanics.reactions import tell_recorded_rolls_to_non_web  # noqa: PLC0415
    from world.scenes.interaction_services import push_interaction  # noqa: PLC0415

    push_interaction(interaction)
    tell_recorded_rolls_to_non_web(interaction, location=encounter.room, immediate=True)


def _flee_difficulty(encounter: CombatEncounter, config: FleeConfig) -> int:
    """The points flight from ``encounter`` rolls against (#5405).

    The strongest active enemy's level (else the scene's level) plus the config's levels,
    then the single worst (max) modifier among the active enemies' tiers.
    """
    # One values_list + one filter — no queries in loops.
    enemies = list(
        CombatOpponent.objects.filter(
            encounter=encounter,
            status=OpponentStatus.ACTIVE,
            allegiance=CombatAllegiance.ENEMY,
        ).values_list("tier", "level")
    )
    active_tiers = {tier for tier, _level in enemies}
    strongest = max((level for _tier, level in enemies), default=None)
    if strongest is None:
        strongest = scene_level(encounter.scene)
    anchor = strongest + config.base_difficulty_level
    tier_modifiers = dict(
        FleeTierModifier.objects.filter(tier__in=active_tiers).values_list(
            "tier", "difficulty_modifier_tenths"
        )
    )
    tier_term = max((tier_modifiers.get(tier, 0) for tier in active_tiers), default=0)
    return difficulty_points(anchor) + difficulty_step_points(tier_term, anchor)


def _resolve_flee(
    participant: CombatParticipant,
    action: CombatRoundAction,
) -> ActionOutcome:
    """Resolve a declared flee as a graded check (#878).

    The check starts FleeConfig.base_difficulty_level levels above the strongest active enemy
    opponent, or above the scene's level with none (#5405). Difficulty = that level's points +
    max(FleeTierModifier over active enemies' tiers); zero active enemies → tier term 0 (no
    auto-success). Allied opponents count for neither.
    Each same-round COVER declaration by an ACTIVE participant whose
    focused_ally_target is this participant adds that coverer's Cover escape
    bonus (the maneuver effect catalog).

    Graded outcome by success_level: Partial Success (0) or better escapes
    (status → FLED); Partial Success and below applies the selected pool consequence
    (Partial Success = escape at a cost; Failure and Critical Failure = stays ACTIVE,
    #5424). Botch severity is authored in the pool's Critical Failure entries, not
    special-cased here.
    """
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        resolve_pool_consequences,
        select_consequence,
    )
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))
    config = get_flee_config()
    encounter = participant.encounter

    difficulty = _flee_difficulty(encounter, config)

    # Cover: each ally covering the fleer this round adds the Cover escape bonus the
    # catalog gives THAT coverer (base plus their own modifiers), labelled with their
    # name. One query for the cover actions, one batched name lookup, and the catalog row
    # and its targets read once (``effect_values``); only each coverer's own modifier
    # totals are read per coverer. Routed through the shared modifier
    # seam (the same idiom as effort in CombatTechniqueResolver._roll_check) so the
    # recorded provenance carries a labeled contribution per coverer.
    coverers = [
        cover_action.participant
        for cover_action in CombatRoundAction.objects.filter(
            participant__encounter=encounter,
            participant__status=ParticipantStatus.ACTIVE,
            round_number=action.round_number,
            maneuver=CombatManeuver.COVER,
            focused_ally_target=participant,
        )
        .select_related("participant__character_sheet__character")
        .order_by("pk")
    ]
    cover_names = persona_names_for_sheets(c.character_sheet_id for c in coverers)
    cover_bonuses = effect_values(
        (c.character_sheet for c in coverers), ManeuverEffectKey.COVER_ESCAPE_BONUS
    )
    extra_contributions: list[ModifierContribution] = [
        ModifierContribution(
            source_kind=ModifierSourceKind.CHARACTER,
            source_label="Covered by "
            + cover_names.get(coverer.character_sheet_id, coverer.character_sheet.character.key),
            value=cover_bonuses[coverer.character_sheet_id],
        )
        for coverer in coverers
    ]
    # Bond combat bonus (#2021): relationship co-combatant passive.
    from world.relationships.services import bond_combat_bonus  # noqa: PLC0415

    extra_contributions.extend(bond_combat_bonus(participant.character_sheet, encounter))
    breakdown = _svc.collect_check_modifiers(
        participant.character_sheet,
        config.check_type,
        scene=encounter.scene,
        extra_contributions=extra_contributions,
    )

    consequences = (
        resolve_pool_consequences(config.consequence_pool)
        if config.consequence_pool_id is not None
        else []
    )
    character = participant.character_sheet.character
    # Created before the draw so the wheel reaches everyone the Interaction reaches.
    interaction = _create_flee_interaction(participant, action)
    pending = select_consequence(
        character,
        config.check_type,
        difficulty,
        consequences,
        interaction=interaction,
        # A strained compulsion resist (#4802) lands its penalty on the flee roll.
        extra_modifiers=breakdown.extra_modifiers_total - action.compulsion_penalty,
    )
    spend_contributing_conditions(breakdown)

    success_level = pending.check_result.success_level
    # #5124: the flee roll earns what the act feeds (any act while a feeling holds).
    award_rolled(
        participant,
        action,
        kind=KindlingActKind.OTHER,
        what="Fled",
        outcome=pending.check_result.outcome,
        check_type=pending.check_result.check_type,
    )
    escaped = success_level >= FLEE_PARTIAL_SUCCESS_LEVEL
    consequence_applies = success_level <= FLEE_PARTIAL_SUCCESS_LEVEL

    if escaped:
        participant.status = ParticipantStatus.FLED
        participant.save(update_fields=["status"])
        _take_the_struck_body_out(participant)

        # Release any active engagement lock the fleeing PC held (#3386):
        # fleeing shouldn't leave a phantom pairing behind.
        from world.combat.constants import LockBreakReason  # noqa: PLC0415
        from world.combat.engagement_locks import break_engagement_lock  # noqa: PLC0415

        active_lock = EngagementLock.objects.filter(
            participant=participant,
            status=EngagementLockStatus.ACTIVE,
        ).first()
        if active_lock is not None:
            break_engagement_lock(active_lock, reason=LockBreakReason.FLEE)

        # Combat-owned engagement teardown on successful flee (#872).
        from world.mechanics.constants import EngagementType  # noqa: PLC0415
        from world.mechanics.services import end_engagement  # noqa: PLC0415

        end_engagement(
            participant.character_sheet.character,
            EngagementType.COMBAT,
            source=participant.encounter,
        )

    # ACTION-mode Interaction anchor + live broadcast (mirrors the tail of
    # _resolve_pc_action).
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        render_flee_outcome_narration,
    )

    if consequence_applies and config.consequence_pool_id is not None:
        apply_resolution(pending, ResolutionContext(character=character))
        _record_combat_consequence(
            participant.character_sheet,
            config.check_type,
            config.consequence_pool,
            pending,
            breakdown,
            interaction=interaction,
            summary="flee attempt",
        )
    elif interaction is not None:
        # A clean escape, or a flee with no pool, still shows its roll: a roll with no pool
        # and no selected consequence.
        record_consequence_outcome(
            participant.character_sheet,
            config.check_type,
            None,
            None,
            breakdown,
            combat_interaction=interaction,
            summary="flee attempt",
            check_result=pending.check_result,
        )
    if interaction is not None:
        _deliver_flee_interaction(interaction, encounter)

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    narration = render_flee_outcome_narration(
        # The persona this PC is CURRENTLY presenting as, not str(participant)
        # -> "Sheet for {key}" (#4091 fix round 2). One call per action, not a
        # per-participant loop.
        actor_label=active_persona_for_sheet(participant.character_sheet).name,
        escaped=escaped,
        at_cost=escaped and consequence_applies,
    )
    broadcast_action_outcome(encounter=encounter, narration=narration)

    return outcome
