"""Resolving an NPC attack."""

from __future__ import annotations

from functools import partial
import random
from typing import TYPE_CHECKING

from flows.constants import EventName
from flows.events.payloads import AttackPreResolvePayload
from world.checks.constants import (
    CRITICAL_SUCCESS_TIER_MIN_LEVEL,
    LevelTarget,
    ModifierSourceKind,
)
from world.checks.services import level_opposition, own_level_points
from world.checks.types import ModifierContribution
from world.combat import services as _svc
from world.combat.constants import StrikeDelivery, TargetingMode, wind_penalty
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
    ThreatPoolEntry,
)
from world.combat.services.auto_pull import auto_pull_for_defense
from world.combat.services.defenselessness import UNDEFENDED_LEVEL, undefended_level
from world.combat.services.npc.defense_roll import record_defense_roll
from world.combat.services.npc.npc_movement import strike_pool_key
from world.combat.services.npc.npc_targeting import _set_npc_action_targets
from world.combat.services.npc.player_defense import (
    barrier_pool_for,
    land_npc_blow,
    no_landed_blow,
    npc_attack_grade,
    roll_boost_contributions,
    toughness_modifiers_total,
)
from world.combat.services.npc.windup import _declare_windup_attack
from world.combat.services.reactions import (
    choose_dodge,
    covered_place,
    dodge_label,
    land_dodge,
    make_dodge,
    reaction_penalty,
    record_dodge,
)
from world.combat.services.techniques.kindled_deed import award_defense_deed
from world.combat.types import DefenseResult
from world.conditions.services import spend_contributing_conditions
from world.covenants.style_fit import style_fit_for_defense
from world.vitals.harm.services import deal_harm

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.areas.positioning.models import Position
    from world.checks.models import CheckType
    from world.checks.types import CheckResult
    from world.combat.services.reactions import Dodge
    from world.scenes.models import Interaction
    from world.vitals.harm.types import HarmResult

    PerformCheckFn = Callable[..., CheckResult]


def _execute_npc_attack(  # noqa: PLR0913
    *,
    opponent: CombatOpponent,
    eligible: list[ThreatPoolEntry],
    encounter: CombatEncounter,
    target_pool: list,
    targeting_participants: bool,
    rotation: int,
    threat_map: dict[int, int] | None,
    shield_participant_ids: set[int] | None,
    actions: list[CombatOpponentAction],
    pools: dict[tuple[str, bool], list] | None = None,
) -> bool:
    """Execute one NPC attack, appending to *actions* or declaring a windup.

    Picks a weighted-random threat entry; if it has ``windup_rounds > 0``
    declares a pending windup attack (no immediate row). Otherwise creates a
    ``CombatOpponentAction`` row and sets its targets.

    ``pools`` (#4607) narrows the pool to the targets the CHOSEN entry can strike this
    round, keyed by ``strike_pool_key`` (``reachable_pools``: a wind-up only from where
    the opponent stands, else after moving); the caller passes only entries with someone
    in reach. Returns True when a wind-up was declared.

    Args:
        opponent: The attacking ``CombatOpponent``.
        eligible: Eligible (off-cooldown) threat pool entries.
        encounter: The active ``CombatEncounter``.
        target_pool: The resolved target pool for this round.
        targeting_participants: Whether targeting uses participants.
        rotation: The attack index within the round (for rotation logic).
        threat_map: Optional threat-map for target selection.
        shield_participant_ids: Optional set of shield-bearing participant IDs.
        actions: The accumulator list to append created actions to.
        pools: Optional reachable targets per ``strike_pool_key`` (see above).
    """
    weights = [e.weight for e in eligible]
    chosen = random.choices(eligible, weights=weights, k=1)[0]  # noqa: S311 # NOSONAR game RNG, not crypto
    if pools is not None:
        target_pool = pools.get(strike_pool_key(chosen)) or target_pool

    # Telegraphed wind-up (#2637 design 2-3): a windup_rounds entry commits
    # to a PendingOpponentAttack instead of a same-round CombatOpponentAction.
    # No CombatOpponentAction row exists for this attack until it matures.
    if chosen.windup_rounds > 0:
        _declare_windup_attack(
            opponent,
            chosen,
            encounter,
            target_pool,
            targeting_participants=targeting_participants,
            rotation=rotation,
            threat_map=threat_map,
            shield_participant_ids=shield_participant_ids,
        )
        return True

    action = CombatOpponentAction.objects.create(
        opponent=opponent,
        round_number=encounter.round_number,
        threat_entry=chosen,
    )
    _set_npc_action_targets(
        action,
        chosen,
        target_pool,
        targeting_participants=targeting_participants,
        rotation=rotation,
        threat_map=threat_map,
        shield_participant_ids=shield_participant_ids,
    )
    actions.append(action)
    return False


