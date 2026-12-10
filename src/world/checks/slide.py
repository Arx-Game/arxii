"""Band positions and the slide (#4601, slice b of #4551).

Every total sits part of the way through its rank band (its **band position**). The
rank difference between roller and target is therefore fractional: whole part ``lo``,
share ``f``. The roll uses result chart ``lo`` **slid** a share ``f`` of the way toward
chart ``lo + 1``:

* The slide works on the "at least X" chances of chart ``lo``'s own outcomes. Each moves
  in a straight line from chart ``lo``'s value toward chart ``lo + 1``'s.
* Where chart ``lo + 1`` has an outcome chart ``lo`` lacks, that share counts as chart
  ``lo``'s nearest outcome by success level (the lower one on a tie). So the worst
  outcomes shrink, the better ones grow, and no outcome the chart lacks appears until the
  total reaches the next rank. Critical Success (2) first appears at difference 0.

The chart comes from both sides' full totals, modifiers included. A big enough buff
lifts a check off an impossible chart (one with no Success outcome) like any other
(#4723, which removed #4601's hopeless pin).

A difference below the lowest authored chart sits at 0% of that chart's band; one at or
above the highest authored chart uses that chart as it is. Nothing here is a tuning
number: every value comes from the ``CheckRank`` names, the CHECK lane's level baselines
(rank N starts at ``baseline(N)``, #5093) and the ``ResultChart`` rows.

The ladder reaches past the levels at both ends (#5405), so that a GM's difficulty word
(``GM_WORD_RANK_GAPS``) has a rank to name at every level. Below rank 0 it has steps with
negative thresholds, each as wide as the first level. Above the top level it runs far
enough for the hardest word.

The roll itself is one d100 plus a fraction inside the face (``CheckRoll``), so the
continuous chance of each outcome equals exactly its share of the slid chart, and the
slide at 0% reproduces the authored chart face for face.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from core.table_cache import cached_table_rows
from world.checks.modifier_values import (
    BaselineTable,
    TierTable,
    load_baselines,
    load_tier_table,
)
from world.scenes.action_constants import GM_WORD_RANK_GAPS
from world.traits.models import CheckRank, ResultChart, ResultChartOutcome

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from world.traits.models import CheckOutcome

ROLL_FACES = 100
_PERCENT = 100

#: The lowest rank below zero: the easiest GM word at level 1 needs this rank (#5405).
LOWEST_RANK = 1 - max(GM_WORD_RANK_GAPS.values())
#: Ranks kept above the top level's strength: the hardest GM word needs them (#5405).
HEADROOM_RANKS = -min(GM_WORD_RANK_GAPS.values())


@dataclass(frozen=True)
class RankStep:
    """One rung of the ladder: a ``CheckRank``'s name at its baseline threshold (#5093).

    ``min_points`` is derived, not stored: rank N starts at the CHECK lane's level-N
    baseline, and rank 0 starts at 0. Above the top baseline level the ladder keeps going,
    one level's width a rank, and a rank below 0 starts one first-level width further down
    for each step (see ``load_ranks``).
    """

    rank: int
    name: str
    min_points: int


@dataclass(frozen=True)
class BandPosition:
    """Where a total sits: its check rank and how far it is through that rank's band.

    ``share`` is 0 at the rank's own threshold and approaches 1 just below the next
    rank's. At the top rank there is no next rank and the share is 0. A total below every
    rank's threshold has no rank (``rank`` None) and ``next_rank`` names the lowest rank;
    it counts as that lowest rank's number, or as 0 where the ladder has no rank at or
    below 0. A total between rank 0's threshold and rank 1's is rank 0, with rank 1 next.
    """

    points: int
    rank: RankStep | None
    next_rank: RankStep | None
    share: float

    @property
    def value(self) -> float:
        """The rank number plus the share, for example 3.67."""
        if self.rank is not None:
            return self.rank.rank + self.share
        return min(0, self.next_rank.rank) if self.next_rank is not None else 0

    @property
    def percent(self) -> int:
        """The share as a whole percent, never shown as 100."""
        if self.share <= 0:
            return 0
        return min(_PERCENT - 1, max(1, round(self.share * _PERCENT)))

    @property
    def text(self) -> str:
        """For example "Expert (rank 3), 67% toward Master (rank 4)"."""
        if self.rank is None:
            if self.next_rank is not None:
                return f"Below {rank_label(self.next_rank)}"
            return "No rank"
        here = rank_label(self.rank)
        if self.next_rank is None or self.percent == 0:
            return here
        return f"{here}, {self.percent}% toward {rank_label(self.next_rank)}"


def rank_label(step: RankStep) -> str:
    """A rank's name with its number, once: "Expert (rank 3)", but "Rank 17" for an unnamed one."""
    if step.name == f"Rank {step.rank}":
        return step.name
    return f"{step.name} (rank {step.rank})"


