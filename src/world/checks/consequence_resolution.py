"""Generic consequence resolution pipeline.

Decoupled from challenges — any system can map check results to
weighted consequences using select_consequence() + apply_resolution().
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from world.checks.constants import EffectType
from world.checks.display import hidden_consequence_ids
from world.checks.models import Consequence
from world.checks.outcome_tiers import tier_read_by
from world.checks.outcome_utils import filter_character_loss, select_weighted
from world.checks.services import perform_check
from world.checks.theater import deliver_wheel
from world.checks.types import PendingResolution
from world.mechanics.types import AppliedEffect

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from actions.types import WeightedConsequence
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm, ResolutionContext
    from world.scenes.models import Interaction
    from world.traits.models import CheckOutcome


def select_consequence(  # noqa: PLR0913 - keyword-only extra_traits mirrors perform_check
    character: ObjectDB,
    check_type: CheckType,
    target_difficulty: int,
    consequences: Sequence[Consequence | WeightedConsequence],
    extra_modifiers: int = 0,
    *,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    interaction: Interaction | None = None,
    rolled: CheckResult | None = None,
    harms_body: bool = False,
) -> PendingResolution:
    """Perform a check, then select a consequence from the pool with the roll's result.

    ``rolled`` is a roll the caller already made (a death check rolled through its own seam,
    #5424): it is used as the result and nothing is rolled again.

    Does NOT apply any effects. Returns an intermediate result that can be
    inspected, modified (future: rerolled), or applied.

    The draw is delivered through ``deliver_wheel``: to whoever ``interaction`` reaches, or
    to ``character`` alone when no Interaction is given.

    The caller assembles the consequence list; this function does not know
    about challenge templates, approaches, or any domain-specific structure.
    ``extra_traits`` adds skill terms to the roll (#4450). Selection is
    :func:`select_consequence_from_result`.
    """
    check_result = (
        rolled
        if rolled is not None
        else perform_check(
            character, check_type, target_difficulty, extra_modifiers, extra_traits=extra_traits
        )
    )
    pending = select_consequence_from_result(
        character, check_result, consequences, harms_body=harms_body
    )
    landed = pending.check_result.outcome
    if check_type is not None:
        title = check_type.public_name
    else:
        title = str(landed.name) if landed is not None else ""
    deliver_wheel(
        title=title,
        check_result=pending.check_result,
        rows=pending.rows,
        selected=pending.selected_consequence,
        landed_outcome=landed,
        hidden_ids=pending.hidden_ids,
        roller=character,
        interaction=interaction,
        location=character.location,
    )
    return pending


def selected_consequence_row(pending: PendingResolution) -> Consequence | None:
    """The saved ``Consequence`` a draw selected, or None for the unsaved fallback.

    A pool draw selects a ``WeightedConsequence``; this unwraps it. A level with no authored
    row selects a synthetic unsaved ``Consequence``, which has no row to store or show.
    """
    from actions.types import WeightedConsequence  # noqa: PLC0415

    chosen = pending.selected_consequence
    if isinstance(chosen, WeightedConsequence):
        chosen = chosen.consequence
    return None if chosen.pk is None else chosen


def select_consequence_from_result(
    character: ObjectDB,
    check_result: CheckResult,
    consequences: Sequence[Consequence | WeightedConsequence],
    *,
    harms_body: bool = False,
) -> PendingResolution:
    """Select the consequence a roll's success level lands on, from ``consequences``.

    The one place that groups rows by outcome tier and draws among them. A plain
    ``Consequence`` is wrapped as a ``WeightedConsequence``. The draw is by weight among the
    rows of the landed success level. The returned ``PendingResolution`` holds the check
    result carrying the resolved success level (the selected row's tier), the selected row,
    ``rows`` (every row as passed in) and ``hidden_ids``. A level with no rows keeps a
    synthetic unsaved ``Consequence``.

    A tier above Critical Success that has no rows of its own draws among the rows of the
    nearest lower success tier that has some (#5381, ``world.checks.outcome_tiers``). The
    check result keeps the tier the roll landed on: the roll was that good, and only its
    consequence is read from the lower tier.

    ``harms_body`` is for a draw that harms the body. A failure tier that ``consequences``
    holds no row for draws among the rows of the nearest milder failure tier (never a Partial
    Success), so a botch is never milder than a failure (#5664), and a botch whose own rows
    the caller took out reads the failure rows. The check result keeps the tier the roll
    landed on.

    When no row of the landed level is eligible, selection falls back to the nearest level
    with an eligible row, the better level on a tie.
    """
    from world.checks.services import get_rollmod  # noqa: PLC0415

    rows = tuple(_as_weighted(consequence) for consequence in consequences)
    hidden_ids = hidden_consequence_ids(rows)
    outcome = check_result.outcome
    by_tier = _rows_by_tier(rows) if outcome is not None else []
    # The tier whose rows this roll draws among: its own, or for a tier above Critical
    # Success with none, the nearest lower success tier's.
    read_tier = (
        tier_read_by(outcome, [tier for tier, _ in by_tier]) if outcome is not None else None
    )
    if harms_body and outcome is not None:
        read_tier = _never_milder_than_failure([tier for tier, _ in by_tier], outcome, read_tier)
    landed_rows = (
        next((tier_rows for tier, tier_rows in by_tier if tier == read_tier), [])
        if read_tier is not None
        else []
    )

    if not landed_rows:
        selected = Consequence(
            outcome_tier=outcome,
            label=str(outcome.name) if outcome else "Unknown",
            weight=1,
            character_loss=False,
        )
        return PendingResolution(
            check_result=check_result,
            selected_consequence=selected,
            rows=rows,
            hidden_ids=hidden_ids,
        )

    selected = filter_character_loss(character, select_weighted(landed_rows), landed_rows)
    if selected.character_loss and get_rollmod(character) > 0:
        eligible = [
            (tier, tier_rows)
            for tier, tier_rows in by_tier
            if any(not row.character_loss for row in tier_rows)
        ]
        if eligible:
            _, nearest_rows = min(
                eligible,
                key=lambda pair: (
                    abs(pair[0].success_level - check_result.success_level),
                    -pair[0].success_level,
                ),
            )
            selected = filter_character_loss(character, select_weighted(nearest_rows), nearest_rows)

    if selected.outcome_tier != read_tier:
        check_result = check_result.with_outcome(selected.outcome_tier)
    return PendingResolution(
        check_result=check_result,
        selected_consequence=selected,
        rows=rows,
        hidden_ids=hidden_ids,
    )


def _as_weighted(consequence: Consequence | WeightedConsequence) -> WeightedConsequence:
    """``consequence`` as a ``WeightedConsequence``; a row that already is one is kept."""
    from actions.types import WeightedConsequence  # noqa: PLC0415

    if isinstance(consequence, WeightedConsequence):
        return consequence
    return WeightedConsequence(
        consequence=consequence,
        weight=consequence.weight,
        character_loss=consequence.character_loss,
    )


def _never_milder_than_failure(
    tiers: Sequence[CheckOutcome], outcome: CheckOutcome, read_tier: CheckOutcome | None
) -> CheckOutcome | None:
    """A failure with no rows of its own reads the nearest milder failure, else ``read_tier``."""
    if outcome.success_level >= 0 or outcome in tiers:
        return read_tier
    return clamp_tier(tiers, outcome, partial_counts=False) or read_tier


def _rows_by_tier(
    rows: Sequence[WeightedConsequence],
) -> list[tuple[CheckOutcome, list[WeightedConsequence]]]:
    """``rows`` grouped by their outcome tier, each group in pool order."""
    groups: list[tuple[CheckOutcome, list[WeightedConsequence]]] = []
    for row in rows:
        for tier, tier_rows in groups:
            if tier == row.outcome_tier:
                tier_rows.append(row)
                break
        else:
            groups.append((row.outcome_tier, [row]))
    return groups


def deal_outcome_lethal_hit(
    consequence: Consequence,
    context: ResolutionContext,
    *,
    victim: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - whoever an outcome can kill
) -> None:
    """Deal the lethal hit of a drawn result ticked "Can kill" (#5664).

    Only a result with no damage effect of its own deals one, at ``context.hit_level`` or the
    roller's scene level. It lands on the roller, or on ``victim`` for a result nobody rolled.
    """
    from world.mechanics.effect_handlers import deal_lethal_hit  # noqa: PLC0415
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415

    if consequence.pk is None or not consequence.character_loss:
        return
    if any(e.effect_type == EffectType.DEAL_DAMAGE for e in consequence.effects.all()):
        return
    character = context.character
    level = context.hit_level
    if level is None:
        level = level_for_character_scene(character)
    victim = victim or character
    deal_lethal_hit(victim, level, source_character=context.cause_of_harm_to(victim))


def apply_resolution(
    pending: PendingResolution,
    context: ResolutionContext,
    *,
    deals_lethal_hit: bool = True,
    spare_roller: bool = False,
) -> list[AppliedEffect]:
    """Apply all effects from the selected consequence.

    Uses the ResolutionContext for target resolution and provenance.
    Returns empty list for unsaved (fallback) consequences.

    Unwraps WeightedConsequence to the underlying Consequence model
    when the selected_consequence comes from a pool-based resolution.

    A result ticked "Can kill" then deals its lethal hit (``deal_outcome_lethal_hit``).
    ``deals_lethal_hit=False`` is for a caller that already settles a death itself:
    Soulfray, the death check and a character who is bleeding out or abandoned.
    ``spare_roller=True`` is for a roll made for a character nobody is playing: no effect that
    lands on the roller is applied and no lethal hit is dealt (#5757).
    """
    from actions.types import WeightedConsequence  # noqa: PLC0415
    from world.mechanics.effect_handlers import apply_all_effects  # noqa: PLC0415

    consequence = pending.selected_consequence
    if isinstance(consequence, WeightedConsequence):
        consequence = consequence.consequence

    applied = apply_all_effects(consequence, context, spare_roller=spare_roller)
    if deals_lethal_hit and not spare_roller:
        deal_outcome_lethal_hit(consequence, context)
    return applied


def apply_pool_deterministically(
    *,
    pool: ConsequencePool,
    context: ResolutionContext,
    skip_effect_types: frozenset[str] = frozenset(),
) -> list[AppliedEffect]:
    """Run every Consequence in the pool (including inherited parent rows
    where not excluded). No weighted selection — deterministic application
    used by Story-beat outcome resolution. Returns the flattened list of
    applied effects for caller introspection / tests / audit.

    Walks parent pool first (in declaration order, skipping is_excluded rows
    from the child), then child pool entries. This mirrors how
    select_consequence handles inheritance.

    ``skip_effect_types``: forwarded to apply_all_effects() for every
    Consequence - effect types to leave unfired (see its docstring).
    """
    from world.mechanics.effect_handlers import apply_all_effects  # noqa: PLC0415

    consequences = resolve_pool_consequences(pool)
    applied: list[AppliedEffect] = []
    for c in consequences:
        applied.extend(apply_all_effects(c, context, skip_effect_types=skip_effect_types))
    return applied


def apply_pool_for_tier(
    *,
    pool: ConsequencePool,
    outcome_tier: CheckOutcome,
    context: ResolutionContext,
    skip_effect_types: frozenset[str] = frozenset(),
) -> list[AppliedEffect]:
    """Run only the Consequence rows in *pool* whose outcome_tier matches.

    Unlike apply_pool_deterministically (which fires every row unconditionally),
    this filters to Consequence.outcome_tier == outcome_tier before applying —
    used when the graded outcome is already known (battle resolution, mission
    route, decisive scene check) rather than rolled fresh via select_consequence().
    No weighted selection: every matching row fires, same deterministic-authorship
    semantics as apply_pool_deterministically, just tier-filtered first.

    ``skip_effect_types``: forwarded to apply_all_effects() for every matching row, as in
    apply_pool_deterministically (a beat that holds a stakes contract skips LEGEND_AWARD:
    the contract prices the deed, #4599).

    Returns the flattened list of applied effects for caller introspection/audit.
    """
    from world.mechanics.effect_handlers import apply_all_effects  # noqa: PLC0415

    consequences = resolve_pool_consequences(pool)
    matching = [c for c in consequences if c.outcome_tier_id == outcome_tier.pk]
    applied: list[AppliedEffect] = []
    for c in matching:
        applied.extend(apply_all_effects(c, context, skip_effect_types=skip_effect_types))
    return applied


def resolve_pool_consequences(pool: ConsequencePool) -> list[Consequence]:
    """Walk pool + parent, honoring is_excluded child entries. Returns the
    flat list of Consequence rows to fire (in declaration order: parent first).

    Public alias for beat resolution wiring and other callers that need to
    inspect the pool's full consequence list without firing effects.
    """
    # Ordered: without it Postgres may answer in any order, and the rows fire in this one.
    own_entries = list(pool.entries.select_related("consequence").order_by("pk"))
    if pool.parent_id is None:
        return [e.consequence for e in own_entries if not e.is_excluded]

    excluded_ids = {e.consequence_id for e in own_entries if e.is_excluded}
    parent_consequences = [
        e.consequence
        for e in pool.parent.entries.select_related("consequence").order_by("pk")
        if e.consequence_id not in excluded_ids
    ]
    own_included = [e.consequence for e in own_entries if not e.is_excluded]
    return parent_consequences + own_included


# Private alias preserved for backward compatibility.
_resolve_pool_consequences = resolve_pool_consequences


def clamp_tier_to_pool(pool: ConsequencePool, outcome_tier: CheckOutcome) -> CheckOutcome | None:
    """The authored tier a roll fires when the pool has no row at the exact tier (#3559).

    ``clamp_tier`` over the tiers of the pool's rows.
    """
    return clamp_tier(
        (consequence.outcome_tier for consequence in resolve_pool_consequences(pool)),
        outcome_tier,
    )


def clamp_tier(
    tiers: Iterable[CheckOutcome], outcome_tier: CheckOutcome, *, partial_counts: bool = True
) -> CheckOutcome | None:
    """The tier among ``tiers`` nearest ``outcome_tier`` on its own side, never past it.

    Same polarity as the roll (success_level > 0 is a success; <= 0 a failure),
    greatest absolute success level not exceeding the roll's. ``None`` when ``tiers``
    holds nothing on that side. An exact match returns itself. ``partial_counts`` False
    leaves success_level 0 out of the failure side.
    """
    rolled = outcome_tier.success_level
    is_success = rolled > 0
    best: CheckOutcome | None = None
    for tier in tiers:
        level = tier.success_level
        if (level > 0) != is_success or (level == 0 and not partial_counts):
            continue
        if abs(level) > abs(rolled):
            continue
        if best is None or abs(level) > abs(best.success_level):
            best = tier
    return best
