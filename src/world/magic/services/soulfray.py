"""Soulfray accumulation, severity, warning, and mishap service functions."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.magic.models import SoulfrayConfig
from world.magic.types import (
    MishapResult,
    SoulfrayResult,
    SoulfrayReveal,
    SoulfrayStageSummary,
    SoulfrayWarning,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.models.action_templates import ConsequencePool
    from actions.models.consequence_pools import ConsequencePoolEntry
    from actions.types import WeightedConsequence
    from world.checks.models import Consequence
    from world.checks.types import CheckResult, ResolutionContext
    from world.conditions.models import ConditionStage, ConditionTemplate
    from world.magic.models import CharacterAnima
    from world.magic.models.affinity import Affinity
    from world.magic.types.burn import SurplusDraw
    from world.mechanics.types import AppliedEffect
    from world.scenes.models import Interaction


def nonlethal_ceiling_for(summaries: Sequence[SoulfrayStageSummary]) -> int | None:
    """Highest severity a non-lethal cast may reach, over an already-built ladder summary.

    ``(lowest severity_threshold among stages that can kill) - 1``, floored at 0;
    ``None`` when no stage with a threshold can kill. A time-based stage (no
    threshold) never sets the cap. Pure, so the Soulfray Stage Builder's Danger
    rail shows exactly the cap the game applies (#4089).
    """
    thresholds = [
        summary.stage.severity_threshold
        for summary in summaries
        if summary.can_kill and summary.stage.severity_threshold is not None
    ]
    if not thresholds:
        return None
    return max(min(thresholds) - 1, 0)


def nonlethal_severity_ceiling() -> int | None:
    """Highest Soulfray severity that does NOT reach a death-risk stage.

    A death-risk stage is one whose pool's EFFECTIVE consequences (parent rows
    merged, exclusions honoured, the same rule the draw uses) include a
    ``character_loss`` row. Before #4089 this read the stage pool's own entries
    only, so a lethal row inherited from a shared parent pool was drawn but
    never capped. Returns ``None`` when no death-risk stage exists.
    """
    return nonlethal_ceiling_for(soulfray_ladder_summary())


def _nonlethal_bounded_advance(
    severity_to_add: int,
    soulfray_instance: object | None,
) -> tuple[int, SoulfrayResult | None]:
    """Bound a non-lethal severity advance below the death-risk ceiling.

    Returns ``(bounded_severity, short_circuit)``. ``short_circuit`` is a
    no-severity-added :class:`SoulfrayResult` when the caster is already at/above the
    safe ceiling (the cast must add nothing); otherwise it is ``None`` and the caller
    proceeds with ``bounded_severity``. When no death-risk stage exists the advance is
    returned unchanged.
    """
    return _bounded_advance(severity_to_add, soulfray_instance, nonlethal_severity_ceiling())


def _bounded_advance(
    severity_to_add: int,
    soulfray_instance: object | None,
    ceiling: int | None,
) -> tuple[int, SoulfrayResult | None]:
    """Bound a severity advance so the cumulative severity stays at or below ``ceiling``.

    The shared shape behind the non-lethal cap and the anima-0 cap (#4740); see
    ``_nonlethal_bounded_advance`` for the return contract. ``None`` = no cap.
    """
    if ceiling is None:
        return severity_to_add, None
    existing = soulfray_instance.severity if soulfray_instance is not None else 0
    bounded = min(severity_to_add, max(ceiling - existing, 0))
    if bounded > 0:
        return bounded, None
    # Already at/above the safe ceiling — preserve the current stage name, add nothing.
    stage_name = None
    if soulfray_instance is not None and soulfray_instance.current_stage:
        stage_name = soulfray_instance.current_stage.name
    return 0, SoulfrayResult(severity_added=0, stage_name=stage_name, stage_advanced=False)


def calculate_soulfray_severity(
    deficit: int,
    config: SoulfrayConfig,
    *,
    lethal: bool = True,
) -> int:
    """Compute the Soulfray severity a cast adds from how far below 0 anima it left her.

    Soulfray starts only below 0 anima (#5397): each point of ``deficit`` (the anima she
    lacked) adds ``config.deficit_scale``, and a cast that costs nothing, or spends exactly
    her last point, adds none. The size of her pool and what she has left play no part.

    ``lethal`` defaults to ``True`` so existing callers are unaffected. In a
    NON-LETHAL encounter (``lethal=False``) the returned severity is bounded below
    the first death-risk Soulfray stage (see ``nonlethal_severity_ceiling``), so a
    cast can never accumulate into stages that can kill.
    """
    from math import ceil  # noqa: PLC0415

    if deficit <= 0:
        return 0

    severity = ceil(config.deficit_scale * deficit)

    if not lethal:
        ceiling = nonlethal_severity_ceiling()
        if ceiling is not None:
            severity = min(severity, ceiling)

    return severity


def get_soulfray_warning(
    character: ObjectDB,
    *,
    requested_cost: int | None = None,
    anima: CharacterAnima | None = None,
    lethal: bool = True,
) -> SoulfrayWarning | None:
    """Return the Soulfray stage warning for the safety checkpoint.

    With no ``requested_cost`` this names the stage she is in now. With the cost a cast
    asks for (before any non-lethal clamp) and her ``anima``, a cast that costs more than
    she has names the stage that shortfall would leave her in, and ``anima_shortfall``
    carries the anima she lacks (#5397). A cast inside her anima falls back to the stage
    she is in now, as before.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    soulfray_instance = (
        ConditionInstance.objects.filter(
            target=character,
            condition_id=soulfray_condition_id(),
        )
        .select_related("current_stage", "current_stage__consequence_pool")
        .first()
    )

    if requested_cost is not None and anima is not None:
        projected = _projected_stage_warning(
            character=character,
            soulfray_instance=soulfray_instance,
            requested_cost=requested_cost,
            anima=anima,
            lethal=lethal,
        )
        if projected is not None:
            return projected

    if soulfray_instance is None or soulfray_instance.current_stage is None:
        return None

    stage = soulfray_instance.current_stage
    rows: list[WeightedConsequence] = []
    if stage.consequence_pool_id:
        from actions.services import get_effective_consequences  # noqa: PLC0415

        rows = get_effective_consequences(stage.consequence_pool)
    has_death_risk = any(wc.character_loss for wc in rows)

    return SoulfrayWarning(
        stage_name=stage.name,
        stage_description=stage.description,
        has_death_risk=has_death_risk,
        loss_chance_percent=(
            _loss_chance_percent(character, rows, SoulfrayConfig.objects.cached_singleton())
            if lethal
            else None
        ),
    )


def _projected_stage_warning(
    *,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - any puppet; read only for its sheet
    soulfray_instance: object | None,
    requested_cost: int,
    anima: CharacterAnima,
    lethal: bool,
) -> SoulfrayWarning | None:
    """The stage a cast's anima shortfall would leave her in, or ``None`` when it adds none.

    Reads what the cast itself will do: the shortfall past her anima and glut, the severity
    that earns at ``deficit_scale`` per point (bounded below the first death-risk stage when
    ``lethal`` is False), added to the severity she already carries. The stage is the one
    ``advance_condition_severity`` would resolve: the highest threshold at or below the new
    total, else the first stage a new condition starts in.
    """
    shortfall = max(requested_cost - anima.current - anima.glut, 0)
    if shortfall == 0:
        return None
    config = SoulfrayConfig.objects.cached_singleton()
    if config is None:
        return None
    severity = calculate_soulfray_severity(shortfall, config, lethal=lethal)
    ceiling = None if lethal else nonlethal_severity_ceiling()
    added, _short_circuit = _bounded_advance(severity, soulfray_instance, ceiling)
    if added <= 0:
        return None
    carried = soulfray_instance.severity if soulfray_instance is not None else 0
    summaries = soulfray_ladder_summary()
    if not summaries:
        return None
    reached = [
        summary
        for summary in summaries
        if summary.stage.severity_threshold is not None
        and summary.stage.severity_threshold <= carried + added
    ]
    summary = (
        max(reached, key=lambda item: item.stage.severity_threshold) if reached else summaries[0]
    )
    return SoulfrayWarning(
        stage_name=summary.stage.name,
        stage_description=summary.stage.description,
        has_death_risk=summary.can_kill,
        anima_shortfall=shortfall,
        loss_chance_percent=(
            _loss_chance_percent(character, list(summary.consequences), config) if lethal else None
        ),
    )


def _loss_chance_percent(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - any puppet; read only for its sheet
    rows: Sequence[WeightedConsequence],
    config: SoulfrayConfig | None,
) -> int | None:
    """The whole-percent chance one draw at a stage ends with the character lost (#5424).

    Two real rolls in a row, each read from the check card of the roll itself
    (``describe_check``), never a second chance model. The stage's draw (the resilience
    check) lands on a row that can lose the character with the card's chance for that
    result times the row's share of it; that row's death check (``loss_chance_percent`` in
    vitals, at the row's ``death_check_difficulty_level``) then loses the character with
    the card's chance over the failure pool. ``None`` when the stage holds no such row, the
    character has no sheet, or no result chart exists to read the odds from.
    """
    from world.checks.display import describe_check  # noqa: PLC0415
    from world.checks.services import difficulty_points  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.vitals.services import loss_chance_percent  # noqa: PLC0415

    sheet = character.character_sheet
    killers = [row for row in rows if row.character_loss]
    if sheet is None or config is None or not killers:
        return None
    card = describe_check(
        character,
        config.resilience_check_type,
        difficulty_points(config.base_check_difficulty_level),
        rows,
        extra_traits=activity_skill_terms(MagicActivity.SOULFRAY_RESILIENCE),
    )
    if card.rank_gap is None:
        return None
    # A result the roll cannot land on carries no chance, so a row there is never drawn.
    draw_chance = {result.success_level: result.chance_percent or 0 for result in card.results}
    level_weight: dict[int, int] = defaultdict(int)
    for row in rows:
        level_weight[int(row.outcome_tier.success_level)] += row.weight
    death_chance: dict[int | None, float | None] = {}
    total = 0.0
    for row in killers:
        level = int(row.outcome_tier.success_level)
        chance = draw_chance.get(level, 0)
        if level_weight[level] <= 0:
            return None
        death_level = row.consequence.death_check_difficulty_level
        if death_level not in death_chance:
            death_chance[death_level] = loss_chance_percent(
                sheet, difficulty_level=death_level, failure_pool=config.death_failure_pool
            )
        lost = death_chance[death_level]
        if lost is None:
            return None
        total += chance * (row.weight / level_weight[level]) * lost / 100
    return max(round(total), 1) if total > 0 else 0


def soulfray_condition_id() -> int | None:
    """Primary key of the condition template that IS Soulfray, or ``None`` when unset.

    Read from ``SoulfrayConfig.condition`` (#4122), so renaming the template in admin
    changes nothing. ``None`` means no config row exists or its condition is unset;
    a filter on ``condition_id=None`` then matches no row, so every read below
    degrades to "no Soulfray" until staff set the field (the Required content
    dashboard flags it).
    """
    config = SoulfrayConfig.objects.cached_singleton()
    return None if config is None else config.condition_id


def get_soulfray_template() -> ConditionTemplate | None:
    """The condition template that IS Soulfray, or ``None`` when the config leaves it unset."""
    config = SoulfrayConfig.objects.cached_singleton()
    return None if config is None else config.condition


def soulfray_stages() -> QuerySet[ConditionStage]:
    """Every stage of the Soulfray template, in ladder order.

    The template is the one ``SoulfrayConfig.condition`` names; empty while it is
    unset. Every Soulfray consumer reads the template through this module.
    """
    from world.conditions.models import ConditionStage  # noqa: PLC0415

    return ConditionStage.objects.filter(condition_id=soulfray_condition_id()).order_by(
        "stage_order"
    )


def is_soulfray_stage(stage: ConditionStage) -> bool:
    """Whether ``stage`` belongs to the Soulfray template."""
    condition_id = soulfray_condition_id()
    return condition_id is not None and stage.condition_id == condition_id


def soulfray_ladder_summary() -> list[SoulfrayStageSummary]:
    """Each Soulfray stage with its effective consequences, in ladder order (#4089).

    Two queries whatever the ladder size: the stages with their pools, then
    every entry of those pools and their parents. Never reads
    ``ConsequencePool.cached_consequences``, which is a cached_property on an
    identity-mapped row and outlives the request.
    """
    from actions.models import ConsequencePoolEntry  # noqa: PLC0415
    from actions.services import merge_pool_entries  # noqa: PLC0415

    stages = list(soulfray_stages().select_related("condition", "consequence_pool"))
    pool_ids: set[int] = set()
    for stage in stages:
        if stage.consequence_pool_id is not None:
            pool_ids.add(stage.consequence_pool_id)
            if stage.consequence_pool.parent_id is not None:
                pool_ids.add(stage.consequence_pool.parent_id)
    entries_by_pool: dict[int, list[ConsequencePoolEntry]] = defaultdict(list)
    if pool_ids:
        for entry in ConsequencePoolEntry.objects.filter(pool_id__in=pool_ids).select_related(
            "consequence"
        ):
            entries_by_pool[entry.pool_id].append(entry)

    summaries: list[SoulfrayStageSummary] = []
    for stage in stages:
        pool = stage.consequence_pool
        if pool is None:
            summaries.append(
                SoulfrayStageSummary(
                    stage=stage, pool=None, consequences=(), shared_consequence_ids=frozenset()
                )
            )
            continue
        parent_entries = entries_by_pool[pool.parent_id] if pool.parent_id else None
        consequences = tuple(merge_pool_entries(entries_by_pool[pool.pk], parent_entries))
        parent_ids = {e.consequence_id for e in parent_entries or () if not e.is_excluded}
        shared = frozenset(wc.consequence.pk for wc in consequences) & parent_ids
        summaries.append(
            SoulfrayStageSummary(
                stage=stage, pool=pool, consequences=consequences, shared_consequence_ids=shared
            )
        )
    return summaries


def select_mishap_pool(control_deficit: int) -> ConsequencePool | None:
    """Select a control mishap consequence pool based on deficit magnitude.

    Scans the cached catalog (#1846) in Python instead of a filtered
    ORDER BY ... LIMIT 1 query per call.
    """
    from world.magic.models import MishapPoolTier  # noqa: PLC0415

    candidates = [
        t
        for t in MishapPoolTier.objects.cached_all()
        if t.min_deficit <= control_deficit
        and (t.max_deficit is None or t.max_deficit >= control_deficit)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda t: t.min_deficit).consequence_pool


def _handle_soulfray_accumulation(  # noqa: PLR0913
    *,
    character: ObjectDB,
    soulfray_severity: int,
    soulfray_config: SoulfrayConfig,
    technique_check_result: CheckResult | None,
    lethal: bool = True,
    anima_current: int = 0,
    surplus: SurplusDraw | None = None,
) -> SoulfrayResult:
    """Handle Soulfray severity accumulation, stage advancement, and consequence pool.

    ``anima_current`` is her anima after this cast's deduction. While it is above 0,
    the cumulative severity stays below ``SoulfrayConfig.anima_zero_stage`` (#4740);
    the default 0 applies no such cap.
    """
    from world.conditions.models import (  # noqa: PLC0415
        ConditionInstance,
        ConditionTemplate,
    )
    from world.conditions.services import (  # noqa: PLC0415
        advance_condition_severity,
        apply_condition,
    )

    # Find or create Soulfray condition. The template is the one the config names,
    # not one found by name (#4122).
    soulfray_template = soulfray_config.condition
    if soulfray_template is None:
        msg = "SoulfrayConfig.condition is not set, so there is no Soulfray condition to apply."
        raise ConditionTemplate.DoesNotExist(msg)
    soulfray_instance = (
        ConditionInstance.objects.filter(
            target=character,
            condition=soulfray_template,
        )
        .select_related("current_stage")
        .first()
    )

    # Non-lethal: bound the CUMULATIVE severity below the first death-risk stage so a
    # non-lethal cast can never advance into (or past) a stage that can kill. The
    # per-cast severity clamp alone is insufficient because advancement accumulates.
    # Anima-0 stage (#4740): while she has anima left, the cumulative severity also
    # stays below the authored anima-0 stage. The lower of the two caps wins.
    ceilings = [soulfray_config.anima_zero_ceiling(anima_current)]
    if not lethal:
        ceilings.append(nonlethal_severity_ceiling())
    set_ceilings = [ceiling for ceiling in ceilings if ceiling is not None]
    if set_ceilings:
        soulfray_severity, short_circuit = _bounded_advance(
            soulfray_severity, soulfray_instance, min(set_ceilings)
        )
        if short_circuit is not None:
            return short_circuit

    if soulfray_instance is None:
        result = apply_condition(target=character, condition=soulfray_template)
        soulfray_instance = result.instance
        # apply_condition creates with severity=1. Use advance_condition_severity
        # to set the real severity and resolve the correct stage.
        advance_condition_severity(soulfray_instance, soulfray_severity - 1)
        soulfray_instance.refresh_from_db()

        # On first creation the pool is not fired; callers must trigger a second
        # accumulation for the stage threshold to evaluate.
        return SoulfrayResult(
            severity_added=soulfray_severity,
            stage_name=(
                soulfray_instance.current_stage.name if soulfray_instance.current_stage else None
            ),
            stage_advanced=soulfray_instance.current_stage is not None,
        )

    # Advance existing condition
    advance_result = advance_condition_severity(soulfray_instance, soulfray_severity)
    soulfray_instance.refresh_from_db()

    # Fire stage consequence pool if present
    current_stage = soulfray_instance.current_stage
    resilience_check, stage_consequence, reveal = _fire_stage_consequence_pool(
        character=character,
        current_stage=current_stage,
        soulfray_config=soulfray_config,
        technique_check_result=technique_check_result,
        lethal=lethal,
        surplus=surplus,
    )

    return SoulfrayResult(
        severity_added=soulfray_severity,
        stage_name=current_stage.name if current_stage else None,
        stage_advanced=advance_result.stage_changed,
        resilience_check=resilience_check,
        stage_consequence=stage_consequence,
        reveal=reveal,
    )


def accumulate_soulfray(  # noqa: PLR0913
    *,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    anima: CharacterAnima,
    deficit: int,
    soulfray_config: SoulfrayConfig | None,
    check_result: CheckResult | None,
    lethal: bool = True,
    defer_reveal: bool = False,
    surplus: SurplusDraw | None = None,
) -> SoulfrayResult | None:
    """Accumulate Soulfray severity from the pool state and apply stage consequences.

    Shared by ``use_technique`` (step 7) and, since #3573, by consented reactive
    protections (technique-interpose fire, standing-ward fire, upkeep). No-op when
    Soulfray is unconfigured or severity is non-positive. ``lethal=False`` bounds the
    accrued severity below the first death-risk stage.

    A dramatic stage draw's outcome wheel (``result.reveal``, #4089) is sent to the
    roller on commit. ``defer_reveal=True`` skips that send: the caller plays the
    reveal itself, in order with its own wheels, and must never drop it.

    ``surplus`` (#5347) is the cast's surplus of the Abyss: its one containment roll replaces
    the stage draw's own resilience roll, and its infection rows can land.
    """
    if not soulfray_config:
        return None
    anima.refresh_from_db()
    soulfray_severity = calculate_soulfray_severity(
        deficit=deficit,
        config=soulfray_config,
        lethal=lethal,
    )
    if soulfray_severity <= 0:
        return None
    result = _handle_soulfray_accumulation(
        character=character,
        soulfray_severity=soulfray_severity,
        soulfray_config=soulfray_config,
        technique_check_result=check_result,
        lethal=lethal,
        anima_current=anima.current,
        surplus=surplus,
    )
    if result.reveal is not None and not defer_reveal:
        # The wheel is delivered on commit: a rolled-back cast never spins a wheel.
        deliver_soulfray_reveal(character, result.reveal)
    return result


def surplus_context(character: ObjectDB, surplus: SurplusDraw | None) -> ResolutionContext:  # noqa: OBJECTDB_PARAM
    """The resolution context a mishap or Soulfray stage draw applies its consequence in.

    It carries the cast's surplus, the resonance whose burn reached the most Abyssal points and
    the threads the cast pulled (#5347), so an infection row knows what it spreads and where.
    """
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    if surplus is None:
        return ResolutionContext(character=character)
    return ResolutionContext(
        character=character,
        surplus=surplus.surplus,
        burned_resonance=surplus.burned_resonance,
        pulled_threads=surplus.pulled_threads,
    )


def record_infection_lines(surplus: SurplusDraw | None, applied: Sequence[AppliedEffect]) -> None:
    """Add the sentence of each infection that landed in ``applied`` to ``surplus.lines``."""
    if surplus is None:
        return
    from world.checks.constants import EffectType  # noqa: PLC0415

    for effect in applied:
        if effect.effect_type == EffectType.INFECT_FROM_SURPLUS and effect.applied:
            surplus.lines.extend(effect.description.splitlines())


def _gap_points(character: ObjectDB, gap_levels: int) -> int:  # noqa: OBJECTDB_PARAM - the caster
    """``gap_levels`` of control over intensity as check points at the caster's level width.

    A caster whose level has no width on the check lane (the lane is unseeded) reads the gap
    as points, as the roll did before control and intensity were levels.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.checks.levels import levels_to_points  # noqa: PLC0415
    from world.mechanics.level_terms import holder_level_of  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None or gap_levels == 0:
        return gap_levels
    try:
        return levels_to_points(Decimal(gap_levels), holder_level=holder_level_of(sheet))
    except ModifierConfigError:
        return gap_levels


def roll_containment(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster, any puppet with a check
    *,
    abyss_affinity: Affinity,
    control: int,
    intensity: int,
    config: SoulfrayConfig,
) -> CheckResult:
    """The one roll that contains a cast's surplus of the Abyss (#5347).

    The Soulfray resilience roll, plus her skill in the Abyss's affinity and her control
    against her intensity. Both are levels (#5424), the same gap the anima cost reads: the
    levels of control over intensity count as points at her level's width, so spare control
    helps her and a surplus of intensity hurts. The mishap draw and every Soulfray stage draw
    of the cast read this one roll.

    The maintainer's rule (2026-11-29): "someone makes an affinity check to try to contain the
    damage afterwards, using their Affinity skill, probably also with the current
    control/intensity weighted in."
    """
    from world.checks.services import (  # noqa: PLC0415
        difficulty_points,
        perform_check_with_modifiers,
    )
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.magic.services.resonance_checks import affinity_skill_terms  # noqa: PLC0415

    return perform_check_with_modifiers(
        character=character,
        check_type=config.resilience_check_type,
        target_difficulty=difficulty_points(config.base_check_difficulty_level),
        extra_modifiers=_gap_points(character, control - intensity),
        extra_traits=(
            *activity_skill_terms(MagicActivity.SOULFRAY_RESILIENCE),
            *affinity_skill_terms(abyss_affinity),
        ),
    )


@dataclass
class _CastShortfall:
    """Anima a resolving cast's caster came up short on beyond the cast's own cost."""

    caster_id: int
    deficit: int = 0


#: The cast resolving right now; None outside a cast's own resolution.
_CAST_SHORTFALL: ContextVar[_CastShortfall | None] = ContextVar("cast_shortfall", default=None)


@contextmanager
def cast_shortfall_scope(caster_id: int) -> Iterator[_CastShortfall]:
    """Collect what ``charge_anima_with_soulfray`` charges ``caster_id`` while a cast resolves.

    ``use_technique`` opens this around ``resolve_fn`` and adds the collected ``deficit`` to
    the cast's one Soulfray accrual, which reads the pool after every charge.
    """
    shortfall = _CastShortfall(caster_id=caster_id)
    token = _CAST_SHORTFALL.set(shortfall)
    try:
        yield shortfall
    finally:
        _CAST_SHORTFALL.reset(token)


def charge_anima_with_soulfray(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    cost: int,
    *,
    lethal: bool,
) -> None:
    """Charge ``cost`` anima for a spend with no cast of its own: deduct, then Soulfray.

    Never refuses for lack of anima (#5023).

    Inside the character's own resolving cast (``cast_shortfall_scope``) only the deduction
    happens here, and the cast accrues once for both.
    """
    from world.magic.models import CharacterAnima  # noqa: PLC0415
    from world.magic.services.anima import deduct_anima  # noqa: PLC0415

    deficit = deduct_anima(character, cost, lethal=lethal)
    cast = _CAST_SHORTFALL.get()
    if cast is not None and cast.caster_id == character.pk:
        cast.deficit += deficit
        return
    accumulate_soulfray(
        character=character,
        anima=CharacterAnima.objects.get(character_id=character.pk),
        deficit=deficit,
        soulfray_config=SoulfrayConfig.objects.cached_singleton(),
        check_result=None,
        lethal=lethal,
    )


def _stage_resilience_check(
    *,
    character: ObjectDB,
    soulfray_config: SoulfrayConfig,
    technique_check_result: CheckResult | None,
) -> CheckResult:
    """The resilience roll a Soulfray stage draw makes on its own (no surplus)."""
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.services import (  # noqa: PLC0415
        difficulty_points,
        perform_check_with_modifiers,
    )
    from world.checks.types import ModifierContribution  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.models import TechniqueOutcomeModifier  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    # 1. Technique outcome modifier (botch = penalty, crit = bonus)
    outcome_modifier = 0
    if technique_check_result and technique_check_result.outcome:
        outcome_mod = TechniqueOutcomeModifier.objects.filter(
            outcome=technique_check_result.outcome,
        ).first()
        if outcome_mod:
            outcome_modifier = outcome_mod.modifier_value

    # Perform resilience check — route through the aggregator so condition,
    # rollmod, equipment, character, and capability modifiers reach this check
    # (#2758). The stage's own ConditionCheckModifier is read there from her active Soulfray
    # condition (scaled by the stage), so it is not added here a second time (#5347). The
    # outcome modifier is domain-specific to soulfray and passes as a SOULFRAY-kind contribution.
    soulfray_contributions = []
    if outcome_modifier != 0:
        soulfray_contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.SOULFRAY,
                source_label="Technique outcome modifier",
                value=outcome_modifier,
            )
        )
    return perform_check_with_modifiers(
        character=character,
        check_type=soulfray_config.resilience_check_type,
        target_difficulty=difficulty_points(soulfray_config.base_check_difficulty_level),
        extra_contributions=soulfray_contributions or None,
        extra_traits=activity_skill_terms(MagicActivity.SOULFRAY_RESILIENCE),
    )


def _fire_stage_consequence_pool(  # noqa: PLR0913 - the stage, its config, the cast's rolls
    *,
    character: ObjectDB,
    current_stage: ConditionStage | None,
    soulfray_config: SoulfrayConfig,
    technique_check_result: CheckResult | None,
    lethal: bool,
    surplus: SurplusDraw | None = None,
) -> tuple[CheckResult | None, AppliedEffect | None, SoulfrayReveal | None]:
    """Fire a Soulfray stage's consequence pool: ``(resilience_check, applied, reveal)``.

    When ``lethal`` is False, ``character_loss`` consequences are filtered out of the
    pool before selection, so a non-lethal cast can never roll a death consequence. A row
    that spreads an infection is dropped the same way when the cast has no surplus (#5347).
    With a surplus the draw uses the cast's one containment roll and not its own resilience
    roll (#5347).
    ``reveal`` is the draw's outcome wheel (#4089): the stage pool's rows and the row the
    draw selected, or ``None`` when the draw selected no saved row.
    """
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        select_consequence_from_result,
    )

    if not current_stage or not current_stage.consequence_pool_id:
        return None, None, None

    from actions.services import get_effective_consequences  # noqa: PLC0415
    from world.magic.services.surplus import without_infection_rows  # noqa: PLC0415

    all_consequences = get_effective_consequences(current_stage.consequence_pool)
    consequences = without_infection_rows(all_consequences, surplus.surplus if surplus else 0)
    if not lethal:
        # The reveal carries every row of the stage pool (all_consequences below) and the
        # row the draw selected from the rows without character_loss.
        consequences = [wc for wc in consequences if not wc.character_loss]
    if not consequences:
        return None, None, None

    resilience_check = (
        surplus.containment
        if surplus is not None and surplus.containment is not None
        else _stage_resilience_check(
            character=character,
            soulfray_config=soulfray_config,
            technique_check_result=technique_check_result,
        )
    )

    # Select and apply consequence
    pending = select_consequence_from_result(character, resilience_check, consequences)
    applied = apply_resolution(pending, surplus_context(character, surplus))
    record_infection_lines(surplus, applied)
    if lethal and pending.selected_consequence.character_loss:
        _resolve_soulfray_character_loss(
            character, pending.selected_consequence, soulfray_config.death_failure_pool
        )
    reveal = _soulfray_reveal(
        soulfray_config=soulfray_config,
        check_result=pending.check_result,
        consequences=all_consequences,
        selected=pending.selected_consequence,
    )
    return pending.check_result, (applied[0] if applied else None), reveal


def _soulfray_reveal(
    *,
    soulfray_config: SoulfrayConfig,
    check_result: CheckResult,
    consequences: list[WeightedConsequence],
    selected: WeightedConsequence | Consequence,
) -> SoulfrayReveal | None:
    """The wheel for this draw, or None when the draw selected no saved row.

    ``consequences`` is the stage pool's rows and ``selected`` the row the draw selected.
    ``check_result`` carries the resolved success level. Whether the wheel spins is
    ``deliver_wheel``'s rule.
    """
    from world.checks.display import hidden_consequence_ids  # noqa: PLC0415

    if selected.pk is None:
        return None
    rows = tuple(consequences)
    return SoulfrayReveal(
        title=soulfray_config.resilience_check_type.public_name,
        check_result=check_result,
        rows=rows,
        selected=selected,
        hidden_ids=hidden_consequence_ids(rows),
    )


def deliver_soulfray_reveal(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the roller, any puppet
    reveal: SoulfrayReveal,
    *,
    interaction: Interaction | None = None,
) -> None:
    """Send one Soulfray reveal through the one wheel delivery function.

    With an ``interaction`` the wheel reaches whoever that Interaction reaches; without one
    it reaches the caster alone. Delivery runs on commit.
    """
    from world.checks.theater import deliver_wheel  # noqa: PLC0415

    deliver_wheel(
        title=reveal.title,
        check_result=reveal.check_result,
        rows=reveal.rows,
        selected=reveal.selected,
        landed_outcome=reveal.check_result.outcome,
        hidden_ids=reveal.hidden_ids,
        roller=character,
        interaction=interaction,
        location=character.location,
    )


def _resolve_soulfray_character_loss(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    selected: WeightedConsequence | Consequence,
    failure_pool: ConsequencePool | None,
) -> None:
    """A selected character_loss consequence rolls the death check; it never kills outright.

    Previously a selected character_loss consequence was a certain death (#4098 d.9). Now it
    goes through the one death check (``resolve_loss_check``, #5424) at the consequence's own
    ``death_check_difficulty_level``: a pass leaves her alive, and a failure draws from the
    staff failure pool, whose death row is the certain death that defers under an active
    Audere/Audere Majora ``death_deferred`` condition and applies now otherwise. No NPC
    Audere (decision 10): a character with no CharacterSheet is skipped via the cached
    accessor, never re-queried.
    """
    from actions.types import WeightedConsequence  # noqa: PLC0415
    from world.vitals import services as vitals_services  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None:
        return
    consequence = selected.consequence if isinstance(selected, WeightedConsequence) else selected
    vitals_services.resolve_loss_check(
        sheet,
        difficulty_level=consequence.death_check_difficulty_level,
        failure_pool=failure_pool,
    )


def _resolve_mishap(
    character: ObjectDB,
    pool: ConsequencePool,
    check_result: CheckResult,
    surplus: SurplusDraw | None = None,
) -> MishapResult | None:
    """Resolve a mishap rider using the main check result.

    With a surplus (#5347) the caller passes the cast's containment roll as ``check_result``.
    A row that spreads an infection is dropped when the cast has no surplus.
    """
    from actions.services import get_effective_consequences  # noqa: PLC0415
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        select_consequence_from_result,
    )
    from world.magic.services.surplus import without_infection_rows  # noqa: PLC0415

    consequences = without_infection_rows(
        get_effective_consequences(pool), surplus.surplus if surplus else 0
    )
    if not consequences:
        return None

    pending = select_consequence_from_result(character, check_result, consequences)
    applied = apply_resolution(pending, surplus_context(character, surplus))
    record_infection_lines(surplus, applied)

    return MishapResult(
        consequence_label=pending.selected_consequence.label,
        applied_effect_ids=[e.created_instance.pk for e in applied if e.created_instance],
    )
