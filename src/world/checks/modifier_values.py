"""Read modifier values, level baselines and tapers (#4551, #4594, #5093).

Pure readers over ``ModifierSizeFraction``, ``ModifierValue``, ``ModifierLevelBaseline``,
``LevelTier`` and ``ModifierTaper``. Each reads a lane's rows through
``core.table_cache``: loaded once per process and again after a write to that table.

A modifier's value is derived: a step of its size's fraction of a level, walked up the
baseline table from the level it was applied at (a penalty walks down). A ``ModifierValue``
row at exactly that level and size overrides the derived number.

The baselines are the check ladder and the unit of every bonus (#5093): rank N starts at
level N's baseline plus its tier bonus (#6080), and ``level_width`` is one level's worth of points.
The baseline rows are dense (one per level) and read exactly: a level with no row raises, and
nothing fills it in. Level 0 is 0 points, and a level below 0 mirrors its positive twin.

A ``LevelTier`` row adds a jump of ``bonus_points`` to every level from its start level up
(``tier_bonus``). It is added in full wherever a level's strength is read, and it does not
change ``level_width``. Below level 0 a tier bonus is negated, like the baseline.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from decimal import Decimal

from core.table_cache import cached_table_rows
from world.checks.constants import LANES_READ_FROM_LEVEL_ZERO, ModifierLane, step_up
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_models import (
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
    ModifierTaper,
    ModifierValue,
)
from world.checks.types import TaperRule, round_half_up
from world.traits.models import CheckRank


@dataclass(frozen=True)
class BaselineTable:
    """One lane's level baselines, loaded once: ``baseline`` and ``width`` read it in memory."""

    lane: str = ModifierLane.CHECK
    levels: tuple[int, ...] = ()
    baselines: tuple[int, ...] = ()

    def baseline(self, level: int) -> int:
        """The typical total at ``level``, read from the row authored at exactly that level.

        Level 0 is 0 points by definition, except on a lane staff author from level 0
        (``LANES_READ_FROM_LEVEL_ZERO``: a thread starts at level 0 and earns perk points
        there), which reads its row at 0. A level below 0 mirrors its positive twin: level
        ``-n`` is ``-baseline(n)``. Raises ``ModifierConfigError`` when a level that is read
        from a row has none of its own; nothing fills it in.
        """
        if level == 0 and self.lane not in LANES_READ_FROM_LEVEL_ZERO:
            return 0
        if level < 0:
            return -self.baseline(-level)
        index = bisect_left(self.levels, level)
        if index == len(self.levels) or self.levels[index] != level:
            msg = f"The {self.lane} lane has no level baseline row at level {level}."
            raise ModifierConfigError(msg)
        return self.baselines[index]

    def width(self, level: int) -> int:
        """One level's width at ``level``: the next level's baseline minus this one's.

        The width at ``-n`` equals the width at ``n``: the step read below zero is the one
        leading away from zero. The top authored level has no width, because the step up from
        it needs the next row; so does a level whose own row is missing. Raises
        ``ModifierConfigError`` in both cases.
        """
        if level < 0:
            return self.width(-level)
        return self.baseline(level + 1) - self.baseline(level)


@dataclass(frozen=True)
class TierTable:
    """The level tiers, loaded once: ``bonus(level)`` reads it in memory (#5093).

    ``starts`` holds each tier's start level, lowest first, and ``totals`` the running sum
    of ``bonus_points`` up to and including that tier.
    """

    starts: tuple[int, ...] = ()
    totals: tuple[int, ...] = ()

    def bonus(self, level: int) -> int:
        """The sum of ``bonus_points`` over every tier starting at or below ``level``.

        0 when no tier starts at or below ``level`` (and so on a database with no tiers). A
        level below 0 mirrors its positive twin: ``bonus(-n) == -bonus(n)``.
        """
        if level < 0:
            return -self.bonus(-level)
        index = bisect_right(self.starts, level)
        return self.totals[index - 1] if index else 0


