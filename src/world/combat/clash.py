"""Clash service layer — clash-commit, per-round resolution, and related logic.

This module is the single entry point for all Clash mechanic operations.  It is
intentionally kept free of Django model writes and HTTP/Evennia I/O so that
each function is unit-testable in isolation.  Higher-level orchestration
(views, commands, flow steps) calls into this module rather than implementing
Clash logic themselves.

Current scope (Tasks 2.1–5.1):
  - ``outcome_to_delta``: maps a ``CheckOutcome`` tier and power value to a per-round
    progress delta, driven by ``ClashConfig.power_scale``, per-tier quality multipliers,
    and ``ClashConfig.botch_backfire_fraction``.
  - ``commit_to_clash``: routes a PC's per-round clash contribution through
    the ``use_technique`` magic pipeline and returns a ``ClashContributionResult``.
  - ``clash_difficulty``: the NPC's side of a clash, the difficulty a PC's roll is made
    against (#5424). Nothing pushes the meter for the NPC.
  - ``aggregate_clash_round``: aggregates PC contributions into
    a ``ClashRound`` row, writes per-PC ``ClashContribution`` audit rows, and
    updates ``clash.progress`` per the flavor's sign convention.
  - ``fire_clash_per_round``: fires the per-round consequence pool, keyed on the
    current meter band. No-op when ``clash.per_round_consequence_pool`` is null.
  - ``resolve_clash``: marks a clash as RESOLVED, fires the resolution-pool
    consequence keyed on the resolution tier, returns a ``ClashResolutionResult``.
  - ``detect_clash_opportunities``: inspects the round's declared PC + NPC actions
    and the opponents' state, and creates ``Clash`` rows for each opportunity that
    emerges (CLASH, LOCK, WARD, BREAK flavors). Task 5.1.
  - ``run_clash_round``: drives one full round of a clash — per-PC commit (with
    commit) → aggregate → per-round pool → threshold check → resolve if
    crossed. Task 5.2.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL, ModifierLane, ModifierSize
from world.checks.exceptions import ModifierConfigError
from world.checks.levels import level_share, levels_to_points
from world.checks.modifier_values import load_value_table
from world.combat import clash_meters
from world.combat.constants import (
    ClashFlavor,
    ClashResolution,
    ClashStatus,
    LockPcRole,
    OpponentStatus,
    PullBurnAction,
)
from world.combat.models import ClashConfig, ClashContribution, ClashRound
from world.combat.types import (
    ClashContributionResult,
    ClashResolutionResult,
    ClashRoundResult,
    PreparedClashContribution,
)
from world.conditions.services import spend_contributing_conditions
from world.magic.constants import EffectKind, PowerStage
from world.magic.services import use_technique
from world.magic.types.power_ledger import PowerLedger, PowerLedgerBuilder
from world.traits.models import CheckOutcome

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.areas.positioning.models import Rampart
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType, Consequence
    from world.checks.types import (
        CheckResult,
        ExtraTraitTerm,
        ModifierBreakdown,
        ModifierContribution,
    )
    from world.combat.models import (
        Clash,
        CombatEncounter,
        CombatOpponent,
        CombatOpponentAction,
        CombatParticipant,
        CombatRoundAction,
    )
    from world.conditions.models import ConditionInstance, ConditionTemplate
    from world.magic.models import Restriction, Technique
    from world.magic.services.cast_observation import CastNotice
    from world.magic.types.magic_skills import CastCheck
    from world.scenes.models import Interaction


def can_clash(
    props_a: frozenset[int] | set[int],
    props_b: frozenset[int] | set[int],
) -> bool:
    """Return True iff two effect-Property sets oppose each other in a clash.

    Inputs are sets of ``mechanics.Property`` pks. Symmetric.

    Rule: any non-empty overlap counts. Empty on either side returns False —
    unauthored content cannot clash. Authoring discipline is the gate: if a
    Property is too broad to be meaningful for clash-opposition, the fix is
    to scope it more narrowly or to not put it on techniques that shouldn't
    clash on it. The opposition system does not maintain a parallel
    "clash-bearing" subset; Property is the single taxonomy.

    Phase 3 — combat-resolution-loop PR.
    """
    if not props_a or not props_b:
        return False
    return bool(props_a & props_b)


def outcome_to_delta(*, check_outcome: CheckOutcome, power: int, config: ClashConfig) -> int:
    """Map a CheckOutcome tier and power value to a clash progress delta.

    Formula:
      - botch (success_level <= -2): committed power rebounds negatively.
        delta = -round(power * config.botch_backfire_fraction * config.power_scale)
      - all other tiers: positive (or zero) delta scaled by quality and power.
        delta = round(power * config.quality_multiplier_for(level) * config.power_scale)

    Quality banding via ``config.quality_multiplier_for``:
      >= 2  → critical  (config.quality_multiplier_critical; Critical Success is level 2)
      == 1  → success   (config.quality_multiplier_success)
      == 0  → partial   (config.quality_multiplier_partial)
      <= -1 → failure   (config.quality_multiplier_failure, typically 0.0)

    ``round()`` on a Decimal product returns a plain int (Python banker's rounding).
    Pure function — no DB writes, no I/O.
    """
    level = check_outcome.success_level
    if level <= -2:  # noqa: PLR2004
        # botch — committed power rebounds as negative delta
        return -round(power * config.botch_backfire_fraction * config.power_scale)
    return round(power * config.quality_multiplier_for(level) * config.power_scale)


def _contribution_pull_bonuses(
    participant: CombatParticipant | None,
    technique: Technique,
    cast_check: CastCheck,
) -> tuple[int, list[ModifierContribution]]:
    """What this round's pulls add to one clash contribution (#5067).

    Returns the power bump and the "Combat pull" roll line (empty without a flat bonus).
    Only the effects whose threads relate to the contribution count (``round_pull_bonus``,
    the test the pull's threads passed when it was committed). Nothing without a
    participant.
    """
    if participant is None:
        return 0, []
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.types import ModifierContribution as _Line  # noqa: PLC0415
    from world.combat.pull_helpers import round_pull_bonus  # noqa: PLC0415

    def bonus(kind: str) -> int:
        return round_pull_bonus(
            participant, kind=kind, technique_id=technique.pk, cast_check=cast_check
        )

    flat = bonus(EffectKind.FLAT_BONUS)
    line = _Line(source_kind=ModifierSourceKind.PULL, source_label="Combat pull", value=flat)
    return bonus(EffectKind.INTENSITY_BUMP), [line] if flat else []


def _award_clash_contribution(  # noqa: PLR0913 - the clash, who, the roll's outcome and check
    clash: Clash,
    character_sheet: CharacterSheet,
    participant: CombatParticipant | None,
    outcome: CheckOutcome,
    technique: Technique,
    cast_check: CastCheck,
) -> None:
    """Earn what a clash contribution feeds (#5124), scaled by its roll.

    Contributing to a lock clash the NPC holds someone in is freeing them: an aid aimed at
    the held PC. Any other contribution is a technique act. ``cast_check`` is what the
    contribution rolled: its check type and the terms added to it, a Path's stats among
    them (#5394), so the bonus resonance check borrows the stat of that roll.
    """
    from world.combat.constants import ClashFlavor, LockPcRole  # noqa: PLC0415
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.constants import KindlingActKind  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        act_label,
        award_kindled_deeds,
        sheet_name,
    )
    from world.magic.types.kindling import KindlingAct  # noqa: PLC0415

    freeing = (
        clash.flavor == ClashFlavor.LOCK
        and clash.lock_pc_role == LockPcRole.ESCAPING
        and clash.initiator is not None
        and clash.initiator.pk != character_sheet.pk
    )
    award_kindled_deeds(
        character_sheet,
        act=KindlingAct(
            kind=KindlingActKind.TECHNIQUE,
            target=clash.initiator if freeing else None,
            aids=freeing,
            label=(
                act_label("Freed", sheet_name(character_sheet, clash.initiator))
                if freeing
                else act_label(technique.name)
            ),
            category=technique.action_category,
            check_type=cast_check.check_type,
            extra_traits=cast_check.extra_traits,
        ),
        outcome=outcome,
        resolution=CombatRoundContext(participant) if participant is not None else None,
    )


#: What each hold a PC keeps beyond the one she is rolling for adds to the difficulty of keeping
#: them all, as a share of the held opponent's level (a placeholder size, #5424).
EXTRA_HOLD_SIZE: int = ModifierSize.MODERATE

#: What each step of effort adds to a clash roll, as a share of the roller's level, and, as
#: the same fraction of the cast's price, to its anima cost (a placeholder size, #5424).
EFFORT_STEP_SIZE: int = ModifierSize.MODERATE

#: The most steps of effort one clash contribution can declare: the ceiling of the declaration's
#: ``effort_level`` column (a ``PositiveSmallIntegerField``), so a larger number is refused where
#: it is typed and never reaches the database. It is a storage limit, not a gameplay cap.
MAX_CLASH_EFFORT: int = 32767


def _opponent_level(opponent: CombatOpponent) -> int:
    return max(1, opponent.level)


def tier_difficulty_points(opponent: CombatOpponent) -> int:
    """The points the opponent's tier adds to a roll against it: the tier's offset levels at its
    own level's width. The offset is the one the opponent's toughness reads, so a boss is as
    hard to hold, break or out-push as it is to hurt (#5424). 0 where the lane has no width."""
    from world.combat.services.damage_level import tier_toughness_levels  # noqa: PLC0415

    levels = tier_toughness_levels(opponent.tier)
    try:
        return levels_to_points(levels, holder_level=_opponent_level(opponent))
    except ModifierConfigError:
        return 0


def _extra_hold_difficulty_points(
    clash: Clash, opponent: CombatOpponent, holder: CharacterSheet
) -> int:
    """What the holds ``holder`` keeps on ``opponent`` besides this one add to the difficulty of
    keeping this one: ``EXTRA_HOLD_SIZE`` of the opponent's level for each. Only a hold the PC
    keeps (a LOCK clash she sustains) is rolled this way."""
    if clash.flavor != ClashFlavor.LOCK or clash.lock_pc_role != LockPcRole.SUSTAINING:
        return 0
    from world.covenants.perks.evaluators import holds_on_opponent  # noqa: PLC0415

    others = holds_on_opponent(clash.encounter, opponent, except_clash=clash)[holder.pk]
    if not others:
        return 0
    level = _opponent_level(opponent)
    try:
        share = level_share(EXTRA_HOLD_SIZE, modifier_level=level, holder_level=level)
        return levels_to_points(share * others, holder_level=level)
    except ModifierConfigError:
        return 0


def clash_difficulty(clash: Clash, *, check_type: CheckType, holder: CharacterSheet) -> int:
    """The difficulty a PC's roll in ``clash`` is made against, in points (#5424).

    The NPC's side of every kind of clash: its level's strength (``level_opposition``, which
    also reads the check's match to the NPC's nature and its conditions, a morale or low-health
    condition among them), plus its tier's offset, plus the holds ``holder`` keeps besides this
    one. Nothing is added to the meter for the NPC; a roll that fails against this difficulty is
    how the NPC wins ground. 0 with no opponent.
    """
    from world.checks.services import level_opposition  # noqa: PLC0415

    opponent = clash.npc_opponent
    if opponent is None:
        return 0
    return (
        level_opposition(check_type, level=opponent.level, character=opponent.objectdb)
        + tier_difficulty_points(opponent)
        + _extra_hold_difficulty_points(clash, opponent, holder)
    )


def _effort_share(effort_level: int) -> Decimal:
    """The levels ``effort_level`` steps of effort are worth: ``EFFORT_STEP_SIZE`` of a level
    each. 0 where the check lane has no size row."""
    if effort_level <= 0:
        return Decimal(0)
    fraction = load_value_table(ModifierLane.CHECK).fractions.get(EFFORT_STEP_SIZE)
    return Decimal(0) if fraction is None else fraction * effort_level


def effort_roll_points(sheet: CharacterSheet, effort_level: int) -> int:
    """The points ``effort_level`` steps of effort add to a clash roll, at the roller's level."""
    from world.mechanics.level_terms import holder_level_of  # noqa: PLC0415

    share = _effort_share(effort_level)
    if not share:
        return 0
    try:
        return levels_to_points(share, holder_level=holder_level_of(sheet))
    except ModifierConfigError:
        return 0


def effort_cost_multiplier(effort_level: int) -> Decimal:
    """What a clash cast's anima cost is multiplied by for ``effort_level`` steps of effort:
    one, plus the same share of a level the steps add to the roll."""
    return Decimal(1) + _effort_share(effort_level)


def _style_roll_traits(
    sheet: CharacterSheet, check_type: CheckType, counted: tuple[ExtraTraitTerm, ...]
) -> tuple[ExtraTraitTerm, ...]:
    """The skill terms of a clash roll: the cast's own, plus the combat style's skill while it
    counts (#5424: the style skill adds to every combat check made in the style)."""
    from world.combat.services.equipment.equipped_weapon import (  # noqa: PLC0415
        _equipped_weapon_archetype,
    )
    from world.covenants.style_fit import style_fit_for_attack  # noqa: PLC0415

    character = sheet.character
    fit = style_fit_for_attack(character, _equipped_weapon_archetype(character))
    return (*counted, *fit.extra_traits(check_type, counted=counted))


@dataclass
class _ClashRollCapture:
    breakdown: ModifierBreakdown | None = None


def _record_clash_contribution(  # noqa: PLR0913
    participant: CombatParticipant | None,
    clash: Clash,
    technique: Technique,
    price_paid: Restriction | None,
    check_type: CheckType,
    check_result: CheckResult,
    check_outcome: CheckOutcome,
    breakdown: ModifierBreakdown | None,
    notice: CastNotice,
) -> Interaction | None:
    """Record and push the contribution when the caster has a combat participant.

    A hidden technique's row goes only to those who noticed the caster (#5659).
    """
    if participant is None:
        return None

    from world.checks.services import record_consequence_outcome  # noqa: PLC0415
    from world.combat.interaction_services import (  # noqa: PLC0415
        create_action_interaction,
    )
    from world.magic.narration import signature_clause  # noqa: PLC0415
    from world.magic.services.cast_observation import conceal_action_interaction  # noqa: PLC0415
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        paid_price_snippet,
        technique_display_name,
    )
    from world.scenes.interaction_services import push_interaction  # noqa: PLC0415

    display_name = technique_display_name(participant.character_sheet.character, technique)
    price_clause_text = signature_clause(paid_price_snippet(price_paid))
    summary_label = f"{display_name} → clash contribution"
    if price_clause_text:
        summary_label = f"{summary_label} {price_clause_text}"
    interaction = create_action_interaction(
        participant=participant, round_number=clash.started_round, summary_label=summary_label
    )
    if interaction is None:
        return None
    if breakdown is not None:
        # A contribution rolls against the contest. The stored outcome has no rank gap.
        record_consequence_outcome(
            participant.character_sheet,
            check_type,
            None,
            None,
            breakdown,
            combat_interaction=interaction,
            summary=str(check_outcome.name)[:255],
            check_result=replace(check_result, chart=None),
        )
    if notice.audience.concealed:
        conceal_action_interaction(interaction, notice.audience)
    push_interaction(interaction)
    return interaction


def commit_to_clash(  # noqa: PLR0913, PLR0915
    *,
    character_sheet: CharacterSheet,
    technique: Technique,
    clash: Clash,
    action_slot: str,
    config_clash: ClashConfig,
    targets: list | None = None,
    effort_level: int = 0,
) -> ClashContributionResult:
    """Run a PC's per-round clash contribution through the cast pipeline.

    Resolves the technique through ``use_technique``, captures the ``CheckResult``, converts the
    outcome tier to a progress delta via ``outcome_to_delta``, and returns a
    frozen ``ClashContributionResult``.  No damage or conditions are applied —
    the resolve closure performs only the check roll.

    Args:
        character_sheet: The PC performing the contribution (CharacterSheet).
            The underlying ObjectDB is resolved internally via
            ``character_sheet.character`` for the magic pipeline calls.
        clash: The active Clash instance this contribution belongs to. Its
            ``encounter`` supplies the lethal flag threaded into ``use_technique``
            so the non-lethal cap holds on the clash path (#1182).
        action_slot: ``ClashActionSlot`` value (``"FOCUSED"`` or ``"PASSIVE"``);
            echoed into the returned ``ClashContributionResult`` for audit use by
            the round aggregator.
        config_clash: Clash tuning knobs for ``outcome_to_delta``.
        targets: Optional explicit targets forwarded to the magic pipeline.
        effort_level: Steps of effort the PC puts in (#5424). Each adds ``EFFORT_STEP_SIZE`` of
            a level to the roll and the same share to the cast's anima cost.

    Returns:
        A frozen ``ClashContributionResult`` with the check outcome, progress
        delta, and all magic-pipeline side-effect metadata.

    Raises:
        ValueError: If ``technique.action_template`` is ``None`` (technique has
            not been configured for combat use) or if ``use_technique`` returns
            an unconfirmed result when ``confirm_soulfray_risk=True`` (should
            not happen in v1; indicates a pipeline inconsistency).
    """
    from world.checks.services import collect_check_modifiers, perform_check  # noqa: PLC0415

    # 0. Resolve the ObjectDB from the CharacterSheet for the magic pipeline.
    #    CharacterSheet.character is a OneToOneField to ObjectDB (primary_key=True).
    #    A CharacterSheet without an ObjectDB is a data integrity violation, not a
    #    normal operational case — raise loudly rather than silently proceeding.
    objectdb: ObjectDB = character_sheet.character
    if objectdb is None:
        msg = (
            f"CharacterSheet pk={character_sheet.pk!r} has no associated ObjectDB. "
            "This is a data integrity violation — CharacterSheet.character is a "
            "non-nullable OneToOneField and should never be None."
        )
        raise ValueError(msg)

    # 0b. Resolve the CombatParticipant so the round context (#2536 Task 4 review
    #     fix) can be threaded into use_technique below, same participant lookup
    #     the step-9 Interaction-recording block already performs later — moved
    #     up here so both consumers share it. None-guarded: legacy fixtures /
    #     isolated unit tests that do not wire a CombatParticipant degrade
    #     gracefully (situation_ctx=None, exactly as a non-combat cast).
    from world.combat.models import CombatParticipant  # noqa: PLC0415

    participant = CombatParticipant.objects.filter(
        encounter_id=clash.encounter_id,
        character_sheet=character_sheet,
    ).first()

    # 1. Resolve the check via the shared magic check rule (#5394): the shared
    #    "Magic Check" type for a caster with a Path, else the template's.
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    # A template-less technique is refused even for a caster with a Path: it has
    # not been configured for combat use.
    cast_check = (
        resolve_cast_check(objectdb, technique) if technique.action_template is not None else None
    )
    if cast_check is None:
        msg = (
            f"Technique {technique.pk!r} ({technique.name!r}) has no action_template "
            "and cannot be used in a Clash contribution. Configure the technique for "
            "combat use by assigning an ActionTemplate with a check_type."
        )
        raise ValueError(msg)
    check_type = cast_check.check_type

    # 2b. Route the extra contributions through the shared collect_check_modifiers seam so
    #     the clash check honors condition + rollmod sources (the #851 individualization
    #     lever).
    #     The summed .extra_modifiers_total reaches perform_check as extra_modifiers.
    #     Gathered inside resolve_fn, after use_technique's focus check against carried
    #     drift (#4732), so a conflict that check applies reaches this same roll.
    #     The roll's skills are the cast's plus the combat style's, while it counts, and the
    #     roll is made against the NPC's side of the clash (``clash_difficulty``, #5424).
    roll_traits = _style_roll_traits(character_sheet, check_type, cast_check.extra_traits)
    difficulty = clash_difficulty(clash, check_type=check_type, holder=character_sheet)
    effort_points = effort_roll_points(character_sheet, effort_level)
    extra_contributions: list[ModifierContribution] = []

    # Bond combat bonus (#2021): relationship co-combatant passive.
    from world.relationships.services import bond_combat_bonus  # noqa: PLC0415

    extra_contributions.extend(bond_combat_bonus(character_sheet, clash.encounter))

    # 3. Build a resolve closure that performs only the check — no damage, no
    #    conditions.  use_technique calls resolve_fn() and stores its return
    #    value as resolution_result; we return a CheckResult directly.
    #    The power and ledger from the magic pipeline are captured via typed
    #    nonlocal locals so the caller can persist them on the result for
    #    ledger-display and power-driven formula work.
    captured_power: int = 0
    captured_ledger: PowerLedger | None = None
    roll_capture = _ClashRollCapture()

    # #2536 Task 5: build the check-side situational context once, shared by
    # resolve_fn's perform_check below and the use_technique threading further
    # down — mirrors the POWER_BONUS situation_ctx already threaded there
    # (Task 4 review fix). None-guarded: a clash contribution with no resolved
    # CombatParticipant (legacy fixtures / isolated unit tests) degrades to
    # situation_ctx=None, exactly like a non-combat check.
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.covenants.perks.context import SituationContext  # noqa: PLC0415

    round_ctx = CombatRoundContext(participant) if participant is not None else None
    check_situation_ctx = (
        SituationContext(
            holder=character_sheet, subject=character_sheet, target=None, resolution=round_ctx
        )
        if round_ctx is not None
        else None
    )

    def resolve_fn(*, power: int, ledger: PowerLedger, extra_modifiers: int = 0) -> object:
        nonlocal captured_power, captured_ledger
        # This round's committed pulls reach the contribution through the threads that
        # relate to it (#5067): their power bump on its power and ledger, their flat
        # bonus as a "Combat pull" line on its roll. extra_modifiers carries a
        # non-combat cast pull's flat bonus from use_technique; cast_pull is never set
        # in a clash, so it is 0 here.
        pull_bump, pull_lines = _contribution_pull_bonuses(participant, technique, cast_check)
        captured_ledger = (
            PowerLedgerBuilder.from_ledger(ledger)
            .add(PowerStage.COMBAT_PULL, "combat pulls", pull_bump)
            .build()
        )
        captured_power = power + pull_bump
        contributions = [*extra_contributions, *pull_lines]
        breakdown = collect_check_modifiers(
            character_sheet,
            check_type,
            scene=clash.encounter.scene,
            extra_contributions=contributions,
            extra_traits=roll_traits,
        )
        result = perform_check(
            objectdb,
            check_type,
            target_difficulty=difficulty,
            extra_modifiers=breakdown.extra_modifiers_total + extra_modifiers + effort_points,
            situation_ctx=check_situation_ctx,
            extra_traits=roll_traits,
        )
        # Spent here: use_technique may stop before calling this closure.
        spend_contributing_conditions(breakdown)
        roll_capture.breakdown = breakdown
        return result

    # 4. Route through the full magic pipeline (anima cost, Soulfray, mishap,
    #    reactive events, corruption, resonance environment).
    #    ``lethal`` is threaded from the encounter's risk level (consistent with
    #    ``resolve_combat_technique``) so a non-lethal encounter caps soulfray the
    #    same way through the clash path as through the standard technique path (#1182).
    from world.magic.services.cast_observation import CastNotice, noticing_cast  # noqa: PLC0415

    notice = CastNotice(objectdb, technique)
    with noticing_cast(notice):
        technique_use_result = use_technique(
            character=objectdb,
            technique=technique,
            resolve_fn=resolve_fn,
            targets=targets,
            confirm_soulfray_risk=True,
            # Each step of effort adds the same share of a level to the price as to the roll.
            cost_multiplier=effort_cost_multiplier(effort_level),
            lethal=clash.encounter.is_lethal,
            # #5347: the Abyss burned past the safe amount costs only resonance in a fight
            # nobody can die in.
            surplus_waived=not clash.encounter.is_lethal,
            cast_check=cast_check,
            # #4736: a burn declared with this clash contribution's pull strains it, once.
            combat_burn_for=PullBurnAction.CLASH,
            # #2536 Task 4 review fix: thread the live round context (when a
            # CombatParticipant resolves — see step 0b above) so situational-perk
            # POWER_BONUS providers can read combat-positioning situations
            # (AT_RANGE/IN_MELEE/SURROUNDED/...) for clash contributions too, not
            # only the direct-attack round path. No explicit target concept exists
            # for a clash contribution in production (see
            # ``vow_situational_power_term``'s docstring) — target_sheet is not
            # threaded here. Reuses ``round_ctx`` (built above for the check-side
            # CHECK_BONUS threading, #2536 Task 5) rather than re-resolving it.
            situation_ctx=round_ctx,
        )

    # 5. Guard against unconfirmed result (confirm_soulfray_risk=True should
    #    prevent this; guard exists for defensive correctness).
    if not technique_use_result.confirmed:
        msg = (
            "commit_to_clash received an unconfirmed TechniqueUseResult even though "
            "confirm_soulfray_risk=True was passed. This indicates a pipeline "
            "inconsistency and should not happen in v1."
        )
        raise ValueError(msg)

    # 5b. Read the power and ledger captured by the closure.  ``captured_power``
    #     and ``captured_ledger`` are populated synchronously during
    #     use_technique → resolve_fn; they are guaranteed to hold the cast
    #     values at this point.
    clash_power = captured_power
    clash_ledger = captured_ledger

    # 6. Extract the CheckResult from the resolution_result (the closure returns
    #    a CheckResult directly, so resolution_result IS the CheckResult).
    check_result: CheckResult = technique_use_result.resolution_result  # type: ignore[assignment]
    if check_result.outcome is None:
        msg = "commit_to_clash: CheckResult has no outcome — check pipeline returned empty result."
        raise ValueError(msg)
    check_outcome: CheckOutcome = check_result.outcome
    _award_clash_contribution(
        clash, character_sheet, participant, check_outcome, technique, cast_check
    )

    # 7. Convert outcome to progress delta (power-scaled formula).
    progress_delta = outcome_to_delta(
        check_outcome=check_outcome,
        power=clash_power,
        config=config_clash,
    )

    # 8. Derive soulfray severity accrued this cast.
    soulfray_severity_accrued = (
        technique_use_result.soulfray_result.severity_added
        if technique_use_result.soulfray_result is not None
        else 0
    )

    recorded_interaction = _record_clash_contribution(
        participant,
        clash,
        technique,
        technique_use_result.price_paid,
        check_type,
        check_result,
        check_outcome,
        roll_capture.breakdown,
        notice,
    )

    return ClashContributionResult(
        character=character_sheet,
        action_slot=action_slot,
        technique=technique,
        check_outcome=check_outcome,
        progress_delta=progress_delta,
        anima_committed=technique_use_result.anima_cost.effective_cost,
        was_overburn=technique_use_result.was_deficit,
        was_audere=technique_use_result.was_audere,
        soulfray_severity_accrued=soulfray_severity_accrued,
        technique_use_result=technique_use_result,
        power=clash_power,
        power_ledger=clash_ledger,
        clash_interaction=recorded_interaction,
    )


def _technique_effect_property_ids(technique: Technique) -> frozenset[int]:
    """The effect Property pks a Technique carries: its ticked marks and its gift's substance.

    A clash opposes substance against substance, so it reads what each technique is
    (``Technique.properties`` plus the property of its gift's substance, #5125), never its
    gift's resonances. Used by ``_detect_clash_flavor`` for the opposition surface; the
    per-character ``CharacterTechniqueHandler`` is the cached path for inventory walks.
    """
    from world.magic.services.technique_marks import (  # noqa: PLC0415
        effect_property_ids_by_technique,
    )

    return effect_property_ids_by_technique([technique.pk])[technique.pk]


@transaction.atomic
def aggregate_clash_round(
    *,
    clash: Clash,
    round_number: int,
    pc_contributions: list[ClashContributionResult],
    config: ClashConfig | None = None,
) -> ClashRoundResult:
    """Aggregate per-round PC contributions into a ClashRound.

    Writes one ``ClashRound`` row and one ``ClashContribution`` row per PC
    contribution. Moves the native owner by the summed contributions. The whole
    operation is atomic: if any DB write fails, none persist.

    The NPC pushes nothing (#5424): its side of a clash is the difficulty each PC's roll is made
    against (``clash_difficulty``), so the meter moves only by what the rolls came to, up on a
    success and, where ``ClashConfig`` sets a negative multiplier for a failure or a botch, down.
    History records the resulting native value, including stage changes and clipping.

    Args:
        clash: The active ``Clash`` instance whose progress meter to update.
        round_number: The round of the Clash being aggregated (1-indexed).
        pc_contributions: List of ``ClashContributionResult`` objects, one per
            PC that contributed this round.  May be empty.

    Returns:
        A frozen ``ClashRoundResult`` with the persisted rows and updated meter value.
    """
    # 1. Sum all PC contribution deltas.
    pc_delta_sum = sum(c.progress_delta for c in pc_contributions)

    # 2. The meter moves by what the PCs' rolls came to.
    from world.combat.services.encounter.config import get_clash_config  # noqa: PLC0415

    clash_meters.lock_round(clash, round_number)
    progress_after, tier = clash_meters.contribute(
        clash, pc_delta_sum, round_number, config or get_clash_config()
    )

    # 3. Write the ClashRound row.
    clash_round = ClashRound.objects.create(
        clash=clash,
        round_number=round_number,
        pc_progress_delta=pc_delta_sum,
        progress_after=progress_after,
    )

    # 4. Bulk-create one ClashContribution row per PC contribution.
    contribution_rows = ClashContribution.objects.bulk_create(
        [
            ClashContribution(
                clash_round=clash_round,
                character=c.character,
                action_slot=c.action_slot,
                anima_committed=c.anima_committed,
                technique=c.technique,
                check_outcome=c.check_outcome,
                progress_delta=c.progress_delta,
                was_overburn=c.was_overburn,
                was_audere=c.was_audere,
                soulfray_severity_accrued=c.soulfray_severity_accrued,
                # None for an ephemeral scene's row, which is never stored.
                interaction=(
                    c.clash_interaction.stored if c.clash_interaction is not None else None
                ),
                interaction_timestamp=(
                    c.clash_interaction.timestamp if c.clash_interaction is not None else None
                ),
            )
            for c in pc_contributions
        ]
    )

    # 4b. Persist each contribution's power ledger anchored to its interaction.
    #     Must be called inside the existing @transaction.atomic — no nested transaction.
    from world.scenes.power_ledger_services import persist_cast_power  # noqa: PLC0415

    for c in pc_contributions:
        if c.clash_interaction is not None:
            persist_cast_power(
                interaction=c.clash_interaction,
                ledger=c.power_ledger,
                parts=c.technique_use_result.power_parts,
            )

    # 6. Return the aggregated result.
    return ClashRoundResult(
        clash_round=clash_round,
        contributions=contribution_rows,
        meter_tier=tier,
        pc_delta_sum=pc_delta_sum,
        progress_after=progress_after,
    )


def check_clash_threshold(
    *, clash: Clash, round_number: int, config: ClashConfig
) -> ClashResolution | None:
    """Inspect a clash's current state and return a ``ClashResolution`` if a
    threshold or window has been crossed; else ``None`` (the clash is ongoing).

    Pure read — no DB writes; no mutation of inputs.

    Per-flavor logic:

    **CLASH** (0-centered meter, ``pc_win_threshold`` and ``npc_win_threshold``
    both populated, both positive):
    - ``progress >= pc_win_threshold`` → PC win. Overshoot =
      ``progress - pc_win_threshold``. ``PC_DECISIVE`` if
      ``overshoot >= config.decisive_overshoot``, else ``PC_MARGINAL``.
    - ``progress <= -npc_win_threshold`` → NPC win. Overshoot =
      ``-npc_win_threshold - progress``. ``NPC_DECISIVE`` if
      ``overshoot >= config.decisive_overshoot``, else ``NPC_MARGINAL``.
    - ``round_number > config.max_round_cap`` → ``MUTUAL``.
    - Otherwise → ``None`` (ongoing).

    **LOCK** (meter 0 to ``pc_win_threshold``; the same meter whether the PC holds the NPC
    or works free of it, #5424):
    - ``progress >= pc_win_threshold`` → PC wins (the hold is kept, or the PC is free);
      ``progress <= 0`` → NPC wins (the hold is lost, or the PC stays held). Overshoot from
      the crossed boundary decides decisive/marginal.
    - Otherwise → ``None`` (ongoing).

    **WARD** (meter is ward integrity; PCs strengthen, NPC drains):
    - ``progress <= 0`` → ward collapsed early → ``NPC_DECISIVE``.
    - ``round_number > clash.ward_ends_on_round`` → barrage expired; band by
      final ``progress`` value relative to ``pc_win_threshold``:
        - ``progress >= pc_win_threshold`` → ``PC_DECISIVE`` (endured cleanly).
        - ``progress >= pc_win_threshold // 2`` → ``PC_MARGINAL``
          (barely held; closer to intact than collapsed).
        - Otherwise → ``NPC_MARGINAL`` (partial collapse; closer to 0 than intact).
      Half-threshold uses integer division (``pc_win_threshold // 2``);
      when ``pc_win_threshold`` is odd, the midpoint rounds down, meaning
      exactly half goes to ``NPC_MARGINAL``.
    - Otherwise → ``None`` (still enduring).

    **BREAK** (one-way PC accumulation toward ``pc_win_threshold``; NPC never
    wins via meter — ``ABANDONED`` is detected by the Phase 5 idle-rounds
    rule, not here):
    - ``progress >= pc_win_threshold`` → PC win. Overshoot =
      ``progress - pc_win_threshold``. ``PC_DECISIVE`` if
      ``overshoot >= config.decisive_overshoot``, else ``PC_MARGINAL``.
    - Otherwise → ``None`` (ongoing).
    """
    if clash.flavor == ClashFlavor.CLASH:
        return _check_clash_flavor(clash=clash, round_number=round_number, config=config)
    if clash.flavor == ClashFlavor.LOCK:
        return _check_lock_flavor(clash=clash, config=config)
    if clash.flavor == ClashFlavor.WARD:
        return _check_ward_flavor(clash=clash, round_number=round_number)
    # BREAK
    return _check_break_flavor(clash=clash, config=config)


def _tier_from_overshoot(
    overshoot: int,
    decisive_tier: ClashResolution,
    marginal_tier: ClashResolution,
    config: ClashConfig,
) -> ClashResolution:
    """Return decisive_tier if overshoot meets the config threshold, else marginal_tier."""
    if overshoot >= config.decisive_overshoot:
        return decisive_tier
    return marginal_tier


def _check_clash_flavor(
    *, clash: Clash, round_number: int, config: ClashConfig
) -> ClashResolution | None:
    """Threshold detection for CLASH-flavor clashes.

    npc_win_threshold is non-null for CLASH flavor — enforced by Clash.clean()
    and the DB CheckConstraint. The explicit guard converts it to a plain int
    for arithmetic without triggering S101 (assert).
    """
    npc_threshold = clash.npc_win_threshold
    if npc_threshold is None:
        # Defensive guard: should never happen for a CLASH-flavor row.
        return None  # pragma: no cover
    if clash.progress >= clash.pc_win_threshold:
        overshoot = clash.progress - clash.pc_win_threshold
        return _tier_from_overshoot(
            overshoot, ClashResolution.PC_DECISIVE, ClashResolution.PC_MARGINAL, config
        )
    if clash.progress <= -npc_threshold:
        overshoot = -npc_threshold - clash.progress
        return _tier_from_overshoot(
            overshoot, ClashResolution.NPC_DECISIVE, ClashResolution.NPC_MARGINAL, config
        )
    if round_number > config.max_round_cap:
        return ClashResolution.MUTUAL
    return None


def _check_lock_flavor(*, clash: Clash, config: ClashConfig) -> ClashResolution | None:
    """Threshold detection for LOCK-flavor clashes, for either role of the PC.

    PC wins when progress reaches or exceeds ``pc_win_threshold``. The NPC wins when progress
    drops to 0 or below. Overshoot from the crossed boundary decides decisive vs marginal.
    """
    if clash.progress >= clash.pc_win_threshold:
        overshoot = clash.progress - clash.pc_win_threshold
        return _tier_from_overshoot(
            overshoot, ClashResolution.PC_DECISIVE, ClashResolution.PC_MARGINAL, config
        )
    if clash.progress <= 0:
        overshoot = -clash.progress  # how far past 0
        return _tier_from_overshoot(
            overshoot, ClashResolution.NPC_DECISIVE, ClashResolution.NPC_MARGINAL, config
        )
    return None


def _check_ward_flavor(*, clash: Clash, round_number: int) -> ClashResolution | None:
    """Threshold detection for WARD-flavor clashes.

    ward_ends_on_round is non-null for WARD flavor — enforced by Clash.clean()
    and the DB CheckConstraint. The explicit guard converts it to a plain int.
    """
    ward_ends_on_round = clash.ward_ends_on_round
    if ward_ends_on_round is None:
        return None  # pragma: no cover
    if clash.progress <= 0:
        # Ward collapsed early — barrage poured through.
        return ClashResolution.NPC_DECISIVE
    if round_number > ward_ends_on_round:
        # Attack's duration expired — band by final progress relative to pc_win_threshold.
        half_threshold = clash.pc_win_threshold // 2
        if clash.progress >= clash.pc_win_threshold:
            return ClashResolution.PC_DECISIVE
        if clash.progress >= half_threshold:
            return ClashResolution.PC_MARGINAL
        return ClashResolution.NPC_MARGINAL
    return None


def _check_break_flavor(*, clash: Clash, config: ClashConfig) -> ClashResolution | None:
    """Threshold detection for BREAK-flavor clashes."""
    if clash.progress >= clash.pc_win_threshold:
        overshoot = clash.progress - clash.pc_win_threshold
        return _tier_from_overshoot(
            overshoot, ClashResolution.PC_DECISIVE, ClashResolution.PC_MARGINAL, config
        )
    return None


# ---------------------------------------------------------------------------
# Task 4.1 — per-round consequence pool firing
# ---------------------------------------------------------------------------


def _find_check_outcome_at_or_below(target_level: int) -> CheckOutcome:
    """Return the closest available ``CheckOutcome`` with ``success_level <= target_level``.

    Both ``_meter_band_to_check_outcome`` and ``_resolution_to_check_outcome``
    use the same fallback strategy: find the authored row at or below the
    desired level, so that a sparse configuration degrades gracefully without
    leaving gaps that would raise hard errors at runtime.

    Raises:
        CheckOutcome.DoesNotExist: If no row exists at or below ``target_level``.
            This always indicates incomplete configuration — every deployment
            should have at least the baseline success tiers seeded.

    Private helper — call only from within this module.
    """
    outcome = (
        CheckOutcome.objects.filter(success_level__lte=target_level)
        .order_by("-success_level", "pk")
        .first()
    )
    if outcome is None:
        msg = (
            f"No CheckOutcome row exists at or below success_level={target_level}. "
            "Configuration is incomplete — seed the CheckOutcome tier rows."
        )
        raise CheckOutcome.DoesNotExist(msg)
    return outcome


def _meter_band_to_check_outcome(*, clash: Clash) -> CheckOutcome:
    """Map the clash's current progress to a CheckOutcome by meter band.

    Band mapping (ratio = progress / pc_win_threshold):
      ratio >= 1.0   → success_level  2  (critical success — at/past target)
      ratio >= 0.0   → success_level  1  (success — ahead)
      ratio >= -0.25 → success_level  0  (partial — basically even)
      ratio >= -0.5  → success_level -1  (failure — behind)
      else           → success_level -2  (botch — far behind)

    ``pc_win_threshold`` is always populated and positive for all clash flavors
    that carry a per-round pool. The ratio is a signed float so it works for
    both CLASH's signed meter (progress can be negative) and 0-to-N meters
    (WARD, LOCK, BREAK).

    Fallback: delegates to ``_find_check_outcome_at_or_below`` — returns the
    closest available ``CheckOutcome`` at or below the computed target level.

    Raises:
        ValueError: If ``clash.pc_win_threshold`` is 0 (division by zero guard).
        CheckOutcome.DoesNotExist: If no ``CheckOutcome`` row exists at or
            below the computed ``target_level``.

    Pure read — no DB writes, no mutation of inputs.

    Private helper — call only from ``fire_clash_per_round``.
    """
    if clash.pc_win_threshold == 0:
        msg = f"clash {clash.pk} has pc_win_threshold=0; cannot compute meter band."
        raise ValueError(msg)

    value = clash.progress
    if clash.grip_id:
        value = clash.grip.severity
        if clash.lock_pc_role == LockPcRole.ESCAPING:
            value = clash.pc_win_threshold - value
    elif clash.rampart_id:
        value = clash.rampart.integrity
    ratio: float = value / clash.pc_win_threshold

    if ratio >= 1.0:
        target_level = CRITICAL_SUCCESS_TIER_MIN_LEVEL
    elif ratio >= 0.0:
        target_level = 1
    elif ratio >= -0.25:  # noqa: PLR2004
        target_level = 0
    elif ratio >= -0.5:  # noqa: PLR2004
        target_level = -1
    else:
        target_level = -2

    return _find_check_outcome_at_or_below(target_level)


def _resolution_to_check_outcome(resolution: ClashResolution) -> CheckOutcome:
    """Map a ``ClashResolution`` tier to a ``CheckOutcome`` for pool filtering.

    Tier -> success_level mapping:
      PC_DECISIVE  -> 2  (critical success -- decisive PC win)
      PC_MARGINAL  -> 1  (success -- marginal PC win)
      MUTUAL       -> 0  (partial -- stalemate)
      NPC_MARGINAL -> -1 (failure -- marginal NPC win)
      NPC_DECISIVE -> -2 (botch -- decisive NPC win)
      ABANDONED    -> -1 (failure -- equivalent to a marginal NPC win)

    Delegates to ``_find_check_outcome_at_or_below`` for the same
    closest-tier-<=target fallback used by ``_meter_band_to_check_outcome``.

    Raises:
        CheckOutcome.DoesNotExist: If no ``CheckOutcome`` row exists at or
            below the mapped ``success_level``. This always indicates
            incomplete configuration.

    Private helper -- call only from ``resolve_clash``.
    """
    _RESOLUTION_LEVEL: dict[str, int] = {
        ClashResolution.PC_DECISIVE: CRITICAL_SUCCESS_TIER_MIN_LEVEL,
        ClashResolution.PC_MARGINAL: 1,
        ClashResolution.MUTUAL: 0,
        ClashResolution.NPC_MARGINAL: -1,
        ClashResolution.NPC_DECISIVE: -2,
        ClashResolution.ABANDONED: -1,
    }
    target_level = _RESOLUTION_LEVEL[resolution]
    return _find_check_outcome_at_or_below(target_level)


def _initiator_character(clash: Clash) -> ObjectDB | None:
    """Who started ``clash``, named as the cause of what its pools do (#5664).

    A duel mirror's body is the other player's character, so its harm must name a cause.
    None for a clash nobody started (ADR-0023).
    """
    return None if clash.initiator is None else clash.initiator.character


def fire_clash_per_round(
    *,
    clash: Clash,
    clash_round: ClashRound,  # noqa: ARG001
) -> Consequence | None:
    """Fire the per-round consequence pool, keyed on the current meter band.

    No-op (returns None) when ``clash.per_round_consequence_pool`` is null.
    Otherwise: maps the clash's ``progress`` to a ``CheckOutcome`` band, picks a
    matching consequence from the pool (weighted), applies its effects, and
    returns the chosen Consequence.

    Effect context targets the NPC opponent's ObjectDB as both ``character`` and
    ``target`` — per-round pool effects are NPC-side (damage absorption for WARD,
    narrative stress for CLASH). If ``npc_opponent.objectdb`` is None (opponent
    has no attached world object — common for non-ephemeral persona-bearing
    opponents in some setups), effect application is **skipped entirely**. The
    selected ``Consequence`` is still returned so the caller can see which one
    was drawn, but no ``apply_all_effects`` call is made. Callers that need to
    distinguish "consequence drawn and applied" from "consequence drawn but
    skipped" must check ``clash.npc_opponent.objectdb`` themselves before
    calling this function.

    The only side effects are those produced by ``apply_all_effects`` — this
    function itself writes nothing to the database.

    Args:
        clash: The active Clash instance whose per-round pool to fire.
        clash_round: The ClashRound that was just written (carried for future
            audit/logging hooks; not read by v1 implementation).

    Returns:
        The selected Consequence, or None when there is no pool or no matching
        tier entry.
    """
    from world.checks.outcome_utils import (  # noqa: PLC0415
        select_weighted,
    )
    from world.checks.types import (  # noqa: PLC0415
        ResolutionContext,
    )
    from world.mechanics.effect_handlers import (  # noqa: PLC0415
        apply_all_effects,
    )

    pool = clash.per_round_consequence_pool
    if pool is None:
        return None

    # 1. Map the meter to a CheckOutcome band.
    outcome = _meter_band_to_check_outcome(clash=clash)

    # 2. Filter the pool's consequences to those matching the outcome tier.
    #    cached_consequences is a @cached_property returning list[WeightedConsequence].
    all_consequences = pool.cached_consequences
    tier_entries = [wc for wc in all_consequences if wc.outcome_tier == outcome]

    if not tier_entries:
        return None

    # 3. Weighted selection — select_weighted works on any object with a .weight attr.
    selected_wc = select_weighted(tier_entries)

    # WeightedConsequence wraps the real Consequence model instance.
    selected = selected_wc.consequence

    # 4. Build a minimal ResolutionContext using the NPC as actor/target.
    #    npc_opponent.objectdb may be None for opponents created without an ObjectDB
    #    (e.g. in tests). Handlers that need a real ObjectDB guard internally.
    npc_objectdb = clash.npc_opponent.objectdb

    if npc_objectdb is None:
        # No ObjectDB to target — skip effect application.
        return selected

    context = ResolutionContext(
        character=npc_objectdb,
        target=npc_objectdb,
        harm_caused_by=_initiator_character(clash),
    )

    # 5. Apply all effects on the selected consequence.
    apply_all_effects(selected, context)

    return selected


# ---------------------------------------------------------------------------
# Task 4.2 -- end-of-clash resolution pool firing
# ---------------------------------------------------------------------------


@transaction.atomic
def resolve_clash(
    *,
    clash: Clash,
    resolution: ClashResolution,
    round_number: int,
) -> ClashResolutionResult:
    """Mark a clash as RESOLVED and fire its resolution consequence pool.

    Sets ``clash.status = RESOLVED``, ``clash.resolution = resolution``,
    ``clash.resolved_round = round_number``, saves.

    Fires the resolution pool (``clash.resolution_consequence_pool``):
      - maps the ``resolution`` tier to a ``CheckOutcome`` via
        ``_resolution_to_check_outcome``
      - filters ``pool.cached_consequences`` to entries with matching
        ``outcome_tier``
      - weight-picks via ``select_weighted``
      - applies effects via ``apply_all_effects``

    If no pool entry matches the resolution tier, ``consequence_applied``
    in the result is ``None`` and no effects are applied.

    Effect context targets the NPC opponent's ObjectDB as both ``character``
    and ``target``. If ``npc_opponent.objectdb`` is ``None`` (opponent has no
    attached world object -- common for non-ephemeral persona-bearing
    opponents in some setups), effect application is **skipped entirely**.
    The selected ``Consequence`` is still returned so callers can see which
    one was drawn, but no ``apply_all_effects`` call is made.  Callers that
    need to distinguish "consequence drawn and applied" from "consequence
    drawn but skipped" must check ``clash.npc_opponent.objectdb`` themselves
    before calling this function.

    Atomic -- all DB writes (Clash update + condition applications from effects)
    happen in one transaction.

    Args:
        clash: The active Clash instance to resolve.
        resolution: The ``ClashResolution`` tier determined by the round driver.
        round_number: The round number at which the clash was resolved (1-indexed).

    Returns:
        A frozen ``ClashResolutionResult`` with the resolved clash, the
        resolution tier, and the consequence applied (if any).
    """
    from world.checks.outcome_utils import (  # noqa: PLC0415
        select_weighted,
    )
    from world.checks.types import (  # noqa: PLC0415
        ResolutionContext,
    )
    from world.mechanics.effect_handlers import (  # noqa: PLC0415
        apply_all_effects,
    )

    # 1. Mark the clash resolved.
    clash.status = ClashStatus.RESOLVED
    clash.resolution = resolution
    clash.resolved_round = round_number
    clash.save(update_fields=["status", "resolution", "resolved_round"])

    # 2. Fire the resolution pool.
    pool = clash.resolution_consequence_pool

    # Map the resolution tier -> CheckOutcome for pool filtering.
    outcome = _resolution_to_check_outcome(resolution)

    # Filter pool's consequences to those matching the outcome tier.
    all_consequences = pool.cached_consequences
    tier_entries = [wc for wc in all_consequences if wc.outcome_tier == outcome]

    if not tier_entries:
        return ClashResolutionResult(
            clash=clash,
            resolution=resolution,
            consequence_applied=None,
        )

    # 3. Weighted selection.
    selected_wc = select_weighted(tier_entries)
    selected = selected_wc.consequence

    # 4. Build ResolutionContext targeting the NPC's ObjectDB.
    #    npc_opponent.objectdb may be None for opponents created without an ObjectDB
    #    (e.g. in tests, or non-ephemeral persona-bearing opponents in some setups).
    #    Effect application is skipped entirely when objectdb is None --
    #    the selected Consequence is still returned for caller visibility.
    npc_objectdb = clash.npc_opponent.objectdb

    if npc_objectdb is not None:
        context = ResolutionContext(
            character=npc_objectdb,
            target=npc_objectdb,
            harm_caused_by=_initiator_character(clash),
        )
        apply_all_effects(selected, context)

    return ClashResolutionResult(
        clash=clash,
        resolution=resolution,
        consequence_applied=selected,
    )


# ---------------------------------------------------------------------------
# Task 5.1 — clash opportunity detection
# ---------------------------------------------------------------------------

_DEFAULT_THRESHOLD = 10  # TODO(tuning): replace with authored attack-power fields when available


@transaction.atomic
def detect_clash_opportunities(*, encounter: CombatEncounter, round_number: int) -> list[Clash]:
    """Inspect the round's declared PC + NPC actions and the opponents' state,
    and create ``Clash`` rows for each opportunity that emerges.

    Detects four flavors:
      - **CLASH** — opposed clash-capable PC attack vs clash-capable NPC action.
      - **LOCK/SUSTAINING** — a lock-applying PC technique lands on the boss;
        PC wins by sustaining the lock to its threshold.
      - **LOCK/ESCAPING** — a lock-applying NPC action targets PCs; each targeted
        PC must escape.
      - **WARD** — a sustained NPC attack opens; one WARD per (opponent, entry)
        pair, idempotent for the duration.
      - **BREAK** — opponent has a standing barrier; one BREAK per opponent,
        idempotent until breached.

    Any flavor whose authored resolution pool is missing (None) is skipped rather
    than crashing — a missing pool is a content authoring gap, not a bug.

    Atomic — if any individual row write fails, none persist.

    Returns the list of newly-created ``Clash`` rows (already-existing WARD/BREAK
    rows are not included in the returned list). Every read that opens clashes is ordered
    by pk (the declared actions, the opponents' actions, a lock-applying action's targets,
    the opponents with a barrier), so the ``Clash.pk`` order the round resolves them in
    does not depend on the order the database returns rows in.
    """
    created: list[Clash] = []

    created.extend(_detect_clash_flavor(encounter=encounter, round_number=round_number))
    created.extend(_detect_lock_sustaining(encounter=encounter, round_number=round_number))
    created.extend(_detect_lock_escaping(encounter=encounter, round_number=round_number))
    created.extend(_detect_ward(encounter=encounter, round_number=round_number))
    created.extend(_detect_break(encounter=encounter, round_number=round_number))

    return created


def _detect_clash_flavor(*, encounter: CombatEncounter, round_number: int) -> list[Clash]:
    """Detect CLASH-flavor opportunities: opposed clash-capable attacks.

    For each PC round action with a clash-capable technique targeting an opponent,
    check whether the opponent's NPC action this round also has a clash_capable
    threat entry.  If both sides are clash-capable and the PC technique has a
    resolution pool, form a CLASH.

    Skips silently when the PC technique's ``clash_resolution_pool`` is None — a
    Clash without a resolution pool cannot fire its resolution effects and is a
    content-authoring gap, not a runtime case.

    Private helper — call only from ``detect_clash_opportunities``.
    """
    from world.combat.models import CombatRoundAction  # noqa: PLC0415

    created: list[Clash] = []

    pc_actions = (
        CombatRoundAction.objects.filter(
            participant__encounter=encounter,
            round_number=round_number,
            focused_action__clash_capable=True,
            focused_opponent_target__isnull=False,
        )
        .select_related(
            "participant__character_sheet",
            "focused_action",
            "focused_opponent_target",
        )
        .order_by("pk")
    )

    # Pre-resolve clash config once for the intensity floor.
    from world.combat.services import get_clash_config  # noqa: PLC0415
    from world.combat.services.rounds.waiting_strikes import is_stopped  # noqa: PLC0415

    intensity_floor = get_clash_config().clash_min_intensity

    for pc_action in pc_actions:
        if is_stopped(pc_action.participant):
            continue
        clash = _build_clash_for_action(
            pc_action,
            encounter=encounter,
            round_number=round_number,
            intensity_floor=intensity_floor,
        )
        if clash is not None:
            created.append(clash)

    return created


def _build_clash_for_action(
    pc_action: CombatRoundAction,
    *,
    encounter: CombatEncounter,
    round_number: int,
    intensity_floor: int,
) -> Clash | None:
    """Form a CLASH for one PC action, or return None if no clash opens.

    Applies the gates in order: technique has a resolution pool, a matching
    clash-capable NPC action exists this round, the property opposition gate
    passes, and the intensity floor is met.
    """
    from world.combat.models import (  # noqa: PLC0415
        Clash,
        CombatOpponentAction,
    )
    from world.combat.services import compute_intensity_for_clash  # noqa: PLC0415

    technique = pc_action.focused_action
    opponent = pc_action.focused_opponent_target

    # Skip if no resolution pool — cannot create a non-nullable FK row.
    if technique.clash_resolution_pool is None:
        return None

    # The opponent may emit several actions in one round (e.g. a swarm). A PC's
    # focused action forms at most one clash, so pick a clash-capable NPC action.
    npc_action = (
        CombatOpponentAction.objects.select_related("threat_entry")
        .filter(
            opponent=opponent,
            opponent__status=OpponentStatus.ACTIVE,  # a beaten one opens nothing (#5770)
            round_number=round_number,
            threat_entry__clash_capable=True,
        )
        .order_by("pk")
        .first()
    )
    if npc_action is None:
        return None  # no clash-capable NPC action this round — no clash

    # Property-based opposition gate — clash only opens if technique and
    # threat entry share at least one Property. Legacy-permissive: when
    # either side has no authored effect properties, fall through (we're
    # in pre-Phase-1 content territory). Once seed content authors
    # Properties for production, the gate engages naturally.
    pc_props = _technique_effect_property_ids(technique)
    npc_props = frozenset(npc_action.threat_entry.effect_properties.values_list("pk", flat=True))
    if pc_props and npc_props and not can_clash(pc_props, npc_props):
        return None

    # Intensity floor — prevents trivial round-1 clashes. When floor is 0
    # (default — set to a real value by seed content), this is a no-op.
    if intensity_floor > 0:
        effective_intensity = compute_intensity_for_clash(pc_action.participant, pc_action)
        if effective_intensity < intensity_floor:
            return None

    # Determine thresholds from authored attack strength. Use the technique's first damage
    # profile's size (in tenths of a level) if a profile exists, and the threat entry's attack
    # size in the same unit; if neither side provides signal, use the design scaffold default.
    pc_power = _technique_attack_power(technique)
    npc_power = (npc_action.threat_entry.attack_size or 0) // 10
    threshold = max(pc_power, npc_power) or _DEFAULT_THRESHOLD

    return Clash.objects.create(
        encounter=encounter,
        npc_opponent=opponent,
        initiator=pc_action.participant.character_sheet,
        resolution_consequence_pool=technique.clash_resolution_pool,
        per_round_consequence_pool=technique.clash_per_round_pool,
        flavor=ClashFlavor.CLASH,
        progress=0,
        pc_win_threshold=threshold,
        npc_win_threshold=threshold,
        started_round=round_number,
        triggering_threat_entry=npc_action.threat_entry,
    )


def _detect_lock_sustaining(*, encounter: CombatEncounter, round_number: int) -> list[Clash]:
    """Detect LOCK/SUSTAINING opportunities: PC lock-applying techniques.

    For each PC whose focused technique is lock-applying (``is_lock_applying``
    cached_property — at least one applied condition with ``is_clash_lock=True``),
    form a LOCK/SUSTAINING clash. The PC holds the lock; the NPC tries to break free.

    pc_win_threshold is taken from the lock condition's ``clash_lock_strength``
    (defaulting to ``_DEFAULT_THRESHOLD`` when null).

    ``triggering_threat_entry`` is set to the NPC's round action's threat entry
    (kept for the clash's narration and pools).  When there is no NPC action this round,
    ``triggering_threat_entry`` is left null.

    Skips silently when the technique's ``clash_resolution_pool`` is None.

    Private helper — call only from ``detect_clash_opportunities``.
    """
    from world.combat.models import (  # noqa: PLC0415
        Clash,
        CombatOpponentAction,
        CombatRoundAction,
    )

    created: list[Clash] = []

    pc_actions = (
        CombatRoundAction.objects.filter(
            participant__encounter=encounter,
            round_number=round_number,
            focused_action__isnull=False,
            focused_opponent_target__isnull=False,
        )
        .select_related(
            "participant__character_sheet",
            "focused_action",
            "focused_opponent_target",
        )
        .order_by("pk")
    )

    for pc_action in pc_actions:
        technique = pc_action.focused_action
        if not technique.is_lock_applying:
            continue

        if technique.clash_resolution_pool is None:
            continue

        opponent = pc_action.focused_opponent_target

        # Find the clash-lock condition to read its strength.
        lock_application = (
            technique.condition_applications.select_related("condition")
            .filter(condition__is_clash_lock=True)
            .first()
        )
        if lock_application is None:
            # is_lock_applying returned True but no row found — data inconsistency;
            # skip defensively.
            continue
        grip = clash_meters.landed_grip(
            opponent.objectdb,
            pc_action.participant.character_sheet.character,
            lock_application.condition,
        )
        if grip is None:
            continue
        threshold = lock_application.condition.clash_lock_strength or _DEFAULT_THRESHOLD

        # Find the NPC's round action for break-free pressure source.
        triggering_entry = None
        npc_action = (
            CombatOpponentAction.objects.filter(
                opponent=opponent,
                round_number=round_number,
            )
            .select_related("threat_entry")
            .first()
        )
        if npc_action is not None:
            triggering_entry = npc_action.threat_entry

        clash = Clash.objects.create(
            encounter=encounter,
            npc_opponent=opponent,
            initiator=pc_action.participant.character_sheet,
            resolution_consequence_pool=technique.clash_resolution_pool,
            per_round_consequence_pool=technique.clash_per_round_pool,
            flavor=ClashFlavor.LOCK,
            lock_pc_role=LockPcRole.SUSTAINING,
            grip=grip,
            progress=0,
            pc_win_threshold=threshold,
            npc_win_threshold=None,
            started_round=round_number,
            triggering_threat_entry=triggering_entry,
        )
        created.append(clash)

    return created


def _detect_lock_escaping(*, encounter: CombatEncounter, round_number: int) -> list[Clash]:
    """Detect LOCK/ESCAPING opportunities: lock-applying NPC actions.

    For each NPC round action whose threat entry is ``is_lock_applying``, and
    for each targeted PC participant, form a LOCK/ESCAPING clash.  The PC must
    escape; the NPC maintains the lock.

    ``pc_win_threshold`` is the design-scaffold default (``_DEFAULT_THRESHOLD``). The NPC's side
    is the difficulty the escaping PC rolls against (``clash_difficulty``, #5424), not a push.

    A linked grip keeps its own severity. A standalone lock starts at its midpoint.

    Skips silently when the threat entry has no ``clash_resolution_pool``.

    Private helper — call only from ``detect_clash_opportunities``.
    """
    from world.combat.models import (  # noqa: PLC0415
        Clash,
        CombatOpponentAction,
    )

    created: list[Clash] = []

    npc_actions = (
        CombatOpponentAction.objects.filter(
            opponent__encounter=encounter,
            opponent__status=OpponentStatus.ACTIVE,  # a beaten one opens nothing (#5770)
            round_number=round_number,
            threat_entry__is_lock_applying=True,
        )
        .select_related("opponent", "threat_entry")
        .order_by("pk")
    )

    for npc_action in npc_actions:
        entry = npc_action.threat_entry
        if entry.clash_resolution_pool is None:
            continue

        template = entry.conditions_applied.filter(is_clash_lock=True).first()
        threshold = (
            template.clash_lock_strength or _DEFAULT_THRESHOLD if template else _DEFAULT_THRESHOLD
        )
        for participant in npc_action.targets.select_related("character_sheet").order_by("pk"):
            grip = _escaping_clash_grip(participant, npc_action, template)
            if template and not grip:
                continue
            clash = Clash.objects.create(
                encounter=encounter,
                npc_opponent=npc_action.opponent,
                initiator=participant.character_sheet,
                resolution_consequence_pool=entry.clash_resolution_pool,
                per_round_consequence_pool=entry.clash_per_round_pool,
                flavor=ClashFlavor.LOCK,
                lock_pc_role=LockPcRole.ESCAPING,
                grip=grip,
                progress=0 if grip else threshold // 2,
                pc_win_threshold=threshold,
                npc_win_threshold=None,
                started_round=round_number,
                triggering_threat_entry=entry,
            )
            created.append(clash)

    return created


def _escaping_clash_grip(
    participant: CombatParticipant,
    npc_action: CombatOpponentAction,
    template: ConditionTemplate | None,
) -> ConditionInstance | None:
    if template is None:
        return None
    return clash_meters.landed_grip(
        participant.character_sheet.character, npc_action.opponent.objectdb, template
    )


def _rampart_covering_ward_target(npc_action: CombatOpponentAction) -> Rampart | None:
    """Return the Rampart covering the sustained attack's PC target, if any (#2209).

    A sustained attack targets one or more PCs (``npc_action.targets``); the
    WARD binds to the first target's position, mirroring the singular "the
    sustained attack's PC target" framing — a barrage that hits multiple PCs
    still opens one WARD clash for the (opponent, threat entry) pair.
    """
    from world.areas.positioning.services import position_of, rampart_at  # noqa: PLC0415

    target_participant = npc_action.targets.first()
    if target_participant is None:
        return None
    position = position_of(target_participant.character_sheet.character)
    if position is None:
        return None
    return rampart_at(position)


def _detect_ward(*, encounter: CombatEncounter, round_number: int) -> list[Clash]:
    """Detect WARD opportunities: sustained NPC attacks.

    For each NPC round action with a sustained-attack threat entry, create a
    WARD clash — unless one already exists for that (opponent, threat entry)
    pair (a sustained attack opens exactly one WARD for its duration).

    ``ward_ends_on_round = round_number + sustained_duration_rounds``
    ``progress`` starts at ``pc_win_threshold`` (full ward integrity; NPC drains it) —
    UNLESS the target stands at a rampart-covered position (#2209), in which
    case ``clash.rampart`` is set and ``progress`` instead starts at the
    rampart's current ``integrity`` (``pc_win_threshold`` is unchanged either way).
    ``pc_win_threshold = sustained_duration_rounds * _DEFAULT_THRESHOLD``

    Skips silently when the threat entry has no ``clash_resolution_pool``.

    Private helper — call only from ``detect_clash_opportunities``.
    """
    from world.combat.models import (  # noqa: PLC0415
        Clash,
        CombatOpponentAction,
    )

    created: list[Clash] = []

    npc_actions = (
        CombatOpponentAction.objects.filter(
            opponent__encounter=encounter,
            opponent__status=OpponentStatus.ACTIVE,  # a beaten one opens nothing (#5770)
            round_number=round_number,
            threat_entry__is_sustained_attack=True,
        )
        .select_related("opponent", "threat_entry")
        .order_by("pk")
    )

    for npc_action in npc_actions:
        entry = npc_action.threat_entry
        if entry.clash_resolution_pool is None:
            continue

        # Idempotency: skip if an active WARD already exists for this pair.
        already_active = Clash.objects.filter(
            encounter=encounter,
            npc_opponent=npc_action.opponent,
            flavor=ClashFlavor.WARD,
            status=ClashStatus.ACTIVE,
            triggering_threat_entry=entry,
        ).exists()
        if already_active:
            continue

        duration = entry.sustained_duration_rounds or 1
        threshold = duration * _DEFAULT_THRESHOLD
        ward_ends = round_number + duration

        rampart = _rampart_covering_ward_target(npc_action)
        progress = rampart.integrity if rampart is not None else threshold

        clash = Clash.objects.create(
            encounter=encounter,
            npc_opponent=npc_action.opponent,
            initiator=None,
            resolution_consequence_pool=entry.clash_resolution_pool,
            per_round_consequence_pool=entry.clash_per_round_pool,
            flavor=ClashFlavor.WARD,
            lock_pc_role=None,
            progress=progress,
            pc_win_threshold=threshold,
            npc_win_threshold=None,
            ward_ends_on_round=ward_ends,
            started_round=round_number,
            triggering_threat_entry=entry,
            rampart=rampart,
        )
        created.append(clash)

    return created


def _detect_break(*, encounter: CombatEncounter, round_number: int) -> list[Clash]:
    """Detect BREAK opportunities: opponents with a standing barrier.

    For each CombatOpponent in the encounter with a non-null ``barrier_strength``,
    create a BREAK clash — unless one already exists (the barrier is a standing
    target until breached or the encounter ends).

    ``pc_win_threshold = opponent.barrier_strength``
    ``progress`` starts at 0 (PCs must accumulate up to threshold).

    Skips silently when the opponent has no ``barrier_break_pool``.

    Private helper — call only from ``detect_clash_opportunities``.
    """
    from world.combat.models import (  # noqa: PLC0415
        Clash,
        CombatOpponent,
    )

    created: list[Clash] = []

    opponents = (
        CombatOpponent.objects.filter(
            encounter=encounter,
            barrier_strength__isnull=False,
            barrier_break_pool__isnull=False,
        )
        .select_related("barrier_break_pool")
        .order_by("pk")
    )

    for opponent in opponents:
        if opponent.barrier_break_pool is None:
            continue

        # Idempotency: skip if an active BREAK already exists for this opponent.
        already_active = Clash.objects.filter(
            encounter=encounter,
            npc_opponent=opponent,
            flavor=ClashFlavor.BREAK,
            status=ClashStatus.ACTIVE,
        ).exists()
        if already_active:
            continue

        clash = Clash.objects.create(
            encounter=encounter,
            npc_opponent=opponent,
            initiator=None,
            resolution_consequence_pool=opponent.barrier_break_pool,
            per_round_consequence_pool=None,
            flavor=ClashFlavor.BREAK,
            lock_pc_role=None,
            progress=0,
            pc_win_threshold=opponent.barrier_strength,
            npc_win_threshold=None,
            ward_ends_on_round=None,
            started_round=round_number,
            triggering_threat_entry=None,
        )
        created.append(clash)

    return created


def _technique_attack_power(technique: Technique) -> int:
    """Return a representative attack-power value for a Technique.

    Reads the first damage profile's size in tenths of a level if one exists.  Falls back
    to 0 when no damage profile is attached (caller applies the design-scaffold
    default).

    Private helper — used only by ``_detect_clash_flavor``.
    """
    profile = technique.damage_profiles.first()
    if profile is None:
        return 0
    return profile.size_tenths


# ---------------------------------------------------------------------------
# Task 5.2 — per-clash round driver
# ---------------------------------------------------------------------------


def _consecutive_idle_rounds(clash: Clash) -> int:
    """Count consecutive trailing ``ClashRound``s with no ``ClashContribution`` rows.

    The canonical BREAK-abandonment signal: PCs stopped declaring contributions.
    Reads the persisted ``ClashRound`` rows for this clash ordered newest-first.
    Iterates until a round with contributions is hit, or all rows are exhausted.

    Pure read — no DB writes, no mutation of inputs.

    Private helper — called only by ``run_clash_round``.
    """
    count = 0
    for round_row in clash.rounds.order_by("-round_number"):
        if not round_row.contributions.exists():
            count += 1
        else:
            break
    return count


@transaction.atomic
def run_clash_round(
    *,
    clash: Clash,
    round_number: int,
    pc_contributions: list[PreparedClashContribution],
    config_clash: ClashConfig,
) -> ClashRoundResult:
    """Drive one round of a clash: per-PC commit (with affinity tilt) → aggregate
    → per-round pool → threshold check (resolve if crossed).

    Composes the Phase 2–4 service functions into a single atomic round driver.
    If any inner step raises, the entire round (ClashRound row, ClashContribution
    rows, and ``clash.progress`` update) rolls back via the outer ``@transaction.atomic``.

    Args:
        clash: The active ``Clash`` instance to advance by one round.
        round_number: The 1-indexed round being processed.
        pc_contributions: List of ``PreparedClashContribution`` objects, one per
            PC participating this round.  May be empty (NPC-only push or idle round).
        config_clash: Clash tuning knobs (thresholds, deltas, abandon window, etc.).

    Returns:
        A frozen ``ClashRoundResult`` with the persisted ``ClashRound`` row and
        the updated meter state.  The clash's ``status`` may be ``RESOLVED`` on
        return if a threshold was crossed.

    Raises:
        Any exception from the inner service functions propagates after rolling
        back the transaction.
    """
    # -------------------------------------------------------------------------
    # 1. Per-PC commit — call commit_to_clash once per contribution.
    # -------------------------------------------------------------------------
    clash_meters.lock_round(clash, round_number)
    contribution_results: list[ClashContributionResult] = []
    for contrib in pc_contributions:
        result = commit_to_clash(
            character_sheet=contrib.character_sheet,
            technique=contrib.technique,
            clash=clash,
            action_slot=contrib.action_slot,
            config_clash=config_clash,
            effort_level=contrib.effort_level,
        )
        contribution_results.append(result)

    # -------------------------------------------------------------------------
    # 2. Aggregate — writes ClashRound + ClashContribution rows and updates
    #    clash.progress. The in-memory instance is kept fully in sync.
    # -------------------------------------------------------------------------
    round_result = aggregate_clash_round(
        clash=clash,
        round_number=round_number,
        pc_contributions=contribution_results,
        config=config_clash,
    )

    # -------------------------------------------------------------------------
    # 4. Per-round consequence pool — fires incremental feedback effects.
    # -------------------------------------------------------------------------
    fire_clash_per_round(clash=clash, clash_round=round_result.clash_round)

    # -------------------------------------------------------------------------
    # 5. Threshold / abandon check — determine whether the clash should resolve.
    # -------------------------------------------------------------------------
    resolution = ClashResolution(round_result.meter_tier) if round_result.meter_tier else None
    if resolution is None and (round_number != clash.started_round or pc_contributions):
        expired = (
            (clash.flavor == ClashFlavor.CLASH and round_number > config_clash.max_round_cap)
            or (clash.flavor == ClashFlavor.WARD and round_number > clash.ward_ends_on_round)
            or (
                clash.flavor == ClashFlavor.BREAK
                and not pc_contributions
                and _consecutive_idle_rounds(clash) >= config_clash.break_abandon_idle_rounds
            )
        )
        if expired:
            resolution = clash_meters.expire(clash, round_number)

    # If a resolution was determined, fire resolve_clash and surface its result
    # on the round result (it was previously computed and discarded). The
    # round-resolution layer reads ``ClashRoundResult.resolution`` to broadcast
    # an outcome narration (#644).
    if resolution is not None:
        clash_resolution = resolve_clash(
            clash=clash, resolution=resolution, round_number=round_number
        )
        round_result = replace(round_result, resolution=clash_resolution)

    return round_result