# A level's width is the step between two baseline rows, so extending the ladder needs two.
_MIN_ROWS_FOR_WIDTH = 2


def _rank_threshold(baselines: BaselineTable, rank: int) -> int:
    """Where ``rank`` starts: its level baseline, then evenly spaced past both ends.

    Rank 0 starts at 0. A rank below 0 starts one first-level width further down for each
    step below 0 (#5405). A rank up to the top baseline level starts at that level's
    baseline. A higher rank starts one level's width (the top level's) further on for each
    rank above the top level, so the ladder stays evenly spaced all the way up (#5093).
    """
    if rank == 0:
        return 0
    if rank < 0:
        if len(baselines.levels) < _MIN_ROWS_FOR_WIDTH:
            return 0
        return rank * baselines.width(baselines.levels[0])
    top_level = baselines.levels[-1] if baselines.levels else 0
    if rank <= top_level or len(baselines.levels) < _MIN_ROWS_FOR_WIDTH:
        return baselines.baseline(rank)
    return baselines.baseline(top_level) + (rank - top_level) * baselines.width(top_level)


def _ranks_below_zero(baselines: BaselineTable, lowest_authored: int) -> range:
    """The ranks below 0 to add under an authored ladder that starts at rank 0 (#5405).

    Empty when the baselines give the first level no width, and when the authored rows do
    not start at rank 0, since there is then no rank 0 to step down from.
    """
    if lowest_authored != 0 or len(baselines.levels) < _MIN_ROWS_FOR_WIDTH:
        return range(0)
    if baselines.width(baselines.levels[0]) <= 0:
        return range(0)
    return range(LOWEST_RANK, 0)