@dataclass(frozen=True)
class ValueTable:
    """One lane's modifier values, loaded once: ``value(level, size)`` reads it in memory.

    ``overrides`` maps an exact (level, size) to its authored value; ``fractions`` maps a
    size to its share of one level's width; ``baselines`` supplies the width.
    """

    overrides: dict[tuple[int, int], int] = field(default_factory=dict)
    fractions: dict[int, Decimal] = field(default_factory=dict)
    baselines: BaselineTable = field(default_factory=BaselineTable)

    def value(self, level: int, size: int) -> int | None:
        """The modifier's magnitude at ``level`` and ``size``, or None when none is defined.

        The override row at exactly this level and size wins. Otherwise the size's
        fraction is a step up the table from ``level``: the baseline ``fraction`` of a level
        above, minus the baseline at ``level``, rounded half up, never below 1 while the
        fraction is nonzero. A fraction of 1 or less is the fraction times one level's width;
        a fraction above 1 keeps walking the rows and stays on the curve. None when the size
        has no fraction and no override. Raises ``ModifierConfigError`` when the walk needs a
        baseline row the lane does not have.
        """
        override = self.overrides.get((level, size))
        if override is not None:
            return override
        fraction = self.fractions.get(size)
        if fraction is None:
            return None
        from world.checks.levels import baseline_at_level  # noqa: PLC0415 - levels imports us

        rise = baseline_at_level(self.baselines, Decimal(level) + fraction) - Decimal(
            self.baselines.baseline(level)
        )
        magnitude = round_half_up(rise)
        return max(1, magnitude) if fraction > 0 else magnitude

    def signed_value(self, authored_value: int, level: int | None, size: int | None) -> int | None:
        """The table's number for a sized modifier, signed like its authored row, or None.

        A bonus is ``value`` at ``level`` and ``size``: the baseline the size's fraction of a
        level above ``level``, minus the baseline at ``level``. A penalty walks the table down
        instead: the baseline at ``level`` minus the baseline ``fraction`` of a level lower,
        which may cross level 0 into the mirror. An override row at the exact level and size
        gives either sign its magnitude. A penalty never rounds to 0 while the fraction is
        nonzero. None (keep the flat authored value) when the source has no level or no size,
        its authored value is 0, or no override or fraction covers the pair. Shared by every
        sized source on a lane: technique buffs (#4594) and worn items (#4628). Raises
        ``ModifierConfigError`` when the walk needs a baseline row the lane does not have.
        """
        if level is None or size is None or authored_value == 0:
            return None
        if authored_value > 0 or (level, size) in self.overrides:
            magnitude = self.value(level, size)
            if magnitude is None:
                return None
            return magnitude if authored_value > 0 else -magnitude
        fraction = self.fractions.get(size)
        if fraction is None:
            return None
        from world.checks.levels import baseline_at_level  # noqa: PLC0415 - levels imports us

        drop = Decimal(self.baselines.baseline(level)) - baseline_at_level(
            self.baselines, Decimal(level) - fraction
        )
        magnitude = round_half_up(drop)
        return -max(1, magnitude) if fraction > 0 else -magnitude

    def vow_step(self, authored_value: int, level: int, size: int, tenths: int) -> int:
        """A vow's size step on a ``size`` modifier at the vow thread's ``level`` (#4747).

        The modifier moves ``tenths`` tenths of the way from its size's fraction to the next
        size's, and the step is the points that move spans on the walked table: the baseline at
        ``level`` plus the stepped fraction, minus the baseline at ``level`` plus the size's own
        fraction. Rounded half up and signed like the authored value, so a debuff's step is a
        further penalty. Read from the fractions and the baseline rows alone, so an override row
        never changes it. 0 when either size has no fraction, the size is the top anchor, or the
        authored value is 0. Raises ``ModifierConfigError`` when the walk needs a baseline row
        the lane does not have.
        """
        next_size = step_up(size)
        stepped = self.fractions.get(next_size) if next_size is not None else None
        base = self.fractions.get(size)
        if stepped is None or base is None or authored_value == 0:
            return 0
        from world.checks.levels import baseline_at_level  # noqa: PLC0415 - levels imports us

        reached = base + (stepped - base) * Decimal(tenths) / Decimal(10)
        rise = baseline_at_level(self.baselines, Decimal(level) + reached) - baseline_at_level(
            self.baselines, Decimal(level) + base
        )
        step = round_half_up(rise)
        return step if authored_value > 0 else -step


