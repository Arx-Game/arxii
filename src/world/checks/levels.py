"""The level seam: points, sized modifiers and lane values on one ladder of levels (#5424).

Every number that measures strength is a level. This module is the one place that moves
between the three currencies:

- ``points_to_level`` turns check points into a fractional level on the CHECK lane. The whole
  part is the highest level whose baseline is at or below the points, and the fraction is the
  progress toward the next baseline.
- ``level_share`` turns a sized modifier into a share of a level. A modifier's size is a
  fraction of one level's width at the modifier's own level, so a low-level modifier is worth
  less to a higher-level holder, whose level is wider.
- ``levels_to_points`` is the inverse: a check reads a level term as points at the holder's
  level width.
- ``points_to_level_share`` is a flat number as a share of one level at the holder's width, so a
  resistance or a soak is worth a share of a level of toughness.
- ``value_at_level`` reads any lane's baseline at a fractional level, so a damage level of 3.5
  reads halfway between the level 3 and level 4 rows. ``damage_range`` and ``healing_range``
  read the minimum and maximum lanes at one level.

The readers sit on ``modifier_values`` (``load_baselines`` and ``load_value_table``), so a
table is loaded once and read again after a write to it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math

from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_values import load_baselines, load_value_table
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
    is the progress toward the next baseline, over that level's width. Points below level 1's
    baseline give 0. Raises ``ModifierConfigError`` when the lane has no baseline rows.
    """
    table = load_baselines(ModifierLane.CHECK)
    if not table.levels:
        msg = "The check lane has no level baseline rows to turn points into a level."
        raise ModifierConfigError(msg)
    index = _highest_row_at_or_below(table.baselines, points)
    if index < 0:
        return Decimal(0)
    level = table.levels[index]
    progress = Decimal(points - table.baselines[index])
    return Decimal(level) + progress / Decimal(table.width(level))


def level_share(size: int, *, modifier_level: int, holder_level: int) -> Decimal:
    """A modifier's share of one level for a holder, on the CHECK lane.

    ``fraction(size) x width(modifier_level) / width(holder_level)``. The fall-off rule: a
    level 1 modifier is worth less to a level 10 holder than a level 10 modifier is, because
    the holder's level is wider. A modifier of a higher level than its holder is worth more
    than its fraction, and nothing raises. Raises ``ModifierConfigError`` when ``size`` has no
    CHECK-lane fraction row or either width cannot be read.
    """
    fraction = load_value_table(ModifierLane.CHECK).fractions.get(size)
    if fraction is None:
        msg = f"The check lane has no size fraction row for size {size}."
        raise ModifierConfigError(msg)
    table = load_baselines(ModifierLane.CHECK)
    return fraction * Decimal(table.width(modifier_level)) / Decimal(table.width(holder_level))


def levels_to_points(levels: Decimal, *, holder_level: int) -> int:
    """``levels`` read as check points at the holder's level width, rounded half up.

    ``levels x width(holder_level)`` on the CHECK lane. A check uses it to add a level term to
    a roll. Raises ``ModifierConfigError`` when the holder's level has no width.
    """
    width = load_baselines(ModifierLane.CHECK).width(holder_level)
    return round_half_up(levels * Decimal(width))


def points_to_level_share(points: int, *, holder_level: int) -> Decimal:
    """``points`` as a signed share of one level at the holder's level width, unrounded.

    ``points / width(holder_level)`` on the CHECK lane: the inverse of ``levels_to_points``
    without its rounding. This is the one place a flat number (a resistance, a soak, a pull's
    points, a burn's strain units) becomes a share of a level. A negative number is a negative
    share. Raises ``ModifierConfigError`` when the holder's level has no width.
    """
    width = load_baselines(ModifierLane.CHECK).width(holder_level)
    return Decimal(points) / Decimal(width)


def value_at_level(level: Decimal, lane: str) -> Decimal:
    """``lane``'s baseline at a fractional ``level``.

    The baseline at the whole part of ``level``, plus the fractional part times the step to
    the next row. Below level 1 it reads level 1. Above the top row it extends by the top
    row's width, so a lane keeps growing past its last authored level. At an integer level
    that has a row, the result is that row's baseline. Raises ``ModifierConfigError`` when the
    lane has no row at or below level 1.
    """
    table = load_baselines(lane)
    if not table.levels:
        msg = f"The {lane} lane has no level baseline rows."
        raise ModifierConfigError(msg)
    if level < 1:
        return Decimal(table.baseline(1))
    whole = math.floor(level)
    fraction = level - whole
    top = table.levels[-1]
    if whole >= top:
        step = Decimal(table.width(top))
        return Decimal(table.baseline(top)) + (Decimal(whole - top) + fraction) * step
    return Decimal(table.baseline(whole)) + fraction * Decimal(table.width(whole))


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


def _highest_row_at_or_below(baselines: tuple[int, ...], points: int) -> int:
    """The index of the last baseline that is at or below ``points``, or -1 when none is."""
    low, high = 0, len(baselines)
    while low < high:
        middle = (low + high) // 2
        if baselines[middle] <= points:
            low = middle + 1
        else:
            high = middle
    return low - 1
