"""Fuzz: where a total stands on the ladder, and what its odds are (#4601, #4593, #5350).

The rules, from ADR-4601-A, ADR-4723-A, ADR-0165 and ``docs/systems/checks.md``:

- rank N starts at level N's strength, its baseline plus its tier bonus (#6080), rank 0 at 0 and
  rank -N at minus that strength, and a total is some share of the way through its rank's band.
  The top rank has no next rank, and a total under every rank has none;
- the charts are fifteen, for a gap of -8 to +6. A better total never has worse odds: every "this
  result or better" chance only rises as the roller's points rise or the target's fall;
- between two charts the odds move in a straight line from one to the next, over the results the
  lower chart has. A result it lacks counts as the nearest it has, the worse one on a tie;
- a roller far behind has only bad results (Impossible, -7 and -8), and a gap one or two better
  still keeps a small chance of Success. A Critical Failure needs a gap below 0.

The seeded tables live once in ``setUpTestData`` (a Hypothesis test's own ``setUp`` runs outside
any transaction, so it would leak rows between examples).
"""

from __future__ import annotations

import math

from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.modifier_models import LevelTier, ModifierLevelBaseline
from world.checks.services import (
    chart_has_success_outcomes,
    compute_check_rating,
    perform_check,
    preview_check_difficulty,
)
from world.checks.slide import (
    SlidChart,
    band_position,
    load_ranks,
    resolve_standing,
    shifted_position,
    slide_chart,
)
from world.checks.text import check_head, format_gap
from world.mechanics.constants import CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import ResultChartFactory, ResultChartOutcomeFactory
from world.traits.models import CheckOutcome, CheckRank, ResultChart

TOP_RANK = 30
TOP_START = 370  # 18 + 8 x 29, and 24 for each of the five tiers
TIER_STARTS = (6, 11, 16, 21, 26)
WORST, FAILURE, PARTIAL, SUCCESS, CRITICAL = -2, -1, 0, 1, 2
RESULTS = (WORST, FAILURE, PARTIAL, SUCCESS, CRITICAL)
LOWEST_CHART, HIGHEST_CHART = -8, 6
EVERY_GAP = range(LOWEST_CHART, HIGHEST_CHART + 1)

totals = st.integers(min_value=-300, max_value=450)


def _start(rank: int, *, tiered: bool = True) -> int:
    """Where a rank starts: 18 points at rank 1, 8 more each rank and 24 more at each tier's
    first level, mirrored below 0."""
    if rank == 0:
        return 0
    start = 18 + 8 * (abs(rank) - 1)
    if tiered:
        start += 24 * sum(first <= abs(rank) for first in TIER_STARTS)
    return start if rank > 0 else -start


def _stands_at(points: int) -> tuple[int | None, float]:
    """The rank ``points`` reach and the share of its band they are through."""
    reached = [rank for rank in range(-TOP_RANK, TOP_RANK + 1) if _start(rank) <= points]
    if not reached:
        return None, 0.0
    rank = reached[-1]
    if rank == TOP_RANK:
        return rank, 0.0
    return rank, (points - _start(rank)) / (_start(rank + 1) - _start(rank))


def _faces(gap: int) -> dict[int, int]:
    """How many faces of a d100 land on each result, on the chart for ``gap`` as authored."""
    chart = ResultChart.objects.get(rank_difference=gap)
    faces = dict.fromkeys(RESULTS, 0)
    for row in chart.outcomes.all():
        faces[row.outcome.success_level] += row.max_roll - row.min_roll + 1
    return faces


def _at_least(faces: dict[int, int], result: int) -> int:
    """How many of a chart's faces give ``result`` or better."""
    return sum(count for landed, count in faces.items() if landed >= result)


def _chances(slid: SlidChart) -> dict[int, float]:
    """The chance of each result, rounded past what a float loses."""
    return {
        result: round(
            sum(band.probability for band in slid.bands if band.outcome.success_level == result), 6
        )
        for result in RESULTS
    }


