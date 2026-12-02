"""Generic consequence resolution pipeline.

Decoupled from challenges — any system can map check results to
weighted consequences using select_consequence() + apply_resolution().
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from world.checks.models import Consequence
from world.checks.outcome_utils import filter_character_loss, select_weighted
from world.checks.services import perform_check
from world.checks.theater import maybe_emit_resolution_theater
from world.checks.types import PendingResolution
from world.mechanics.types import AppliedEffect

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from actions.types import WeightedConsequence
    from world.checks.models import CheckType, Consequence
    from world.checks.types import CheckResult, ExtraTraitTerm, ResolutionContext
    from world.traits.models import CheckOutcome


def select_consequence(  # noqa: PLR0913 - keyword-only extra_traits mirrors perform_check
    character: ObjectDB,
    check_type: CheckType,
    target_difficulty: int,
    consequences: list[Consequence],
    extra_modifiers: int = 0,
    *,
    extra_traits: Sequence[ExtraTraitTerm] = (),
) -> PendingResolution:
    """Perform a check and select a consequence from the pool.

    Does NOT apply any effects. Returns an intermediate result that can be
    inspected, modified (future: rerolled), or applied.

    The caller assembles the consequence list — this function does not know
    about challenge templates, approaches, or any domain-specific structure.
    It always applies character loss filtering. ``extra_traits`` adds skill terms to the
    roll (#4450).
    """
    check_result = perform_check(
        character, check_type, target_difficulty, extra_modifiers, extra_traits=extra_traits
    )

    outcome = check_result.outcome
    tier_consequences = [c for c in consequences if c.outcome_tier == outcome]

    if tier_consequences:
        selected = select_weighted(tier_consequences)
        selected = filter_character_loss(character, selected, tier_consequences)
        # #924 — dramatic pools fire the roulette reveal on the roller's client.
        # Title is data-driven (check type, else the tier's authored name) —
        # check_type may be None in mocked/test resolution contexts.
        if check_type is not None:
            title = check_type.name
        else:
            title = tier_consequences[0].outcome_tier.name
        maybe_emit_resolution_theater(
            character=character,
            title=title,
            consequences=tier_consequences,
            selected=selected,
        )
    else:
        selected = Consequence(
            outcome_tier=outcome,
            label=str(outcome.name) if outcome else "Unknown",
            weight=1,
            character_loss=False,
        )

    return PendingResolution(
        check_result=check_result,
        selected_consequence=selected,
    )


def select_consequence_from_result(
    character: ObjectDB,
    check_result: CheckResult,
    consequences: list[WeightedConsequence],
) -> PendingResolution:
    """Select a consequence using an existing check result.

    Same tier filtering, weighted selection, and character loss filtering
    as select_consequence(), but skips perform_check() — reuses the
    provided result. Used for context pools that share the main action's roll.

    WeightedConsequence exposes .weight, .character_loss, .outcome_tier
    attributes so select_weighted() and filter_character_loss() work via
    duck-typed getattr().
    """
    from world.checks.models import Consequence as ConsequenceModel  # noqa: PLC0415

    outcome = check_result.outcome
    tier_consequences = [c for c in consequences if c.outcome_tier == outcome]

    if tier_consequences:
        selected = select_weighted(tier_consequences)
        selected = filter_character_loss(character, selected, tier_consequences)
        # #924 deliberately NOT wired here: these are duck-typed
        # WeightedConsequence rows (no .label/.theater contract) sharing the
        # main action's roll — the main roll's pool carries the theater.
    else:
        selected = ConsequenceModel(
            outcome_tier=outcome,
            label=str(outcome.name) if outcome else "Unknown",
            weight=1,
            character_loss=False,
        )

    return PendingResolution(
        check_result=check_result,
        selected_consequence=selected,
    )


def apply_resolution(
    pending: PendingResolution,
    context: ResolutionContext,
) -> list[AppliedEffect]:
    """Apply all effects from the selected consequence.

    Uses the ResolutionContext for target resolution and provenance.
    Returns empty list for unsaved (fallback) consequences.

    Unwraps WeightedConsequence to the underlying Consequence model
    when the selected_consequence comes from a pool-based resolution.
    """
    from actions.types import WeightedConsequence  # noqa: PLC0415
    from world.mechanics.effect_handlers import apply_all_effects  # noqa: PLC0415

    consequence = pending.selected_consequence
    if isinstance(consequence, WeightedConsequence):
        consequence = consequence.consequence

    return apply_all_effects(consequence, context)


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


def consequences_for_tier(pool: ConsequencePool, outcome_tier: CheckOutcome) -> list[Consequence]:
    """The Consequence rows in *pool* (parent included) authored at exactly *outcome_tier*."""
    return [c for c in resolve_pool_consequences(pool) if c.outcome_tier_id == outcome_tier.pk]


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

    ``skip_effect_types``: forwarded to apply_all_effects() for every matching
    Consequence, as apply_pool_deterministically does.

    Returns the flattened list of applied effects for caller introspection/audit.
    """
    from world.mechanics.effect_handlers import apply_all_effects  # noqa: PLC0415

    applied: list[AppliedEffect] = []
    for c in consequences_for_tier(pool, outcome_tier):
        applied.extend(apply_all_effects(c, context, skip_effect_types=skip_effect_types))
    return applied


def resolve_pool_consequences(pool: ConsequencePool) -> list[Consequence]:
    """Walk pool + parent, honoring is_excluded child entries. Returns the
    flat list of Consequence rows to fire (in declaration order: parent first).

    Public alias for beat resolution wiring and other callers that need to
    inspect the pool's full consequence list without firing effects.
    """
    own_entries = list(pool.entries.select_related("consequence"))
    if pool.parent_id is None:
        return [e.consequence for e in own_entries if not e.is_excluded]

    excluded_ids = {e.consequence_id for e in own_entries if e.is_excluded}
    parent_consequences = [
        e.consequence
        for e in pool.parent.entries.select_related("consequence")
        if e.consequence_id not in excluded_ids
    ]
    own_included = [e.consequence for e in own_entries if not e.is_excluded]
    return parent_consequences + own_included


# Private alias preserved for backward compatibility.
_resolve_pool_consequences = resolve_pool_consequences


def clamp_tier_to_pool(pool: ConsequencePool, outcome_tier: CheckOutcome) -> CheckOutcome | None:
    """The authored tier a roll fires when the pool has no row at the exact tier (#3559).

    Same polarity as the roll (success_level > 0 is a success; <= 0 a failure),
    greatest absolute success level not exceeding the roll's. ``None`` when the
    pool authors nothing on that side. An exact match returns itself.
    """
    rolled = outcome_tier.success_level
    is_success = rolled > 0
    best: CheckOutcome | None = None
    for consequence in resolve_pool_consequences(pool):
        tier = consequence.outcome_tier
        level = tier.success_level
        if (level > 0) != is_success:
            continue
        if abs(level) > abs(rolled):
            continue
        if best is None or abs(level) > abs(best.success_level):
            best = tier
    return best
