"""Shared row/technique-independent DE (damage-equivalent) formula core (#3390).

Extracted from ``world.magic.services.technique_power_eval`` (#3279) so the standalone
condition (``condition_power_eval.py``) and capability (``capability_power_eval.py``)
evaluators can price against the EXACT SAME formulas and the exact same self-anchoring
``ReferenceFrame`` the shipped Techniques panel already uses — never a second, drifting
implementation of the same math (#3390's whole point: one currency across three
instruments). ``technique_power_eval.py`` now imports this module for its own
row-independent arithmetic instead of inlining it.

**This refactor is REQUIRED to be byte-identical.** Every function body below is moved
verbatim (only renamed, un-underscored, and generalized in signature where the docstring
says so) from ``technique_power_eval.py``. The existing
``world/magic/tests/test_technique_power_eval_valuators.py`` regression suite — especially
``test_defend_content_parses_to_multiply_half_regression`` and
``test_defend_content_values_as_50_percent_mitigation`` — is the tripwire proving this.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
import statistics
from typing import TYPE_CHECKING

from world.checks.exceptions import ModifierConfigError
from world.magic.types.technique_power import (
    EvalContext,
    PayloadValuation,
    ReferenceFrame,
    ValuationProvenance,
)

if TYPE_CHECKING:
    from world.conditions.models import ConditionTemplate
    from world.traits.models import ResultChartOutcome

#: The lowest success level the synthetic "reference attack" lands at. The reference attack
#: is used by both the technique generic-modifier valuator and (#3390) the standalone
#: condition/capability valuators to measure how much a roll_modifier shift moves a nominal
#: attack's expected damage; a fixed synthetic attack (rather than any one payload's own
#: numbers) avoids circularity — see :func:`reference_attack_de`.
_MITIGATION_REFERENCE_MIN_SL = 1


@dataclass(frozen=True, slots=True)
class MatchupBand:
    """One outcome's share of the 1-100 roll space (#3279, extracted #3390).

    Local stand-in for ``web.admin.tuning.checks_analytics.OutcomeBand`` — only
    the two fields every evaluator reads (``success_level``, ``probability``).
    """

    success_level: int
    probability: float


def matchup_bands(context: EvalContext) -> list[MatchupBand]:
    """Replicate ``checks_analytics.compute_matchup`` locally (#3279, extracted #3390).

    Derives the roller-minus-target rank difference exactly as
    ``CheckRank.get_rank_difference`` does (a total below zero has a rank below 0, as a
    real roll reads it), selects the
    nearest seeded ``ResultChart`` for that difference, then walks every possible roll
    1..100 applying the same clamp the check engine applies
    (``effective = max(1, min(100, roll + roll_modifier))``) and tallies which
    ``ResultChartOutcome`` row each lands in. Returns ``[]`` when no
    ``ResultChart`` has been seeded at all (no rank difference to fall back to).

    ``world`` code must never import from ``web`` (web depends on world, not the
    reverse) — this is a local, byte-for-byte-equivalent replica of
    ``compute_matchup``'s ~40-line roll enumeration over the same tables, not a
    parallel formula.

    ``context.botch_immune`` (#4386) folds every botch band into the band of the chart's
    least-bad non-botch level (``world.checks.services.botch_floor_level``), as the roll
    resolves for a character who cannot botch.
    """
    from world.traits.models import (  # noqa: PLC0415
        CheckRank,
        ResultChart,
        ResultChartOutcome,
    )

    rank_difference = CheckRank.get_rank_difference(
        context.roller_points, context.target_difficulty
    )

    chart = ResultChart.get_chart_for_difference(rank_difference)
    if chart is None:
        return []

    outcome_rows = list(
        ResultChartOutcome.objects.filter(chart=chart)
        .select_related("outcome")
        .order_by("min_roll")
    )

    counts: dict[int, int] = {}
    levels: dict[int, int] = {}
    for roll in range(1, 101):
        effective = max(1, min(100, roll + context.roll_modifier))
        matched = next(
            (row for row in outcome_rows if row.min_roll <= effective <= row.max_roll),
            None,
        )
        if matched is None:
            continue
        key = matched.outcome_id
        counts[key] = counts.get(key, 0) + 1
        levels[key] = matched.outcome.success_level

    if context.botch_immune:
        return _fold_botch_bands(outcome_rows, counts, levels)
    return [
        MatchupBand(success_level=levels[key], probability=count / 100.0)
        for key, count in counts.items()
    ]


def _fold_botch_bands(
    outcome_rows: list[ResultChartOutcome],
    counts: dict[int, int],
    levels: dict[int, int],
) -> list[MatchupBand]:
    """``matchup_bands``' tallies with every botch counted at the chart's floor (#4386).

    The floor is ``botch_floor_level`` over the chart's own levels; its band gains the
    botch bands' rolls, and is added when it had no rolls of its own. Bands are keyed by
    level here, the only field a ``MatchupBand`` carries.
    """
    from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX  # noqa: PLC0415
    from world.checks.services import botch_floor_level  # noqa: PLC0415

    floor = botch_floor_level(row.outcome.success_level for row in outcome_rows)
    folded: dict[int, int] = {}
    for key, count in counts.items():
        level = levels[key]
        if floor is not None and level <= BOTCH_SUCCESS_LEVEL_MAX:
            level = floor
        folded[level] = folded.get(level, 0) + count
    return [
        MatchupBand(success_level=level, probability=count / 100.0)
        for level, count in folded.items()
    ]


def cached_impact_share(success_level: int, cache: dict[object, Decimal]) -> Decimal:
    """DB-backed ``impact_share`` lookup, memoized per evaluation run (#3279, #5424).

    The share of a level an impact roll of ``success_level`` adds, read from the staff-set
    ``ImpactGradeShare`` table, the table a live hit reads. ``cache`` is owned by the caller
    (fresh per evaluator run, or per standalone single-entity call) so a staff tuning edit is
    always picked up by the NEXT run, never stale across runs, only de-duplicated within one.
    """
    key = ("impact", success_level)
    if key not in cache:
        from world.combat.services.damage_level import impact_share  # noqa: PLC0415

        cache[key] = impact_share(success_level)
    return cache[key]


def cached_size_share(
    size: int | None, *, technique_level: int, holder_level: int, cache: dict[object, Decimal]
) -> Decimal:
    """A damage row's ``size`` as a share of a level for the technique at ``technique_level``
    and a caster at ``holder_level``, memoized in ``cache`` (#5424).

    0 for a row with no size or while the check lane is not seeded (``try_level_share``). Read
    once per distinct size and level pair per evaluation run, so pricing many rows costs no
    query per row.
    """
    key = ("size", size, technique_level, holder_level)
    if key not in cache:
        from world.mechanics.level_terms import try_level_share  # noqa: PLC0415

        cache[key] = try_level_share(
            size, modifier_level=technique_level, holder_level=holder_level
        ) or Decimal(0)
    return cache[key]


def expected_damage_at(level: Decimal) -> float:
    """The middle of the damage range at a fractional damage ``level`` (#5424).

    The evaluator prices a hit at the middle of its range, where a live hit lands anywhere
    in it. 0.0 while the damage lanes are not seeded: the Required content panel flags the
    empty lane, as it flagged the empty multiplier table before the level shape.
    """
    from world.checks.levels import damage_range  # noqa: PLC0415

    try:
        low, high = damage_range(level)
    except ModifierConfigError:
        return 0.0
    return (low + high) / 2


def expected_healing_at(level: Decimal) -> float:
    """The middle of the healing range at a fractional healing ``level`` (#5424).

    0.0 while the healing lanes are not seeded, as :func:`expected_damage_at` is.
    """
    from world.checks.levels import healing_range  # noqa: PLC0415

    try:
        low, high = healing_range(level)
    except ModifierConfigError:
        return 0.0
    return (low + high) / 2


def reference_attack_de(
    bands: list[MatchupBand],
    *,
    level: int,
    share_cache: dict[object, Decimal],
) -> float:
    """DE of the synthetic nominal reference attack at *bands* (#3279, extracted #3390, #5424).

    The reference attack is a hit by a character at ``level`` with no technique size, no
    weapon and no boost: its damage level is her own level plus the share of a level each
    band's impact grade adds (``ImpactGradeShare``), read in the damage range at that level.
    It is a synthetic attack, not a real ``TechniqueDamageProfile`` row, so a generic
    roll_modifier shift's DE impact can be measured without depending on any one payload's own
    (possibly non-attack) numbers. Shared by the technique generic-modifier valuator and, as of
    #3390, the standalone condition and capability generic-modifier/check-bridge valuators.
    """
    expected = 0.0
    for band in bands:
        if band.success_level < _MITIGATION_REFERENCE_MIN_SL:
            continue
        hit_level = Decimal(max(1, level)) + cached_impact_share(band.success_level, share_cache)
        expected += band.probability * expected_damage_at(hit_level)
    return expected


def dot_per_round(
    condition: ConditionTemplate, *, severity: float, stack_count: int = 1
) -> float | None:
    """Per-round DoT throughput for *condition* at *severity* (#3390, extracted from
    ``technique_power_eval._dot_valuation``'s core).

    ``severity`` accepts either a plain authored severity (a standalone condition
    valuation's ``at_severity``) or a cast's band-weighted expected severity (a
    technique valuation's float expectation) — both are the same "how severe" axis,
    just sourced differently by the two callers.

    ``stack_count`` is what the application gives; a condition never holds more than its
    ``max_stacks``, so no more are priced (#5647).

    Queries ``ConditionDamageOverTime.objects.filter(condition=condition)``
    (condition-level rows only — stage-specific DoT rows are not walked, a
    deliberate best-guess simplification inherited unchanged from the original
    technique valuator). Returns ``None`` when the condition carries no such row,
    else ``sum(dot.base_damage * (severity if dot.scales_with_severity else 1) *
    (stack_count if dot.scales_with_stacks else 1) for dot in dot_rows)``.
    """
    from world.conditions.models import ConditionDamageOverTime  # noqa: PLC0415

    dot_rows = list(ConditionDamageOverTime.objects.filter(condition=condition))
    if not dot_rows:
        return None

    stacks = min(stack_count, condition.max_stacks)
    return sum(
        dot.base_damage
        * (severity if dot.scales_with_severity else 1)
        * (stacks if dot.scales_with_stacks else 1)
        for dot in dot_rows
    )


def modifier_effect_shift(
    condition: ConditionTemplate, *, severity: float, stack_count: int = 1
) -> float | None:
    """Total non-team-lane ``ConditionModifierEffect`` shift for *condition* at *severity*
    (#3390, extracted from ``technique_power_eval._generic_modifier_valuation``'s per-band
    sum core).

    Queries ``ConditionModifierEffect.objects.filter(condition=condition).exclude(
    modifier_target__name=TEAM_DAMAGE_PERCENT_TARGET_NAME)`` — the team-damage-percent
    lane is priced separately (technique-only; #3390's standalone condition evaluator
    surfaces it as an ``UNPRICEABLE`` gap, see ``condition_power_eval.py``).
    Language-trait effects (#4090) are excluded too: the estimate prices a modifier as
    a bonus on the 1-100 combat roll, and a fluency bonus is not one. Returns ``None``
    when the condition carries no such (non-team-lane, non-language) row, else
    ``sum(effect.value * severity if effect.scales_with_severity else effect.value for
    effect in effects)``, counted once for each stack the application gives, up to
    ``max_stacks`` (#5647; once in all when the condition's stacks only add rounds).
    """
    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.mechanics.constants import TEAM_DAMAGE_PERCENT_TARGET_NAME  # noqa: PLC0415
    from world.traits.models import TraitType  # noqa: PLC0415

    effects = list(
        ConditionModifierEffect.objects.filter(condition=condition)
        .exclude(modifier_target__name=TEAM_DAMAGE_PERCENT_TARGET_NAME)
        .exclude(modifier_target__target_trait__trait_type=TraitType.LANGUAGE)
    )
    if not effects:
        return None

    stacks = condition.effect_stacks_at(min(stack_count, condition.max_stacks))
    return stacks * sum(
        (effect.value * severity if effect.scales_with_severity else effect.value)
        for effect in effects
    )


def condition_ids_with_language_effects(condition_ids: Collection[int]) -> set[int]:
    """Batch sibling of ``has_language_modifier_effects`` (#4090 queries-in-loop fix).

    One query covering many conditions: returns the subset of *condition_ids* that
    carry a ``ConditionModifierEffect`` toward a LANGUAGE trait, either directly
    (``condition_id``) or on one of their stages (``stage__condition_id``) —
    ``Q(condition_id__in=condition_ids) | Q(stage__condition_id__in=condition_ids)``.
    Designated by ``target_trait.trait_type``, never by name.

    A caller looping over N applied-condition rows (e.g.
    ``technique_power_eval._condition_application_valuations``) must call this ONCE
    with every row's condition id up front, never per-row — that was the #4090 review
    finding this function exists to fix (N rows -> 2N queries via a naive per-row
    ``has_language_modifier_effects`` call, since that function ran once per row in a
    function that itself runs twice per technique).
    """
    condition_ids = set(condition_ids)
    if not condition_ids:
        return set()

    from django.db.models import Q  # noqa: PLC0415

    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.traits.models import TraitType  # noqa: PLC0415

    rows = ConditionModifierEffect.objects.filter(
        Q(condition_id__in=condition_ids) | Q(stage__condition_id__in=condition_ids),
        modifier_target__target_trait__trait_type=TraitType.LANGUAGE,
    ).values_list("condition_id", "stage__condition_id")

    found: set[int] = set()
    for condition_id, stage_condition_id in rows:
        found.add(condition_id if condition_id is not None else stage_condition_id)
    return found


def has_language_modifier_effects(
    condition: ConditionTemplate, *, language_condition_ids: set[int] | None = None
) -> bool:
    """True when *condition* carries a ConditionModifierEffect toward a LANGUAGE trait (#4090).

    Designated by ``target_trait.trait_type``, never by name. Unlike
    ``modifier_effect_shift`` (condition-level rows only), this also catches a
    language effect authored on one of the condition's STAGES — a staged
    understanding condition whose language effect sits on a stage still has to
    report "not combat power," not a silent gap.

    Pass a precomputed ``language_condition_ids`` (from
    :func:`condition_ids_with_language_effects`, called ONCE over every id a loop will
    check) to avoid issuing one query per call; this is a membership check against
    that set with no query at all. Omit it for a genuine single-condition check — the
    fallback path reuses :func:`condition_ids_with_language_effects`'s own query
    rather than a second, drifting implementation of the same filter.
    """
    if language_condition_ids is not None:
        return condition.pk in language_condition_ids
    return condition.pk in condition_ids_with_language_effects([condition.pk])


def not_combat_power_valuation(condition: ConditionTemplate) -> PayloadValuation:
    """The explicit zero row a language effect reports instead of a silent zero (#4090)."""
    return PayloadValuation(
        kind="utility",
        label=condition.name,
        value=0.0,
        provenance=ValuationProvenance.NOT_COMBAT_POWER,
        detail="language comprehension effect; not combat power",
    )


def mitigation_value(
    condition: ConditionTemplate, *, duration: float, reference: ReferenceFrame
) -> tuple[float, str] | None:
    """Damage-mitigation DE value for *condition* over *duration* rounds (#3390, extracted
    from ``technique_power_eval._mitigation_valuation``'s core).

    Delegates the flow-step walk to
    ``world.magic.services.targeting.protective_magnitude``. ``multiply`` mode:
    ``(1 - factor) * reference.incoming_dpr * duration``. ``flat`` mode: ``amount *
    duration``, capped at ``reference.incoming_dpr * duration`` (a flat reduction can't
    logically mitigate more than the reference hit itself would have dealt). Returns
    ``None`` when the condition's protective family (if any) isn't a recognized
    MODIFY_PAYLOAD shape — the caller falls back to UNPRICEABLE. Returns
    ``(value, detail_string)`` so callers build their own labeled ``PayloadValuation``.
    """
    from world.magic.services import targeting  # noqa: PLC0415

    magnitude = targeting.protective_magnitude(condition)
    if magnitude is None:
        return None

    if magnitude.mode == targeting.PROTECTIVE_MAGNITUDE_MULTIPLY:
        value = (1 - magnitude.factor) * reference.incoming_dpr * duration
        detail = f"(1 - {magnitude.factor}) x incoming_dpr x {duration:.2f} expected rounds"
    else:
        cap = reference.incoming_dpr * duration
        raw = magnitude.amount * duration
        value = min(raw, cap) if cap > 0 else raw
        detail = f"{magnitude.amount} x {duration:.2f} expected rounds, capped at {cap:.2f}"

    return value, detail


def is_team_lane_condition(condition: ConditionTemplate) -> bool:
    """True if *condition* rides the bounded team-damage-percent lane (#2643, extracted
    #3390 from ``technique_power_eval._is_team_lane_condition``).

    A condition whose template carries a ``ConditionModifierEffect(
    modifier_target__name="team_damage_percent", scales_with_severity=True)`` row prices
    its severity via ``priced_percent_severity`` instead of its own authored formula —
    that lane needs a ``target_kind`` (ALLY vs ENEMY) to sign correctly, which only
    exists once a condition is wrapped in a technique's ``TechniqueAppliedCondition``
    row (#3390's standalone condition evaluator has no such context — see Decision 6 in
    issue #3390).
    """
    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.mechanics.constants import TEAM_DAMAGE_PERCENT_TARGET_NAME  # noqa: PLC0415

    return ConditionModifierEffect.objects.filter(
        condition=condition,
        modifier_target__name=TEAM_DAMAGE_PERCENT_TARGET_NAME,
        scales_with_severity=True,
    ).exists()


def has_stage_scoped_dot(condition: ConditionTemplate) -> bool:
    """True if *condition* carries any stage-scoped ``ConditionDamageOverTime`` row (#3390).

    :func:`dot_per_round` only reads condition-level DoT rows (matching
    ``technique_power_eval._dot_valuation``'s own pre-existing scope) — a stage-specific
    DoT row is invisible to it. The standalone condition evaluator surfaces that gap as a
    named ``UNPRICEABLE`` row rather than silently under-pricing (Decision 6 in #3390).
    """
    from world.conditions.models import ConditionDamageOverTime  # noqa: PLC0415

    return ConditionDamageOverTime.objects.filter(stage__condition=condition).exists()


def compute_reference_frame(context: EvalContext) -> ReferenceFrame:
    """Self-anchoring reference DPR for one evaluation run (#3279, extracted #3390).

    Median baseline attack DE across every technique carrying at least one damage-profile
    row, at *context* — the same self-anchoring bootstrap
    ``technique_power_eval.evaluate_all_with_reference``'s pass 1 always computed, now
    extracted as its own public function (Decision 2 in #3390) so the standalone
    condition and capability evaluators share the EXACT same reference computation and
    cache key rather than re-deriving a second median — "1 DE" means the same thing
    everywhere. ``technique_power_eval.evaluate_all_with_reference`` is now a thin
    wrapper: call this, then its own pass 2 as before.

    Deferred import of ``technique_power_eval`` (rather than a module-level import)
    because that module imports THIS one at module level for its own delegated
    formulas — a module-level import here would be circular.
    """
    from world.magic.models.techniques import Technique  # noqa: PLC0415
    from world.magic.services import technique_power_eval  # noqa: PLC0415

    share_cache: dict[object, Decimal] = {}
    bands = matchup_bands(context)

    attack_techniques = (
        Technique.objects.filter(damage_profiles__isnull=False)
        .distinct()
        .select_related("gift", "effect_type")
    )
    placeholder_reference = ReferenceFrame(
        outgoing_dpr=0.0, incoming_dpr=0.0, source_label="pending"
    )
    baseline_des = [
        technique_power_eval.evaluate_technique(
            technique,
            context,
            placeholder_reference,
            _share_cache=share_cache,
            _bands=bands,
        ).baseline_de
        for technique in attack_techniques
    ]

    if baseline_des:
        median = statistics.median(baseline_des)
        return ReferenceFrame(
            outgoing_dpr=median, incoming_dpr=median, source_label="median-attack estimate"
        )
    return ReferenceFrame(outgoing_dpr=0.0, incoming_dpr=0.0, source_label="no attack techniques")