def load_value_table(lane: str = ModifierLane.CHECK) -> ValueTable:
    """``lane``'s overrides, size fractions and level baselines (each cached until written)."""
    overrides = {
        (level, size): value
        for size, level, value in cached_table_rows(
            ModifierValue,
            lane,
            lambda: ModifierValue.objects.filter(lane=lane).values_list("size", "level", "value"),
        )
    }
    fractions = dict(
        cached_table_rows(
            ModifierSizeFraction,
            lane,
            lambda: ModifierSizeFraction.objects.filter(lane=lane).values_list("size", "fraction"),
        )
    )
    return ValueTable(overrides=overrides, fractions=fractions, baselines=load_baselines(lane))


def load_taper_rules(lane: str = ModifierLane.CHECK) -> dict[str, TaperRule]:
    """``lane``'s taper rules by source kind, cached until written. Empty means no taper."""
    rows = cached_table_rows(
        ModifierTaper,
        lane,
        lambda: ModifierTaper.objects.filter(lane=lane).values_list(
            "source_kind", "ratio", "floor"
        ),
    )
    return {kind: TaperRule(ratio=ratio, floor=floor) for kind, ratio, floor in rows}


def load_baselines(lane: str = ModifierLane.CHECK) -> BaselineTable:
    """``lane``'s ``ModifierLevelBaseline`` rows, cached until written."""
    rows = cached_table_rows(
        ModifierLevelBaseline,
        lane,
        lambda: (
            ModifierLevelBaseline.objects.filter(lane=lane)
            .order_by("level")
            .values_list("level", "baseline")
        ),
    )
    return BaselineTable(
        lane=lane,
        levels=tuple(level for level, _ in rows),
        baselines=tuple(baseline for _, baseline in rows),
    )


def load_tier_table() -> TierTable:
    """Every ``LevelTier`` row, cached until written."""
    rows = cached_table_rows(
        LevelTier,
        "ordered-tiers",
        lambda: LevelTier.objects.order_by("start_level").values_list(
            "start_level", "bonus_points"
        ),
    )
    starts: list[int] = []
    totals: list[int] = []
    running = 0
    for start_level, bonus_points in rows:
        running += bonus_points
        starts.append(start_level)
        totals.append(running)
    return TierTable(starts=tuple(starts), totals=tuple(totals))


def strength_table(
    baselines: BaselineTable | None = None, tiers: TierTable | None = None
) -> BaselineTable:
    """Each CHECK level's whole strength, its baseline plus its tier bonus, as one table (#6080).

    The ladder a total is measured against: whoever stands at level N's strength is rank N.
    Never read a modifier's size from it, because a modifier is a share of a level's own width,
    without the jump.
    """
    baselines = load_baselines() if baselines is None else baselines
    tiers = load_tier_table() if tiers is None else tiers
    return BaselineTable(
        lane=baselines.lane,
        levels=baselines.levels,
        baselines=tuple(
            baseline + tiers.bonus(level)
            for level, baseline in zip(baselines.levels, baselines.baselines, strict=True)
        ),
    )


def tier_bonus(level: int, table: TierTable | None = None) -> int:
    """The tier jump a level carries: the sum of ``bonus_points`` of the tiers it has reached.

    A caller valuing many levels passes one loaded ``table`` (``load_tier_table``), as it
    would for ``load_baselines``. 0 with no tier rows.
    """
    return (load_tier_table() if table is None else table).bonus(level)


def level_baseline(level: int, lane: str = ModifierLane.CHECK) -> int:
    """The typical total at ``level`` in ``lane`` (see ``BaselineTable.baseline``)."""
    return load_baselines(lane).baseline(level)


def level_width(level: int, lane: str = ModifierLane.CHECK) -> int:
    """One level's width at ``level`` in ``lane`` (see ``BaselineTable.width``)."""
    return load_baselines(lane).width(level)


def rank_band_share(points: int, at_total: int) -> Decimal | None:
    """How much of a rank's band ``points`` spans, for a character at ``at_total``.

    Staff read a check modifier as a share of the band the total stands in, which is one
    level's width, and wider by the tier's points in the last rank before a tier (#6080): 0.5
    is half a rank for a character at ``at_total``. None when ``at_total`` has no rank
    on the ladder, sits below rank 0, or the lane has no width to measure against.
    """
    current = CheckRank.get_rank_for_points(at_total)
    if current is None or current.rank < 0:
        return None
    try:
        width = strength_table().width(current.rank)
    except ModifierConfigError:
        return None
    if width <= 0:
        return None
    return (Decimal(points) / Decimal(width)).quantize(Decimal("0.01"))