class _SeededChecks(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()


class ARankStartsAtItsLevelsStrength(_SeededChecks):
    """#5350: the ladder is the authored levels, their mirror and rank 0, and nothing else."""

    def test_every_rank_from_the_mirror_to_the_top_starts_there(self) -> None:
        # A tier lifts the start of every rank from its first level up (#6080).
        self.assertGreater(LevelTier.objects.filter(bonus_points__gt=0).count(), 0)
        for tiered in (True, False):
            if not tiered:
                LevelTier.objects.all().delete()
            ladder = {step.rank: step.min_points for step in load_ranks()}
            with self.subTest(tiered=tiered):
                self.assertEqual(
                    ladder,
                    {rank: _start(rank, tiered=tiered) for rank in range(-TOP_RANK, TOP_RANK + 1)},
                )
                self.assertEqual(
                    [ladder[rank] for rank in (-30, 0, 1, 11, 30)],
                    [-370, 0, 18, 146, 370] if tiered else [-250, 0, 18, 98, 250],
                )

    def test_a_total_at_a_start_is_that_rank_and_no_further(self) -> None:
        """82 is level 6 with its tier (58 and 24), which is where rank 6 starts."""
        for rank in range(-TOP_RANK, TOP_RANK + 1):
            position = band_position(_start(rank))
            with self.subTest(rank=rank):
                self.assertEqual((position.rank.rank, position.share), (rank, 0.0))
        self.assertEqual(band_position(82).rank.rank, 6)


class ATotalStandsPartWayThroughARank(_SeededChecks):
    @given(points=st.integers(min_value=-TOP_START, max_value=TOP_START - 1))
    @example(points=0)
    @example(points=5)  # 5/18 through rank 0
    @example(points=17)
    @example(points=18)
    @example(points=40)  # 75% through rank 3
    @example(points=102)  # half way through rank 8
    @example(points=369)
    @example(points=-1)
    @example(points=-40)  # rank -4 starts at -42
    @example(points=-TOP_START)
    def test_a_total_is_its_share_of_the_way_to_the_next_rank(self, points: int) -> None:
        rank, share = _stands_at(points)
        position = band_position(points)

        self.assertEqual(position.rank.rank, rank)
        self.assertEqual(position.rank.min_points, _start(rank))
        self.assertAlmostEqual(position.share, share)
        self.assertEqual(position.next_rank.rank, rank + 1)

    @given(points=st.integers(min_value=TOP_START, max_value=5_000))
    @example(points=TOP_START)
    @example(points=382)
    @example(points=410)
    @example(points=440)
    @example(points=900)
    def test_the_top_rank_has_no_next_one(self, points: int) -> None:
        position = band_position(points)

        self.assertEqual((position.rank.rank, position.share), (TOP_RANK, 0.0))
        self.assertIsNone(position.next_rank)

    @given(points=st.integers(min_value=-5_000, max_value=-TOP_START - 1))
    @example(points=-TOP_START - 1)
    @example(points=-420)
    def test_a_total_under_every_rank_has_none_and_counts_as_the_lowest(self, points: int) -> None:
        position = band_position(points)

        self.assertIsNone(position.rank)
        self.assertEqual(position.next_rank.rank, -TOP_RANK)
        self.assertEqual((position.value, position.share), (-TOP_RANK, 0.0))

    @given(roller=totals, target=totals)
    @example(roller=105, target=50)  # rank 8 against rank 5
    @example(roller=370, target=250)
    @example(roller=250, target=249)
    # Level alone is half its baseline, so it lands lower: level 5's 25 is rank 1, level 1's 9 is 0.
    @example(roller=25, target=9)
    def test_a_ranks_number_is_read_off_the_same_ladder(self, roller: int, target: int) -> None:
        ranks = []
        for points in (roller, target):
            rank = _stands_at(points)[0]
            ranks.append(-TOP_RANK if rank is None else rank)
            self.assertEqual(CheckRank.get_rank_for_points(points).rank, ranks[-1])
        self.assertEqual(CheckRank.get_rank_difference(roller, target), ranks[0] - ranks[1])

    def test_the_words_a_player_reads(self) -> None:
        """The spec's own lines (#4601): the rank, and the way through the band to the next."""
        for points, words in (
            (40, "Competent (rank 3), 75% toward Rank 4"),
            (34, "Competent (rank 3)"),
            (102, "Rank 8, 50% toward Rank 9"),
            (TOP_START, "Mythic (rank 30)"),
            (440, "Mythic (rank 30)"),
        ):
            with self.subTest(points=points):
                self.assertEqual(band_position(points).text, words)
        CheckRank.objects.filter(rank=TOP_RANK).delete()
        for points in (382, 410):
            with self.subTest(points=points, named=False):
                self.assertEqual(band_position(points).text, "Rank 30")

    @given(named=st.sets(st.integers(min_value=0, max_value=TOP_RANK), max_size=8))
    @example(named=set())
    @example(named={TOP_RANK})
    def test_a_rank_exists_without_a_name_and_a_mirror_has_none(self, named: set[int]) -> None:
        """A ``CheckRank`` row only names a rank: the ladder is the level baselines (#5350)."""
        CheckRank.objects.all().delete()
        CheckRank.objects.create(rank=99, name="<off the ladder>")
        for rank in named:
            CheckRank.objects.create(rank=rank, name=f"<{rank}>")

        ladder = {step.rank: step.name for step in load_ranks()}

        self.assertEqual(sorted(ladder), list(range(-TOP_RANK, TOP_RANK + 1)))
        for rank, name in ladder.items():
            self.assertEqual(name, f"<{rank}>" if rank in named else f"Rank {rank}")

    def test_no_rank_rows_at_all_is_no_ladder(self) -> None:
        CheckRank.objects.all().delete()
        self.assertEqual(load_ranks(), [])
        ModifierLevelBaseline.objects.all().delete()
        self.assertEqual(load_ranks(), [])
        self.assertIsNone(band_position(40).rank)

    @given(
        points=st.integers(min_value=-TOP_START, max_value=450),
        shift=st.integers(min_value=-6, max_value=6),
    )
    @example(points=102, shift=1)
    @example(points=365, shift=5)
    @example(points=-365, shift=-3)
    @example(points=102, shift=0)
    def test_a_raised_rank_keeps_the_points_and_the_share(self, points: int, shift: int) -> None:
        """A card that raises a rank moves the rank alone and stays on the ladder (#5381)."""
        ladder = load_ranks()
        before = band_position(points, ladder)
        after = shifted_position(before, ladder, shift)

        self.assertEqual(after.points, points)
        if shift == 0:
            self.assertEqual(after, before)
            return
        moved = _stands_at(points)[0] + shift
        if moved < -TOP_RANK:
            self.assertIsNone(after.rank)
            self.assertEqual(after.value, -TOP_RANK)
        elif moved >= TOP_RANK:
            self.assertEqual((after.rank.rank, after.share), (TOP_RANK, 0.0))
            self.assertIsNone(after.next_rank)
        else:
            self.assertEqual((after.rank.rank, after.share), (moved, before.share))
            self.assertEqual(after.next_rank.rank, moved + 1)
            self.assertAlmostEqual(after.value, moved + before.share)

    def test_a_total_under_a_ladder_that_starts_at_rank_zero_counts_from_there(self) -> None:
        ladder = [step for step in load_ranks() if step.rank >= 0]
        self.assertEqual(shifted_position(band_position(-5, ladder), ladder, 1).rank.rank, 1)


class ABetterTotalNeverHasWorseOdds(_SeededChecks):
    def test_a_stronger_roller_or_an_easier_target_succeeds_more_often(self) -> None:
        """ADR-0165: the difference is the roller's rank less the target's, never the reverse."""

        def success(roller: int, target: int) -> float:
            return resolve_standing(roller, target).slid.at_least(SUCCESS)

        self.assertGreater(success(60, 0), success(0, 60))
        steps = (0, 10, 25, 50, 80, 115, 155)
        by_roller = [success(roller, 25) for roller in steps]
        by_target = [success(50, target) for target in steps]
        self.assertEqual(by_roller, sorted(by_roller))
        self.assertLess(by_roller[0], by_roller[-1])
        self.assertEqual(by_target, sorted(by_target, reverse=True))
        self.assertGreater(by_target[0], by_target[-1])

    def test_point_by_point_from_the_worst_chart_to_the_best_no_chance_falls(self) -> None:
        """Rank 8 starts at 98, so 0 is eight ranks behind it and rank 14's 170 is six ahead."""
        slid = [resolve_standing(roller, 98).slid for roller in range(171)]
        for result in RESULTS[1:]:
            chances = [round(chart.at_least(result), 6) for chart in slid]
            with self.subTest(at_least=result):
                self.assertEqual(chances, sorted(chances))
                self.assertLess(chances[0], chances[-1])

    @given(
        roller=totals,
        target=totals,
        gained=st.integers(min_value=0, max_value=200),
        result=st.sampled_from(RESULTS),
    )
    @example(roller=20, target=74, gained=34, result=SUCCESS)
    @example(roller=27, target=50, gained=4, result=SUCCESS)
    @example(roller=0, target=74, gained=9, result=FAILURE)
    def test_more_points_never_lower_a_chance_and_a_harder_target_never_raises_one(
        self, roller: int, target: int, gained: int, result: int
    ) -> None:
        plain = resolve_standing(roller, target).slid.at_least(result)

        self.assertGreaterEqual(
            resolve_standing(roller + gained, target).slid.at_least(result), plain - 1e-9
        )
        self.assertLessEqual(
            resolve_standing(roller, target + gained).slid.at_least(result), plain + 1e-9
        )

    @given(roller=totals, target=totals)
    @example(roller=30, target=34)  # half way from the -1 chart to the even one
    @example(roller=20, target=98)  # Impossible: -7, a quarter of the way to -6
    @example(roller=54, target=98)  # and 34 points of buffs later, -3, part way to -2
    @example(roller=20, target=50)
    @example(roller=9, target=98)  # -8, half way to -7
    @example(roller=0, target=98)
    @example(roller=0, target=10_000)
    @example(roller=9, target=10_000)  # -29.5: under every chart, so nothing slides
    @example(roller=10_000, target=0)
    def test_the_odds_are_that_share_of_the_way_from_one_chart_to_the_next(
        self, roller: int, target: int
    ) -> None:
        ahead = [
            (-TOP_RANK if rank is None else rank) + share
            for rank, share in (
                _stands_at(roller),
                _stands_at(target),
            )
        ]
        difference = max(LOWEST_CHART, min(HIGHEST_CHART, ahead[0] - ahead[1]))
        # A share of a band is a float; a whole difference must not read as just under it.
        difference = round(difference, 9)
        gap = math.floor(difference)
        share = difference - gap

        faces = {result: float(count) for result, count in _faces(gap).items()}
        has = [result for result in RESULTS if faces[result]]
        if share:
            slid = {result: (1 - share) * faces[result] for result in RESULTS}
            for result, count in _faces(gap + 1).items():
                nearest = min(has, key=lambda own: (abs(own - result), own))
                slid[nearest] += share * count
            faces = slid

        standing = resolve_standing(roller, target)

        self.assertEqual(standing.chart_difference, gap)
        self.assertAlmostEqual(standing.share, share)
        chances = _chances(standing.slid)
        for result in RESULTS:
            self.assertAlmostEqual(chances[result], faces[result] / 100, places=5, msg=result)

    def test_whole_ranks_apart_the_odds_are_the_chart_as_authored(self) -> None:
        for gap in EVERY_GAP:
            standing = resolve_standing(_start(gap), 0)
            with self.subTest(gap=gap):
                self.assertEqual((standing.chart_difference, standing.share), (gap, 0.0))
                authored = {result: count / 100 for result, count in _faces(gap).items()}
                self.assertEqual(_chances(standing.slid), authored)

    def test_an_impossible_chart_slides_all_the_way_and_never_gains_a_success(self) -> None:
        """A result the lower chart lacks counts as the nearest it has: -6's 1% Success is Partial
        Success on -7, and -7's 5% Partial Success is Failure on -8."""
        for gap, odds in (
            (-7, {WORST: 0.10, FAILURE: 0.79, PARTIAL: 0.11, SUCCESS: 0, CRITICAL: 0}),
            (-8, {WORST: 0.15, FAILURE: 0.85, PARTIAL: 0, SUCCESS: 0, CRITICAL: 0}),
        ):
            here, next_up = (ResultChart.objects.get(rank_difference=gap + up) for up in (0, 1))
            rows = [*here.outcomes.all(), *next_up.outcomes.all()]
            with self.subTest(gap=gap):
                self.assertEqual(_chances(slide_chart(here, next_up, 1.0, rows)), odds)

    def test_a_total_under_the_lowest_chart_there_is_never_slides(self) -> None:
        """With no -8 chart, -7.5 is under them all and gets -7's own odds (#4604)."""
        ResultChart.objects.filter(rank_difference=-8).delete()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        standing = resolve_standing(9, 98)

        self.assertEqual((standing.chart_difference, standing.share), (-7, 0.0))
        self.assertEqual(standing.slid.at_least(PARTIAL), 0.05)

    def test_a_result_between_two_the_chart_has_counts_as_the_worse(self) -> None:
        ResultChart.objects.all().delete()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        outcomes = {row.success_level: row for row in CheckOutcome.objects.all()}
        for gap, faces in ((0, ((FAILURE, 1, 50), (SUCCESS, 51, 100))), (1, ((PARTIAL, 1, 100),))):
            chart = ResultChartFactory(rank_difference=gap)
            for result, low, high in faces:
                ResultChartOutcomeFactory(
                    chart=chart, outcome=outcomes[result], min_roll=low, max_roll=high
                )

        # Half way through rank 1 against its start: half of the next chart's Partial Success
        # joins Failure, so Success falls from 50% to 25%.
        self.assertAlmostEqual(resolve_standing(22, 18).slid.at_least(SUCCESS), 0.25)

    def test_halfway_from_minus_one_to_even_is_the_specs_thirty_one_percent(self) -> None:
        """#4601: Success or better is 22% on the -1 chart, 40% on the even one, 31% between."""
        for roller, chance in ((26, 0.22), (30, 0.31), (34, 0.40)):
            with self.subTest(roller=roller):
                slid = resolve_standing(roller, 34).slid
                self.assertAlmostEqual(slid.at_least(SUCCESS), chance)
                self.assertEqual(slid.at_least(CRITICAL) > 0, roller == 34, "no Critical yet")


class TheSeededCharts(_SeededChecks):
    """The fifteen charts as authored (#2707, #2760, #4593): what each gap can give."""

    def test_every_face_of_the_die_lands_somewhere(self) -> None:
        for gap in EVERY_GAP:
            with self.subTest(gap=gap):
                self.assertEqual(sum(_faces(gap).values()), 100)

    def test_a_critical_failure_needs_a_gap_below_zero(self) -> None:
        for gap in EVERY_GAP:
            with self.subTest(gap=gap):
                self.assertEqual(_faces(gap)[WORST] > 0, gap < 0)

    def test_a_partial_success_is_on_every_chart_but_the_worst_and_the_best(self) -> None:
        for gap in EVERY_GAP:
            with self.subTest(gap=gap):
                self.assertEqual(_faces(gap)[PARTIAL] > 0, gap not in (-8, 6))

    def test_minus_seven_keeps_a_partial_success_and_minus_eight_only_fails(self) -> None:
        self.assertGreater(_faces(-7)[PARTIAL], 0)
        self.assertEqual(_at_least(_faces(-8), PARTIAL), 0)
        self.assertGreater(_faces(-8)[FAILURE], 0)

    def test_a_check_can_succeed_from_six_ranks_behind_and_no_further(self) -> None:
        for gap in EVERY_GAP:
            with self.subTest(gap=gap):
                self.assertEqual(_at_least(_faces(gap), SUCCESS) > 0, gap >= -6)
                self.assertIs(chart_has_success_outcomes(gap), gap >= -6)

    def test_only_the_two_worst_charts_are_named_impossible(self) -> None:
        named = ResultChart.objects.filter(name="Impossible").values_list("rank_difference")
        self.assertEqual(sorted(named), [(-8,), (-7,)])

    def test_the_two_charts_above_impossible_keep_a_small_chance(self) -> None:
        """Far behind she chips away rather than whiffing (#2707): 1% at -6, 5% at -5."""
        self.assertEqual(_faces(-6)[SUCCESS], 1)
        self.assertEqual(_faces(-5)[SUCCESS], 5)

    def test_falling_further_behind_costs_what_she_achieves_and_not_the_partial(self) -> None:
        """Partial Success or better is 55% on every chart from -5 to -1 (#4593)."""
        for gap in range(-5, 0):
            with self.subTest(gap=gap):
                self.assertEqual(_at_least(_faces(gap), PARTIAL), 55)
        self.assertLess(_at_least(_faces(-5), SUCCESS), _at_least(_faces(-2), SUCCESS))

    def test_one_more_rank_is_never_worse_and_never_the_same_chart(self) -> None:
        for gap in EVERY_GAP[:-1]:
            here, next_up = _faces(gap), _faces(gap + 1)
            with self.subTest(gap=gap):
                self.assertNotEqual(here, next_up)
                for floor in RESULTS:
                    self.assertLessEqual(_at_least(here, floor), _at_least(next_up, floor), floor)

    @given(below=st.integers(min_value=1, max_value=60))
    @example(below=1)
    @example(below=42)
    def test_a_gap_under_every_chart_reads_the_lowest(self, below: int) -> None:
        chart = ResultChart.get_chart_for_difference(LOWEST_CHART - below)
        self.assertEqual(chart.rank_difference, LOWEST_CHART)
        self.assertFalse(chart_has_success_outcomes(LOWEST_CHART - below))

    def test_with_no_charts_nothing_can_succeed(self) -> None:
        ResultChart.objects.all().delete()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        for gap in (0, 999):
            self.assertIs(chart_has_success_outcomes(gap), False)


class AGapIsWrittenOneWay(HypothesisTestCase):
    """The text form of a check's head: "[Athletics · Hard (-1)]" (#5373)."""

    @given(gap=st.integers(min_value=-60, max_value=60))
    @example(gap=0)
    @example(gap=2)
    @example(gap=-2)
    @example(gap=-3)
    def test_the_sign_is_a_plain_hyphen_or_plus_and_zero_has_none(self, gap: int) -> None:
        written = "0" if gap == 0 else ("+" if gap > 0 else "-") + str(abs(gap))
        self.assertEqual(format_gap(gap), written)
        self.assertEqual(
            check_head("Athletics", "Daunting", gap), f"[Athletics · Daunting ({written})]"
        )

    def test_with_no_word_the_head_is_the_bare_name(self) -> None:
        self.assertEqual(check_head("Athletics", None, None), "[Athletics]")


class ACardThatMakesEverySocialCheckOneRankHigher(_SeededChecks):
    """Insufferably Smug: "makes every social check one rank higher" (#5381 call 102).

    The rank is raised before it is compared with the difficulty, a check is social when its
    category says so (call 96), and the points themselves are what they were.
    """

    @settings(max_examples=30)
    @given(
        extra=st.integers(min_value=0, max_value=150),
        target=st.integers(min_value=0, max_value=200),
        cards=st.lists(st.integers(min_value=0, max_value=2), max_size=2),
        is_social=st.booleans(),
    )
    @example(extra=60, target=40, cards=[1], is_social=True)
    @example(extra=60, target=40, cards=[1], is_social=False)
    @example(extra=60, target=40, cards=[0], is_social=True)
    @example(extra=60, target=40, cards=[], is_social=True)
    def test_only_the_rank_of_a_social_check_moves(
        self, extra: int, target: int, cards: list[int], is_social: bool
    ) -> None:
        sheet = CharacterSheetFactory()
        character = sheet.character
        check_type = CheckTypeFactory(category=CheckCategoryFactory(is_social=is_social))
        for ranks in cards:
            grant_lever(sheet, CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME, ranks)

        roll = perform_check(character, check_type, target_difficulty=target, extra_modifiers=extra)

        total = 9 + extra  # level 1's half of 18, and what she brings
        raised = sum(cards) if is_social else 0
        assume(_stands_at(total)[0] + raised < TOP_RANK)
        self.assertEqual(roll.total_points, total)
        self.assertEqual(roll.standing.roller.rank.rank, _stands_at(total)[0] + raised)
        self.assertEqual(roll.standing.target.rank.rank, _stands_at(target)[0])
        self.assertAlmostEqual(
            roll.standing.difference,
            sum(_stands_at(total)) + raised - sum(_stands_at(target)),
        )
        # The card before the roll shows the same gap, and as an obstacle she is points alone.
        self.assertEqual(
            preview_check_difficulty(character, check_type, target, extra), roll.rank_difference
        )
        self.assertEqual(compute_check_rating(character, check_type, extra), total)