def _ladder_top_rank(baselines: BaselineTable, tiers: TierTable | None, authored_top: int) -> int:
    """The highest rank the ladder must reach: past the top level's strength, with headroom.

    The top level's strength is its baseline plus its tier bonus (``LevelTier``), which sits
    ``ceil(bonus / width)`` ranks above the top level's own rank. ``HEADROOM_RANKS`` more sit
    above that, so the hardest GM word has a rank at the top level (#5405). The ladder ends
    at its highest authored rank when there is no width to measure in, or when no baseline
    row covers the next rank above it.
    """
    if len(baselines.levels) < _MIN_ROWS_FOR_WIDTH or authored_top + 1 < baselines.levels[0]:
        return authored_top
    top_level = baselines.levels[-1]
    width = baselines.width(top_level)
    if width <= 0:
        return authored_top
    bonus = max((load_tier_table() if tiers is None else tiers).bonus(top_level), 0)
    return max(authored_top, top_level + -(-bonus // width) + HEADROOM_RANKS)


def load_ranks(
    baselines: BaselineTable | None = None, tiers: TierTable | None = None
) -> list[RankStep]:
    """The ladder, lowest first, shared by both sides of a check.

    Each ``CheckRank`` row joined to the CHECK lane's baselines: rank N's threshold is
    ``baseline(N)``, and rank 0's is 0. Under rank 0 sit the ranks down to ``LOWEST_RANK``,
    with negative thresholds (#5405). Tier jumps (``LevelTier``) put a character several
    ranks above where her level alone would, so the ladder runs past the top baseline level,
    evenly spaced at that level's width, until it holds the top level's baseline plus its tier
    bonus (#5093) and ``HEADROOM_RANKS`` more. A rank with no ``CheckRank`` row has no
    authored name and reads "Rank N". The rank, baseline and tier rows are cached until
    written (``core.table_cache``). A caller that already loaded the baseline and tier rows
    (the tuning dashboard's Scaling settings panel) passes them. Raises
    ``ModifierConfigError`` when ranks exist but no baseline row sits at or below one.
    """
    rows = cached_table_rows(
        CheckRank,
        "ordered-ranks",
        lambda: CheckRank.objects.order_by("rank").values_list("rank", "name"),
    )
    if not rows:
        return []
    baselines = load_baselines() if baselines is None else baselines
    steps = [
        RankStep(rank=rank, name=f"Rank {rank}", min_points=_rank_threshold(baselines, rank))
        for rank in _ranks_below_zero(baselines, rows[0][0])
    ]
    steps.extend(
        RankStep(rank=rank, name=name, min_points=_rank_threshold(baselines, rank))
        for rank, name in rows
    )
    authored_top = rows[-1][0]
    steps.extend(
        RankStep(rank=rank, name=f"Rank {rank}", min_points=_rank_threshold(baselines, rank))
        for rank in range(authored_top + 1, _ladder_top_rank(baselines, tiers, authored_top) + 1)
    )
    return steps


def band_position(points: int, ranks: Sequence[RankStep] | None = None) -> BandPosition:
    """The band position of ``points`` against the ladder."""
    ranks = load_ranks() if ranks is None else ranks
    if not ranks:
        return BandPosition(points=points, rank=None, next_rank=None, share=0.0)
    if points < ranks[0].min_points:
        return BandPosition(points=points, rank=None, next_rank=ranks[0], share=0.0)
    index = 0
    for position, rank in enumerate(ranks):
        if rank.min_points <= points:
            index = position
    rank = ranks[index]
    next_rank = ranks[index + 1] if index + 1 < len(ranks) else None
    share = 0.0
    if next_rank is not None and points > rank.min_points:
        width = next_rank.min_points - rank.min_points
        share = min(1.0, (points - rank.min_points) / width) if width > 0 else 0.0
    return BandPosition(points=points, rank=rank, next_rank=next_rank, share=share)


def shifted_position(position: BandPosition, ranks: Sequence[RankStep], shift: int) -> BandPosition:
    """``position`` moved ``shift`` whole ranks along the ladder, its share kept (#5381).

    For a rule that raises or lowers a roller's RANK and leaves the points alone (a card's
    rank on social checks): the rank number moves by ``shift`` and the share through the
    band stays what the points earned. The result is held on the ladder: at or past the
    top rank it is the top rank with no share, and below the lowest it has no rank. A
    shift of 0, or a ladder with no ranks, returns ``position`` itself. ``points`` stays
    the true total.
    """
    if shift == 0 or not ranks:
        return position
    number = (position.rank.rank if position.rank else 0) + shift
    by_number = {step.rank: index for index, step in enumerate(ranks)}
    if number < ranks[0].rank:
        return BandPosition(points=position.points, rank=None, next_rank=ranks[0], share=0.0)
    if number >= ranks[-1].rank:
        return BandPosition(points=position.points, rank=ranks[-1], next_rank=None, share=0.0)
    index = by_number[number]
    return BandPosition(
        points=position.points,
        rank=ranks[index],
        next_rank=ranks[index + 1],
        share=position.share,
    )


@dataclass(frozen=True)
class SlidBand:
    """One outcome's share of the slid chart, as a continuous span of the roll.

    A roll position ``x`` in (0, 100] lands here when ``low < x <= high``. An authored band
    ``min_roll..max_roll`` at 0% slide is the span ``(min_roll - 1, max_roll]``.
    """

    outcome: CheckOutcome
    low: float
    high: float

    @property
    def probability(self) -> float:
        return (self.high - self.low) / ROLL_FACES


@dataclass(frozen=True)
class SlidChart:
    """A result chart slid ``share`` of the way toward ``toward``, over its own outcomes."""

    chart: ResultChart | None
    toward: ResultChart | None
    share: float
    bands: tuple[SlidBand, ...]

    def outcome_for(self, position: float) -> CheckOutcome | None:
        """The outcome a roll position in (0, 100] lands on."""
        for band in self.bands:
            if band.low < position <= band.high:
                return band.outcome
        return self.bands[-1].outcome if self.bands and position > 0 else None

    def at_least(self, success_level: int) -> float:
        """The chance of this success level or better."""
        return sum(b.probability for b in self.bands if b.outcome.success_level >= success_level)

    @property
    def best_outcome(self) -> CheckOutcome | None:
        return self.bands[-1].outcome if self.bands else None


def _level_masses(rows: Iterable[ResultChartOutcome]) -> dict[int, tuple[CheckOutcome, int]]:
    """Faces per success level on one chart (the outcome row kept for each level)."""
    masses: dict[int, tuple[CheckOutcome, int]] = {}
    for row in rows:
        level = int(row.outcome.success_level)
        faces = row.max_roll - row.min_roll + 1
        if level in masses:
            outcome, held = masses[level]
            masses[level] = (outcome, held + faces)
        else:
            masses[level] = (row.outcome, faces)
    return masses


def _nearest(level: int, levels: Sequence[int]) -> int:
    """The nearest of ``levels`` by success level, the lower one on a tie."""
    return min(levels, key=lambda candidate: (abs(candidate - level), candidate))


def slide_chart(
    chart: ResultChart | None,
    toward: ResultChart | None,
    share: float,
    rows: Sequence[ResultChartOutcome],
) -> SlidChart:
    """Slide ``chart`` a ``share`` of the way toward ``toward`` (see the module docstring).

    ``rows`` holds the outcome rows of both charts (any order); the rows of other charts
    are ignored. A chart with no rows gives a slid chart with no bands.
    """
    if chart is None:
        return SlidChart(chart=None, toward=None, share=0.0, bands=())
    own = _level_masses(row for row in rows if row.chart_id == chart.pk)
    if not own:
        return SlidChart(chart=chart, toward=toward, share=0.0, bands=())
    levels = sorted(own)
    own_total = sum(faces for _outcome, faces in own.values())

    next_masses: dict[int, float] = dict.fromkeys(levels, 0.0)
    next_total = 0
    if toward is not None and toward.pk != chart.pk and share > 0:
        for level, (_outcome, faces) in _level_masses(
            row for row in rows if row.chart_id == toward.pk
        ).items():
            next_masses[_nearest(level, levels)] += faces
            next_total += faces
    if next_total == 0:
        share = 0.0

    # Each "at least X" chance on this chart's own levels moves in a straight line toward
    # the next chart's (mapped) chance; the bands are the differences between them.
    def at_least(index: int) -> float:
        here = sum(own[lv][1] for lv in levels[index:]) / own_total
        if not next_total:
            return here
        there = sum(next_masses[lv] for lv in levels[index:]) / next_total
        return (1 - share) * here + share * there

    bands: list[SlidBand] = []
    for index, level in enumerate(levels):
        low = ROLL_FACES * (1 - at_least(index))
        high = ROLL_FACES * (1 - at_least(index + 1)) if index + 1 < len(levels) else ROLL_FACES
        if high > low:
            bands.append(SlidBand(outcome=own[level][0], low=low, high=high))
    return SlidChart(
        chart=chart, toward=toward if share > 0 else None, share=share, bands=tuple(bands)
    )


@dataclass(frozen=True)
class CheckStanding:
    """Both sides' band positions, the fractional difference, and the chart the roll uses.

    ``difference`` is roller minus target with every point counted. ``chart_difference``
    is the whole difference of the chart the roll uses and ``slid.share`` how far it
    slides toward the next.
    """

    roller: BandPosition
    target: BandPosition
    difference: float
    chart_difference: int
    slid: SlidChart

    @property
    def chart(self) -> ResultChart | None:
        return self.slid.chart

    @property
    def share(self) -> float:
        return self.slid.share

    @property
    def summary(self) -> str:
        """Roller against target, for result text."""
        return f"{self.roller.text} against {self.target.text}"


def _normalize(difference: float, lowest: int, highest: int) -> tuple[int, float]:
    """Whole chart difference and slide share, clamped to the authored charts."""
    if difference < lowest:
        return lowest, 0.0
    if difference >= highest:
        return highest, 0.0
    whole = math.floor(difference)
    return whole, difference - whole


def _chart_rows(*charts: ResultChart | None) -> list[ResultChartOutcome]:
    """The bands of ``charts``, by chart then roll, from each chart's cached rows."""
    by_pk = {chart.pk: chart for chart in charts if chart is not None}
    return [
        row
        for pk in sorted(by_pk)
        for row in sorted(by_pk[pk].cached_outcome_rows, key=lambda band: band.min_roll)
    ]


def resolve_standing(
    roller_points: int,
    target_points: int,
    *,
    ranks: Sequence[RankStep] | None = None,
    roller_rank_shift: int = 0,
) -> CheckStanding:
    """Band positions, the slide and the chart for one check, without rolling.

    ``roller_points`` and ``target_points`` count everything, modifiers included.
    ``roller_rank_shift`` (#5381) moves the roller that many whole ranks before the two
    sides are compared (``shifted_position``); 0, the default, changes nothing.
    """
    ranks = load_ranks() if ranks is None else ranks
    roller = shifted_position(band_position(roller_points, ranks), ranks, roller_rank_shift)
    target = band_position(target_points, ranks)
    difference = roller.value - target.value

    authored = ResultChart.authored_range()
    if authored is None:
        empty = SlidChart(chart=None, toward=None, share=0.0, bands=())
        return CheckStanding(
            roller=roller,
            target=target,
            difference=difference,
            chart_difference=math.floor(difference),
            slid=empty,
        )
    lowest, highest = authored

    whole, share = _normalize(difference, lowest, highest)
    chart = ResultChart.get_chart_for_difference(whole)
    toward = ResultChart.get_chart_for_difference(whole + 1) if share > 0 else None
    return CheckStanding(
        roller=roller,
        target=target,
        difference=difference,
        chart_difference=whole,
        slid=slide_chart(chart, toward, share, _chart_rows(chart, toward)),
    )


@dataclass(frozen=True)
class CheckRoll:
    """One d100 roll: the whole face (after rollmod, clamped 1 to 100) and a fraction.

    ``position`` is the continuous point the roll lands on, in (0, 100]: the face minus
    the fraction. So a face lands exactly where it always did on an unslid chart.
    """

    face: int
    fraction: float

    @property
    def position(self) -> float:
        return self.face - self.fraction
