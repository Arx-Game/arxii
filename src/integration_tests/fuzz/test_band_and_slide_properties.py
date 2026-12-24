"""Fuzz: where a total stands on the ladder, and what its odds are (#4601, #4593, #5350).

The rules, from ADR-4601-A, ADR-4723-A, ADR-0165 and ``docs/systems/checks.md``:

- rank N starts at level N's baseline, rank 0 at 0 and rank -N at minus that baseline, and a total
  is some share of the way through its rank's band. The top rank has no next rank, and a total
  under every rank has none;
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

from hypothesis import assume, example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.services import (
    chart_has_success_outcomes,
    compute_check_rating,
    perform_check,
    preview_check_difficulty,
)
from world.checks.slide import band_position, load_ranks, resolve_standing, shifted_position
from world.checks.text import check_head, format_gap
from world.mechanics.constants import CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import ResultChartFactory, ResultChartOutcomeFactory
from world.traits.models import CheckOutcome, CheckRank, ResultChart

TOP_RANK = 30
TOP_START = 250  # 18 + 8 x 29
WORST, FAILURE, PARTIAL, SUCCESS, CRITICAL = -2, -1, 0, 1, 2
RESULTS = (WORST, FAILURE, PARTIAL, SUCCESS, CRITICAL)
LOWEST_CHART, HIGHEST_CHART = -8, 6

totals = st.integers(min_value=-300, max_value=450)
gaps = st.integers(min_value=LOWEST_CHART, max_value=HIGHEST_CHART)


def _start(rank: int) -> int:
    """Where a rank starts: 18 points at rank 1, 8 more each rank, mirrored below 0."""
    if rank == 0:
        return 0
    start = 18 + 8 * (abs(rank) - 1)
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


class _SeededChecks(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()


class ATotalStandsPartWayThroughARank(_SeededChecks):
    @given(points=totals)
    @example(points=0)
    @example(points=17)
    @example(points=18)
    @example(points=102)
    @example(points=249)
    @example(points=TOP_START)
    @example(points=-1)
    @example(points=-40)
    @example(points=-TOP_START)
    @example(points=-TOP_START - 1)
    def test_the_rank_the_share_and_what_comes_next(self, points: int) -> None:
        rank, share = _stands_at(points)
        position = band_position(points)

        self.assertAlmostEqual(position.share, share)
        if rank is None:
            self.assertIsNone(position.rank)
            self.assertEqual(position.next_rank.rank, -TOP_RANK)
            self.assertEqual(position.value, -TOP_RANK)
            return
        self.assertEqual(position.rank.rank, rank)
        self.assertEqual(position.rank.min_points, _start(rank))
        self.assertEqual(CheckRank.get_rank_for_points(points).rank, rank)
        self.assertEqual(CheckRank.get_rank_difference(points, 0), rank)  # 0 points is rank 0
        if rank == TOP_RANK:
            self.assertIsNone(position.next_rank)
        else:
            self.assertEqual(position.next_rank.rank, rank + 1)

    def test_the_words_a_player_reads(self) -> None:
        """The spec's own lines (#4601): the rank, and the way through the band to the next."""
        for points, words in (
            (40, "Competent (rank 3), 75% toward Rank 4"),
            (34, "Competent (rank 3)"),
            (440, "Mythic (rank 30)"),
        ):
            with self.subTest(points=points):
                self.assertEqual(band_position(points).text, words)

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
        self.assertIsNone(band_position(40).rank)

    @given(
        points=st.integers(min_value=-TOP_START, max_value=450),
        shift=st.integers(min_value=-6, max_value=6),
    )
    @example(points=102, shift=1)
    @example(points=245, shift=5)
    @example(points=-245, shift=-3)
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
        elif moved >= TOP_RANK:
            self.assertEqual((after.rank.rank, after.share), (TOP_RANK, 0.0))
            self.assertIsNone(after.next_rank)
        else:
            self.assertEqual((after.rank.rank, after.share), (moved, before.share))
            self.assertEqual(after.next_rank.rank, moved + 1)

    def test_a_total_under_a_ladder_that_starts_at_rank_zero_counts_from_there(self) -> None:
        ladder = [step for step in load_ranks() if step.rank >= 0]
        self.assertEqual(shifted_position(band_position(-5, ladder), ladder, 1).rank.rank, 1)


