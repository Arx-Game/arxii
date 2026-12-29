"""The level seam: points, sized modifiers and lane values on one ladder of levels (#5424).

Every number that measures strength is a level. This module is the one place that moves
between the three currencies:

- ``points_to_level`` turns check points into a fractional level on the CHECK lane. The whole
  part is the highest level whose baseline is at or below the points, and the fraction is the
  progress toward the next baseline. Level 0 is 0 points, so below level 1 the level is
  fractional too, and negative points are a negative level that mirrors the positive one.
- ``level_share`` turns a sized modifier into a share of the holder's levels. A modifier's size
  is a step of a fraction of a level up the table from the modifier's own level, and the share
  is the levels those points span from the holder's level, so a low-level modifier is worth
  less to a higher-level holder, whose levels are wider.
- ``levels_to_points`` is the inverse: a check reads a level term as the points between the
  holder's level and the level the term reaches, walking the authored rows, so a term of two
  levels is worth more at level 3 than at level 1 and a penalty walks down the table.
- ``points_to_level_share`` is a flat number as a share of the levels it spans from the holder's
  level, so a resistance or a soak is worth a share of a level of toughness.
- ``value_at_level`` reads any lane's baseline at a fractional level, so a damage level of 3.5
  reads halfway between the level 3 and level 4 rows. Level 0 is 0, a level below 0 mirrors
  its positive twin, and a level past the top authored row raises. ``damage_range`` and
  ``healing_range`` read the minimum and maximum lanes at one level.

The readers sit on ``modifier_values`` (``load_baselines`` and ``load_value_table``), so a
table is loaded once and read again after a write to it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math

from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_values import (
    BaselineTable,
    load_baselines,
    load_value_table,
    strength_table,
)
from world.checks.types import round_half_up


@dataclass(frozen=True)
class LevelTerm:
    """One part of a level total: what it is called, how many levels it adds, and its source.

    ``levels`` is signed: a penalty is a negative term. ``source_kind`` is the string value of
    a ``ModifierSourceKind`` (a pull, a covenant bonus, a condition), so a breakdown can name
    where each part came from.
    """

    label: str
    levels: Decimal
    source_kind: str


def points_to_level(points: int) -> Decimal:
    """The fractional level on the CHECK lane that ``points`` reaches.

    The whole part is the highest level whose baseline is at or below ``points``. The fraction
    is the progress toward the next baseline, over that level's width. Level 0 is 0 points, so
    points below level 1's baseline are a fraction of the first step. Negative points give
    ``-points_to_level(-points)``. Raises ``ModifierConfigError`` when the lane has no baseline
    rows, or when ``points`` lie past the top authored baseline.
    """
    table = load_baselines(ModifierLane.CHECK)
    return _level_at_points(table, Decimal(points))


def points_to_rank(points: int) -> Decimal:
    """The fractional rank a character's or an enemy's whole total reaches (#6080).

    ``points_to_level`` against each level's strength, its baseline plus its tier bonus, so a
    total that already holds a tier bonus never counts it twice. Points that hold none, such as
    a capability's, are read with ``points_to_level``. Raises ``ModifierConfigError`` as it does.
    """
    return _level_at_points(strength_table(), Decimal(points))


def level_share(size: int, *, modifier_level: int, holder_level: int) -> Decimal:
    """A modifier's share of the holder's levels, on the CHECK lane.

    The modifier is worth the points of a step up the table from ``modifier_level`` by the
    size's fraction (the same step ``ValueTable.value`` reads, unrounded). The share is how
    many levels those points span from ``holder_level``, walking the rows, so it is the exact
    inverse of ``levels_to_points``. The fall-off rule: a level 1 modifier is worth less to a
    level 10 holder than a level 10 modifier is, because the holder's levels are wider. A
    modifier of a higher level than its holder is worth more than its fraction, and nothing
    raises. Raises ``ModifierConfigError`` when ``size`` has no CHECK-lane fraction row or the
    walk needs a row the lane does not have, or the points lie past the top authored baseline.
    """
    fraction = load_value_table(ModifierLane.CHECK).fractions.get(size)
    if fraction is None:
        msg = f"The check lane has no size fraction row for size {size}."
        raise ModifierConfigError(msg)
    table = load_baselines(ModifierLane.CHECK)
    points = baseline_at_level(table, Decimal(modifier_level) + fraction) - Decimal(
        table.baseline(modifier_level)
    )
    holder = Decimal(table.baseline(holder_level))
    return _level_at_points(table, holder + points) - Decimal(holder_level)


def levels_to_points(levels: Decimal, *, holder_level: int) -> int:
    """``levels`` read as check points from the holder's level, rounded half up.

    ``value_at_level(holder_level + levels) - baseline(holder_level)`` on the CHECK lane: the
    points between where the holder stands and where the term reaches, walking the authored
    rows. A check uses it to add a level term to a roll. A negative term walks down and may
    cross level 0 into the mirror. Raises ``ModifierConfigError`` when the walk needs a row the
    lane does not have.
    """
    table = load_baselines(ModifierLane.CHECK)
    reached = baseline_at_level(table, Decimal(holder_level) + levels)
    return round_half_up(reached - Decimal(table.baseline(holder_level)))


def points_to_level_share(points: int, *, holder_level: int) -> Decimal:
    """``points`` as a signed share of the levels they span from the holder's level, unrounded.

    ``points_to_level(baseline(holder_level) + points) - holder_level`` on the CHECK lane: the
    inverse of ``levels_to_points`` without its rounding. This is the one place a flat number (a
    resistance, a soak, a pull's points, a burn's strain units) becomes a share of a level. A
    negative number is a negative share. Raises ``ModifierConfigError`` when the walk needs a
    row the lane does not have.
    """
    table = load_baselines(ModifierLane.CHECK)
    return points_to_level(table.baseline(holder_level) + points) - Decimal(holder_level)


def value_at_level(level: Decimal, lane: str) -> Decimal:
    """``lane``'s baseline at a fractional ``level``.

    The baseline at the whole part of ``level``, plus the fractional part times the step to
    the next row. Level 0 is 0, so level 0.5 reads half of level 1's baseline. A level below 0
    is ``-value_at_level(-level, lane)``. At an integer level that has a row, the result is that
    row's baseline. Raises ``ModifierConfigError`` when the lane has no rows, or when ``level``
    is past the top authored row.
    """
    return baseline_at_level(load_baselines(lane), level)


def baseline_at_level(table: BaselineTable, level: Decimal) -> Decimal:
    """``table``'s baseline at a fractional ``level``, walking its rows.

    The one walk behind ``value_at_level`` and a penalty's size (``ValueTable.signed_value``).
    Raises ``ModifierConfigError`` when ``table`` has no rows, or when ``level`` is past the top
    authored row (the top row itself reads, a step above it does not).
    """
    if not table.levels:
        msg = f"The {table.lane} lane has no level baseline rows."
        raise ModifierConfigError(msg)
    if level < 0:
        return -baseline_at_level(table, -level)
    whole = math.floor(level)
    fraction = level - whole
    baseline = Decimal(table.baseline(whole))
    if fraction == 0:
        return baseline
    return baseline + fraction * Decimal(table.width(whole))


def damage_range(level: Decimal) -> tuple[int, int]:
    """The (minimum, maximum) damage at a fractional damage ``level``, rounded half up."""
    return (
        round_half_up(value_at_level(level, ModifierLane.DAMAGE_MIN)),
        round_half_up(value_at_level(level, ModifierLane.DAMAGE_MAX)),
    )


def healing_range(level: Decimal) -> tuple[int, int]:
    """The (minimum, maximum) healing at a fractional healing ``level``, rounded half up."""
    return (
        round_half_up(value_at_level(level, ModifierLane.HEALING_MIN)),
        round_half_up(value_at_level(level, ModifierLane.HEALING_MAX)),
    )


def _level_at_points(table: BaselineTable, points: Decimal) -> Decimal:
    """The fractional level ``points`` reach on ``table``: the walk behind ``points_to_level``.

    Negative points mirror. Points between 0 and level 1's baseline are a fraction of the first
    step. Raises ``ModifierConfigError`` when ``table`` has no rows or ``points`` are past its
    top baseline.
    """
    if not table.levels:
        msg = "The check lane has no level baseline rows to turn points into a level."
        raise ModifierConfigError(msg)
    if points < 0:
        return -_level_at_points(table, -points)
    index = _highest_row_at_or_below(table.baselines, points)
    if index < 0:
        return points / Decimal(table.width(0))
    level = table.levels[index]
    progress = points - table.baselines[index]
    if progress == 0:
        return Decimal(level)
    return Decimal(level) + progress / Decimal(table.width(level))


def _highest_row_at_or_below(baselines: tuple[int, ...], points: Decimal) -> int:
    """The index of the last baseline that is at or below ``points``, or -1 when none is."""
    low, high = 0, len(baselines)
    while low < high:
        middle = (low + high) // 2
        if baselines[middle] <= points:
            low = middle + 1
        else:
            high = middle
    return low - 1