def _missile_wind_contribution(
    opponent_action: CombatOpponentAction, participant: CombatParticipant
) -> ModifierContribution | None:
    """The wind's penalty on a PC's defense against an NPC's missile, or None (#1555).

    Only MISSILE-delivered threat entries with a defense roll are affected; flat
    base_damage entries (no defense_check_type) never reach the defense roll.
    """
    room = participant.encounter.room
    if opponent_action.threat_entry.delivery != StrikeDelivery.MISSILE or room is None:
        return None
    from world.locations.constants import StatKey  # noqa: PLC0415
    from world.locations.services import felt_exposure  # noqa: PLC0415

    wind_mod = wind_penalty(felt_exposure(room, stat_key=StatKey.WIND))
    if not wind_mod:
        return None
    return ModifierContribution(
        source_kind=ModifierSourceKind.SCENE,
        source_label="Wind",
        # The enemy shoots, so the wind costs it a share of a rank at its own level (#6099).
        value=-own_level_points(wind_mod, opponent_action.opponent.level),
    )


def _with_wind_and_edge(
    contributions: list[ModifierContribution],
    opponent_action: CombatOpponentAction,
    participant: CombatParticipant,
) -> list[ModifierContribution]:
    """``contributions`` plus the wind's penalty and the affinity edge on this defence roll.

    Wind-as-mechanic (#1555) symmetry: the same gale that ruins a PC's missile shot ruins an
    NPC's. The affinity edge (#5347) is read from her aura on this one roll: her edge over the
    attacker, or the attacker's edge over her shrunk by her affinity skill. Both are added here,
    before ``collect_check_modifiers``, so the roll counts each once.
    """
    from world.magic.services.edges import defence_edge_modifier  # noqa: PLC0415

    extra = [
        contribution
        for contribution in (
            _missile_wind_contribution(opponent_action, participant),
            defence_edge_modifier(participant.character_sheet, opponent_action.opponent),
        )
        if contribution is not None
    ]
    return [*contributions, *extra]


def _npc_attack_cancelled(
    opponent_action: CombatOpponentAction, participant: CombatParticipant
) -> bool:
    character = participant.character_sheet.character
    room = character.location
    if room is None:
        return False
    payload = AttackPreResolvePayload(
        attacker=opponent_action.opponent, targets=[character], weapon=None, action=opponent_action
    )
    return _svc.emit_event(EventName.ATTACK_PRE_RESOLVE, payload, location=room).was_cancelled()


def _prepare_defense_dodge(
    participant: CombatParticipant, check_type: CheckType, covered: Position | None
) -> tuple[Dodge | None, int]:
    dodge = choose_dodge(participant, covered_position=covered)
    if dodge is None:
        return None, 0
    # Her saved defensive pull, the first time she is attacked this round (#5066).
    auto_pull_for_defense(participant, dodge, check_type)
    dodge = make_dodge(participant, dodge)
    if dodge is None:
        return None, 0
    modifier = dodge.strength - reaction_penalty(participant)
    record_dodge(participant)
    return dodge, modifier


def resolve_flat_npc_attack(
    opponent_action: CombatOpponentAction,
    participant: CombatParticipant,
    *,
    interaction_factory: Callable[[], Interaction] | None = None,
) -> HarmResult:
    """One NPC attack at one PC for an entry with no defense check authored (#5350).

    She has nothing to roll against it, so the blow lands as a critical hit, the same one a
    blow that skips her defense roll is (``UNDEFENDED_LEVEL``), and it goes through
    ``land_npc_blow`` as every other blow does: a barrier defender's pool soaks it, her forms
    soften it, and the toughness roll's cap is the grade's own ceiling.
    ``interaction_factory`` returns the row her injury rolls are recorded on.
    """
    character = participant.character_sheet.character
    landed = land_npc_blow(
        opponent_action,
        participant,
        None,
        defense_success_level=UNDEFENDED_LEVEL,
        npc_grade=CRITICAL_SUCCESS_TIER_MIN_LEVEL,
        barrier=barrier_pool_for(character),
        is_area=opponent_action.threat_entry.targeting_mode != TargetingMode.SINGLE,
    )
    harm = landed.harm.with_recording(row=interaction_factory)
    return deal_harm(participant.character_sheet, harm)