class ABetterTotalNeverHasWorseOdds(_SeededChecks):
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
    @example(roller=30, target=34)
    @example(roller=9, target=74)
    @example(roller=0, target=74)
    @example(roller=0, target=10_000)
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
        for result in RESULTS:
            chance = sum(
                band.probability
                for band in standing.slid.bands
                if band.outcome.success_level == result
            )
            self.assertAlmostEqual(chance, faces[result] / 100, places=6, msg=result)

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
                self.assertAlmostEqual(resolve_standing(roller, 34).slid.at_least(SUCCESS), chance)


class TheSeededCharts(_SeededChecks):
    """The fifteen charts as authored (#2707, #2760, #4593): what each gap can give."""

    @given(gap=gaps)
    @example(gap=-8)
    @example(gap=-7)
    @example(gap=-6)
    @example(gap=-5)
    @example(gap=-1)
    @example(gap=0)
    @example(gap=6)
    def test_what_a_gap_can_give(self, gap: int) -> None:
        faces = _faces(gap)

        self.assertEqual(sum(faces.values()), 100, "every face of the d100 lands somewhere")
        self.assertEqual(faces[WORST] > 0, gap < 0, "a Critical Failure needs a gap below 0")
        self.assertEqual(faces[PARTIAL] > 0, -7 <= gap <= 5)
        winnable = faces[SUCCESS] + faces[CRITICAL] > 0
        self.assertEqual(winnable, gap > -7)
        self.assertEqual(chart_has_success_outcomes(gap), winnable)
        self.assertEqual(
            ResultChart.objects.get(rank_difference=gap).name == "Impossible", not winnable
        )

    def test_the_two_charts_above_impossible_keep_a_small_chance(self) -> None:
        """Far behind she chips away rather than whiffing (#2707): 1% at -6, 5% at -5."""
        self.assertEqual(_faces(-6)[SUCCESS], 1)
        self.assertEqual(_faces(-5)[SUCCESS], 5)

    @given(gap=st.integers(min_value=LOWEST_CHART, max_value=HIGHEST_CHART - 1))
    def test_one_more_rank_is_never_worse_and_never_the_same_chart(self, gap: int) -> None:
        here, next_up = _faces(gap), _faces(gap + 1)

        self.assertNotEqual(here, next_up)
        for floor in RESULTS:
            self.assertLessEqual(
                sum(count for result, count in here.items() if result >= floor),
                sum(count for result, count in next_up.items() if result >= floor),
            )

    @given(below=st.integers(min_value=1, max_value=60))
    @example(below=42)
    def test_a_gap_under_every_chart_reads_the_lowest(self, below: int) -> None:
        chart = ResultChart.get_chart_for_difference(LOWEST_CHART - below)
        self.assertEqual(chart.rank_difference, LOWEST_CHART)

    def test_with_no_charts_nothing_can_succeed(self) -> None:
        ResultChart.objects.all().delete()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.assertFalse(chart_has_success_outcomes(0))


class AGapIsWrittenOneWay(HypothesisTestCase):
    """The text form of a check's head: "[Athletics · Hard (-1)]" (#5373)."""

    @given(gap=st.integers(min_value=-60, max_value=60))
    @example(gap=0)
    @example(gap=2)
    @example(gap=-2)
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

    @given(
        extra=st.integers(min_value=0, max_value=150),
        target=st.integers(min_value=0, max_value=200),
        cards=st.lists(st.integers(min_value=0, max_value=2), max_size=2),
        is_social=st.booleans(),
    )
    @example(extra=60, target=40, cards=[1], is_social=True)
    @example(extra=60, target=40, cards=[1], is_social=False)
    @example(extra=60, target=40, cards=[0], is_social=True)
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
