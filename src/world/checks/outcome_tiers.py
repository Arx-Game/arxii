"""The tiers above Critical Success: the lift that reaches them and the rule for reading
a table that has no row for them (#5381 rulings 36 and 37).

A roll's result is a ``CheckOutcome`` tier. The seeded charts roll five (Critical Failure
to Critical Success, ``CANONICAL_OUTCOME_LEVELS``). Two more sit above Critical Success
(``LIFTED_OUTCOME_LEVELS``), reached when a reverie lifts a result one tier or on a chart
staff write rows for.

Many tables hold one row for each tier (an award, a share, a pool's consequences). None of
them was written with the two new tiers in mind, so one rule covers them all:

    A tier above Critical Success that has no row of its own reads the nearest LOWER
    success tier that has one.

It never reads a higher tier and never crosses to a failure or a Partial Success. A tier
at or below Critical Success reads its own row or nothing, exactly as before the rule: a
table that leaves Critical Success out on purpose still gives a Critical Success nothing.

Four helpers apply it. ``nearest_tier_row`` reads a table. ``tier_read_by`` picks the
tier among those an in-memory set of rows holds, and ``level_read_by`` does the same for
a table keyed on the bare ``success_level``. ``tiers_needing_a_row`` is the set of tiers a
"this table covers every result" check asks about: the tiers the rule does not cover.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.db.models import Exists, OuterRef, Q

from world.traits.constants import (
    CANONICAL_OUTCOME_LEVELS,
    LIFTED_OUTCOME_LEVELS,
    TOP_OUTCOME_LEVEL,
)
from world.traits.models import CheckOutcome, ResultChartOutcome

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet

#: The highest tier the rule leaves alone: Critical Success. A tier above it may read a
#: lower tier's row; a tier at or below it reads its own.
TOP_ROLLED_OUTCOME_LEVEL = max(CANONICAL_OUTCOME_LEVELS.values())

#: The seven named tiers by level, casefolded: the ladder a lift climbs.
_LADDER_NAME_BY_LEVEL: dict[int, str] = {
    level: name.casefold()
    for name, level in (*CANONICAL_OUTCOME_LEVELS.items(), *LIFTED_OUTCOME_LEVELS.items())
}


def lifted_outcome(outcome: CheckOutcome | None, lift: int) -> CheckOutcome | None:
    """``outcome`` moved up ``lift`` tiers, stopping at the top tier (#5381 ruling 36).

    One tier up is the lowest ``success_level`` above the outcome's own that any
    ``CheckOutcome`` row holds. Where several rows share that level (a database may hold
    other systems' rows, such as a clash's), the named tier of the ladder is taken, else
    the first by name. Nothing above Inhumanly Successful (``TOP_OUTCOME_LEVEL``) is ever
    reached, so a result already at the top stays there, and so does a result with no
    row above it. The lift reads the whole tier table, never the roll's chart: no seeded
    chart holds the two tiers above Critical Success.

    ``lift`` of 0 or less, or no outcome, returns ``outcome`` untouched with no query.
    """
    if outcome is None or lift <= 0:
        return outcome
    for _ in range(lift):
        higher = _next_tier_above(outcome)
        if higher is None:
            break
        outcome = higher
    return outcome


def _next_tier_above(outcome: CheckOutcome) -> CheckOutcome | None:
    """The tier one step above ``outcome``, or None at the top."""
    above = list(
        CheckOutcome.objects.filter(
            success_level__gt=outcome.success_level, success_level__lte=TOP_OUTCOME_LEVEL
        ).order_by("success_level", "name")
    )
    if not above:
        return None
    level = above[0].success_level
    at_level = [row for row in above if row.success_level == level]
    ladder_name = _LADDER_NAME_BY_LEVEL.get(level)
    return next((row for row in at_level if row.name.casefold() == ladder_name), at_level[0])


def reads_a_lower_tier(outcome: CheckOutcome) -> bool:
    """Whether ``outcome`` is a tier the rule covers: one above Critical Success."""
    return outcome.success_level > TOP_ROLLED_OUTCOME_LEVEL


def level_read_by(success_level: int, levels: Iterable[int]) -> int | None:
    """The success level whose row ``success_level`` reads, among the ``levels`` that have
    rows: the rule for a table keyed on the bare number.

    ``success_level`` itself when it is among them. Otherwise, for a level above Critical
    Success, the highest level above 0 below it; None when there is none. A level at or
    below Critical Success that is not among them reads nothing.
    """
    held = set(levels)
    if success_level in held:
        return success_level
    if success_level <= TOP_ROLLED_OUTCOME_LEVEL:
        return None
    return max((level for level in held if 0 < level < success_level), default=None)


def tier_read_by(
    outcome: CheckOutcome, tiers: Iterable[CheckOutcome | None]
) -> CheckOutcome | None:
    """The tier whose rows ``outcome`` reads, among the ``tiers`` that have rows.

    ``outcome`` itself when it is among them. Otherwise, for a tier above Critical
    Success, the highest success tier (``success_level`` above 0) below it; None when
    there is none. A tier at or below Critical Success that is not among them reads
    nothing.
    """
    held = [tier for tier in tiers if tier is not None]
    if outcome in held:
        return outcome
    if not reads_a_lower_tier(outcome):
        return None
    lower = [tier for tier in held if 0 < tier.success_level < outcome.success_level]
    return max(lower, key=lambda tier: tier.success_level, default=None)


def nearest_tier_row[M: Model](
    rows: QuerySet[M], outcome: CheckOutcome, *, tier_field: str = "outcome_tier"
) -> M | None:
    """The row of ``rows`` that ``outcome`` reads, or None.

    ``rows`` is a queryset over a table with one row for each tier, already narrowed to
    the rows that could apply (one config, one kind); ``tier_field`` names its foreign
    key to ``CheckOutcome``. The tier's own row when there is one, found with the same
    single query an exact lookup makes. Only a tier above Critical Success goes on to
    read the nearest lower success tier's row.
    """
    row = rows.filter(**{tier_field: outcome}).first()
    if row is not None or not reads_a_lower_tier(outcome):
        return row
    return (
        rows.filter(
            **{
                f"{tier_field}__success_level__gt": 0,
                f"{tier_field}__success_level__lt": outcome.success_level,
            }
        )
        .order_by(f"-{tier_field}__success_level", "pk")
        .first()
    )


def tiers_needing_a_row() -> QuerySet[CheckOutcome]:
    """Every tier a table keyed on a tier must hold a row for: those a roll can land on, up to
    Critical Success.

    A check that a table "covers every result" asks about these. A roll lands on the five
    named tiers and on any tier a chart lists. Another row in the table is a result nothing
    rolls, such as a volatile object's "Detonation" (#5660). A tier above Critical Success
    is left out too, because it reads a lower tier's row when it has none of its own.
    """
    on_a_chart = ResultChartOutcome.objects.filter(outcome=OuterRef("pk"))
    return CheckOutcome.objects.filter(
        Q(name__in=CANONICAL_OUTCOME_LEVELS) | Exists(on_a_chart),
        success_level__lte=TOP_ROLLED_OUTCOME_LEVEL,
    )