def resolve_npc_attack(
    opponent_action: CombatOpponentAction,
    participant: CombatParticipant,
    check_type: CheckType,
    *,
    perform_check_fn: PerformCheckFn | None = None,
    interaction_factory: Callable[[], Interaction] | None = None,
) -> DefenseResult:
    """Resolve one NPC attack against one PC via a defensive check.

    The PC rolls ``perform_check`` against the NPC's attack. The success
    level determines a damage multiplier applied to the threat entry's
    ``base_damage``.

    #2536 slice 3 Task 6: this is the ONLY defense-check site in v1 that
    threads a ``SituationContext`` with ``attacker`` populated
    (``opponent_action.opponent``) into ``perform_check`` — making
    CHECK_BONUS/TIER_FLOOR/BOTCH_IMMUNITY situational perks, including
    ``Situation.ATTACKER_AFFINITY``-gated ones, live on the defender's roll.

    Args:
        opponent_action: The NPC's chosen action for the round.
        participant: The targeted PC.
        check_type: The CheckType matching the attack's category.
        perform_check_fn: Optional callable override for testing. Defaults
            to ``world.checks.services.perform_check``.
        interaction_factory: The NPC action's Narrator ACTION interaction (#4884). Given,
            the defender's roll is recorded on it as a ``ConsequenceOutcome`` with its
            breakdown (``world.combat.services.npc.defense_roll``), and so are the rolls
            for the injuries the blow makes. The row is pushed
            after the NPC action has recorded every target's roll on it.

    Returns:
        A ``DefenseResult`` containing the check outcome and what the blow came to: the
        damage dealt and the injuries it made (``deal_harm``).
    """
    if perform_check_fn is None:
        from world.checks.services import perform_check as perform_check_fn  # noqa: PLC0415

    character = participant.character_sheet.character

    if _npc_attack_cancelled(opponent_action, participant):
        harm = no_landed_blow(opponent_action).harm.with_recording(row=interaction_factory)
        return DefenseResult(
            success_level=0,
            damage_multiplier=0.0,
            final_damage=0,
            damage_result=deal_harm(participant.character_sheet, harm),
        )

    # Route the defensive check through the shared modifier seam so it honors
    # every character-side source — fashion (perception-relative, scene-derived),
    # covenant-role / equipment-walk, persistent CharacterModifiers, and
    # conditions — exactly as the offense roll does (#750, #512). The perceiving
    # society is derived from the encounter's scene; ``collect_check_modifiers``
    # self-limits (a fashion bonus only lands when ``check_type`` has a scoped
    # modifier_target and the scene's society has a matching in-vogue style).
    # Bond combat bonus (#2021): relationship co-combatant passive.
    from world.relationships.services import bond_combat_bonus  # noqa: PLC0415

    bond_contributions = bond_combat_bonus(
        participant.character_sheet,
        participant.encounter,
    )

    # Wind-as-mechanic (#1555) symmetry and the affinity edge (#5347), each counted once.
    bond_contributions = _with_wind_and_edge(bond_contributions, opponent_action, participant)

    # What boosts add to the defense roll and to the toughness roll that follows a hit
    # (#5424): the vow's bonuses and pulls on the defense roll and fight intensity on both.
    damage_type = opponent_action.threat_entry.damage_type
    defense_contributions = roll_boost_contributions(
        participant, check_type, target=LevelTarget.DEFENSE, damage_type=damage_type
    )
    toughness_contributions = roll_boost_contributions(
        participant, check_type, target=LevelTarget.TOUGHNESS, damage_type=damage_type
    )
    bond_contributions = [*bond_contributions, *defense_contributions]

    # The defender's style skill (#4884) counts while every worn armor kind and every
    # held vow is on their combat style. The defense type applies either way.
    style_fit = style_fit_for_defense(character)
    style_traits = tuple(style_fit.extra_traits(check_type))
    breakdown = _svc.collect_check_modifiers(
        participant.character_sheet,
        check_type,
        scene=participant.encounter.scene,
        extra_contributions=bond_contributions,
        extra_traits=style_traits,
    )

    # #2536 slice 3 Task 6: thread the defense-side situation context so
    # CHECK_BONUS/TIER_FLOOR/BOTCH_IMMUNITY situational perks can fire on the
    # PC's defensive roll — the one context where the SUBJECT is not the
    # aggressor, so `target` stays None and `attacker` carries the NPC's
    # opponent row instead (the ATTACKER_AFFINITY evaluator's data source).
    # Mirrors the offense sites' sheet + CombatRoundContext construction
    # (services.py:435-448) with `holder`/`subject` both the defender's own
    # sheet, matching `roll_social_check`'s pattern.
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.covenants.perks.context import SituationContext  # noqa: PLC0415

    defender_sheet = participant.character_sheet
    situation_ctx = SituationContext(
        holder=defender_sheet,
        subject=defender_sheet,
        target=None,
        resolution=CombatRoundContext(participant),
        attacker=opponent_action.opponent,
    )
    # #2707: the PC defends here, so it's the ATTACKING NPC's level (and its
    # aspect match on this defense check) that sets the difficulty -- the
    # inverse of the offense/penetration sites, where the difficulty is
    # sourced from the side being acted upon.
    from world.combat.stat_mapping import DEFENSE_STAT  # noqa: PLC0415

    difficulty = level_opposition(
        check_type,
        level=opponent_action.opponent.level,
        character=opponent_action.opponent.objectdb,
    )
    # The automatic dodge (#4676, #5066): a source matching a dodging application adds
    # its strength to this roll. With a technique the dodge is a cast of it (its anima,
    # its roll, which sets the strength and how far she lands); anything else costs
    # physical fatigue. Each reaction already made this round takes a step off, and each
    # anima-paid dodge after the first costs more (#5424). A place-covering attack is escaped
    # only by landing outside it.
    covered = covered_place(opponent_action, participant)
    # A defender who cannot defend herself, or a missile at her own position, is struck with no
    # roll to answer it (#5350). The blow is a critical hit only when she cannot defend herself;
    # a missile at point blank at a defender who can lands as an ordinary hit.
    undefended = undefended_level(
        opponent_action.opponent.objectdb,
        character,
        ranged=opponent_action.threat_entry.delivery == StrikeDelivery.MISSILE,
    )
    result: CheckResult | None = None
    dodge: Dodge | None = None
    dodge_modifier = 0
    moved_out = False
    if undefended is not None:
        defense_level = undefended
        grade: int | None = npc_attack_grade(defense_level)
    else:
        dodge, dodge_modifier = _prepare_defense_dodge(participant, check_type, covered)
        result = perform_check_fn(
            character,
            check_type,
            target_difficulty=difficulty,
            extra_modifiers=breakdown.extra_modifiers_total + dodge_modifier,
            situation_ctx=situation_ctx,
            stat_override=DEFENSE_STAT,
            extra_traits=style_traits,
        )
        spend_contributing_conditions(breakdown)
        award_defense_deed(participant, opponent_action.opponent, result.outcome, result.check_type)
        moved_out = dodge is not None and land_dodge(participant, dodge, result.success_level)
        defense_level = result.success_level
        grade = npc_attack_grade(defense_level)

    # A defense roll of Success or better avoids the hit (#5424). A barrier defender's roll
    # does not: it sets what leaks past her pool, and only a critical deflects the blow.
    barrier = barrier_pool_for(character)
    avoided = (covered is not None and moved_out) or (grade is None and barrier is None)
    if avoided:
        landed = no_landed_blow(opponent_action)
    else:
        landed = land_npc_blow(
            opponent_action,
            participant,
            check_type,
            defense_success_level=defense_level,
            npc_grade=grade,
            barrier=barrier,
            toughness_modifiers=toughness_modifiers_total(
                breakdown, defense_contributions, toughness_contributions
            ),
            style_traits=style_traits,
            perform_check_fn=perform_check_fn,
            is_area=(
                opponent_action.threat_entry.targeting_mode != TargetingMode.SINGLE
                or covered is not None
            ),
        )
    record_defense = None
    if interaction_factory is not None and result is not None:
        record_defense = partial(
            record_defense_roll,
            participant,
            attacker_name=opponent_action.opponent.name,
            check_type=check_type,
            breakdown=breakdown,
            style_fit=style_fit,
            row=interaction_factory,
            combat_round=opponent_action.round_number,
            check_result=result,
            dodge_modifier=dodge_modifier,
            dodge_line=dodge_label(dodge) if dodge is not None else "",
            dodge_roll=dodge.use.roll if dodge is not None and dodge.use is not None else None,
        )
    harm = landed.harm.with_recording(row=interaction_factory, record_defense=record_defense)

    return DefenseResult(
        success_level=defense_level,
        damage_multiplier=0.0 if avoided or landed.deflected else 1.0,
        final_damage=landed.final_damage,
        damage_result=deal_harm(participant.character_sheet, harm),
    )
