"""Journeys for the slide, and big buffs lifting a check off an impossible chart (#4601, #4723).

Ysmay, a level-1 character, checks through the real check pipeline
(``perform_check_with_modifiers``, which gathers her conditions), with the
seeded rank ladder and result charts. Rank N starts at 18 + 8 x (N - 1) points (a level is 8
points wide) plus 24 for each tier it has reached (levels 6, 11, 16), and rank 0 is below 18.
Her own total is 9 points, her level term (half of level 1's 18-point baseline): Incompetent
(rank 0), 50% toward Novice (rank 1), because 9 of the 18 points of rank 0's band. Buffs are
real conditions on
her with check modifiers. The returned chart exposes the exact odds, without estimating them
from repeated rolls.
"""

from __future__ import annotations

from unittest.mock import patch

from integration_tests.harness import JourneyCase
from world.checks.display import describe_check
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check_with_modifiers
from world.checks.slide import resolve_standing
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import ResultChart

NOVICE = 18  # Novice (rank 1), 0% through its band
COMPETENT = 34  # Competent (rank 3)
RANK_EIGHT = 98  # 18 + 8 x 7 + 24
RANK_TEN = 114  # 18 + 8 x 9 + 24
RANK_TWENTY = 242  # 18 + 8 x 19 + 72


class EveryPointCounts(JourneyCase):
    """A check's odds slide with every point, and enough buffs make the impossible possible."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.climbing = CheckTypeFactory(name="Climbing", description="Scale a wall or a cliff.")
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)

    def buff(self, tenths: int, name: str) -> None:
        """A condition on Ysmay that adds ``tenths`` of an 8-point rank to her Climbing."""
        condition = ConditionTemplateFactory(name=name)
        ConditionCheckModifierFactory(
            condition=condition,
            check_type=self.climbing,
            check_category=None,
            modifier_value=tenths,
        )
        ConditionInstanceFactory(target=self.ysmay, condition=condition)

    def success_odds(self, difficulty: int) -> float:
        """Get the exact odds returned by the real check with Ysmay's conditions."""
        result = perform_check_with_modifiers(
            self.ysmay, self.climbing, target_difficulty=difficulty
        )
        return result.standing.slid.at_least(1)

    def test_her_result_says_where_she_stood(self) -> None:
        result = perform_check_with_modifiers(self.ysmay, self.climbing, target_difficulty=NOVICE)
        self.assertEqual(result.total_points, 9)
        self.assertEqual(
            result.standing_text,
            "Incompetent (rank 0), 50% toward Novice (rank 1) against Novice (rank 1)",
        )
        self.assertEqual(result.rank_difference, -1)

        # Rolled at the table, she is told the one text line and no standing line.
        self.telnet(self.ysmay, "scene start")
        told = self.telnet(self.ysmay, "check Climbing band=trivial")
        self.assertIn("[Climbing", told)
        self.assertIn("] Ysmay: ", told)
        self.assertNotIn("Your standing", told)

    def test_halfway_through_a_band_she_gets_the_halfway_odds(self) -> None:
        # Chart -1 (22% Success or better) slid 9/18 of the way toward chart 0 (40% once its
        # Critical Success counts as Success): 22% + 9/18 x 18% = 31%. Whole ranks give 22%.
        result = perform_check_with_modifiers(self.ysmay, self.climbing, target_difficulty=NOVICE)
        self.assertAlmostEqual(result.standing.slid.at_least(1), 0.31)
        self.assertEqual(result.standing.slid.at_least(2), 0)

    def test_rolls_on_either_side_of_the_success_boundary(self) -> None:
        # 31% success puts the boundary at 69. Positions are face minus fraction.
        for face, fraction, expected_success in ((69, 0.01, False), (70, 0.99, True)):
            with (
                self.subTest(face=face, fraction=fraction),
                patch("world.checks.services.random.randint", return_value=face),
                patch("world.checks.services.random.random", return_value=fraction),
            ):
                result = perform_check_with_modifiers(
                    self.ysmay, self.climbing, target_difficulty=NOVICE
                )
                self.assertEqual(result.success_level >= 1, expected_success)

    def test_one_small_buff_moves_the_odds(self) -> None:
        plain = self.success_odds(NOVICE)
        # +3 keeps her in Incompetent (rank 0); whole ranks would ignore it.
        self.buff(4, "A word of encouragement")
        buffed = self.success_odds(NOVICE)
        # 12 of the 18 points of the band: 22% + 12/18 x 18% = 34%.
        self.assertAlmostEqual(buffed, 0.34)
        self.assertGreater(buffed, plain + 0.02)

    def test_a_crowd_of_buffs_lifts_her_off_the_impossible_chart(self) -> None:
        # Unbuffed: rank 0 against rank 20 is chart -8, which has no Success (1).
        alone = perform_check_with_modifiers(
            self.ysmay, self.climbing, target_difficulty=RANK_TWENTY
        )
        self.assertEqual(alone.rank_difference, -8)
        self.assertEqual(alone.standing.slid.at_least(1), 0)
        for index in range(10):
            self.buff(15, f"Admirer {index + 1}")
        self.buff(98, "A sworn blessing")
        # The seeded condition taper counts the k-th largest buff max(0.875^(k-1), 0.6667) times:
        # 78 + 12 x (0.875 + 0.7656 + 0.6699 + 7 x 0.6667) = 161.7 -> 162 of the +198. 171 is
        # rank 14 (starts at 170), 1/8 through, against rank 20: -5.875, chart -6, winnable.
        result = perform_check_with_modifiers(
            self.ysmay, self.climbing, target_difficulty=RANK_TWENTY
        )
        self.assertEqual(result.total_points, 171)
        self.assertEqual(result.rank_difference, -6)
        self.assertEqual(result.standing.chart.rank_difference, -6)
        self.assertGreater(result.standing.slid.at_least(1), 0)
        # The same odds as a character whose own total is 171 with no buffs at all.
        self.assertEqual(
            result.standing.slid.at_least(1), resolve_standing(171, RANK_TWENTY).slid.at_least(1)
        )

    def test_too_few_buffs_leave_her_on_the_impossible_chart(self) -> None:
        # +3 points: 12 of rank 0's 18 points against rank 8, -7.33. Short of the next rank, so
        # the roll stays on chart -8 and slides toward -7 over chart -8's own outcomes only.
        self.buff(4, "A word of encouragement")
        result = perform_check_with_modifiers(
            self.ysmay, self.climbing, target_difficulty=RANK_EIGHT
        )
        self.assertEqual(result.total_points, 12)
        self.assertEqual(result.rank_difference, -8)
        self.assertEqual(result.standing.chart.rank_difference, -8)
        self.assertFalse(
            [band for band in result.standing.slid.bands if band.outcome.success_level >= 1]
        )
        self.assertEqual(result.standing.slid.at_least(1), 0)

    def test_at_a_three_rank_gap_the_buffs_count_in_full(self) -> None:
        # Own standing against Competent (rank 3): -2.5, chart -3 (12% Success or better)
        # slid 9/18 toward chart -2 (15%): 12% + 9/18 x 3% = 13.5%.
        alone = self.success_odds(COMPETENT)
        self.buff(30, "A rousing speech")
        buffed = self.success_odds(COMPETENT)
        # 33 points: rank 2 (starts at 26), 7/8 through; -0.125, chart -1 (22%) slid 7/8
        # toward chart 0 (40%): 22% + 7/8 x 18% = 37.75%.
        self.assertAlmostEqual(alone, 0.12 + 9 / 18 * 0.03)
        self.assertAlmostEqual(buffed, 0.3775)

    def test_the_card_names_the_chart_at_her_full_total(self) -> None:
        """The word on the card: Impossible at her total, and no longer Impossible once
        enough buffs lift her onto a winnable chart."""
        for modifiers, impossible in ((0, True), (3, True), (200, False)):
            card = describe_check(self.ysmay, self.climbing, RANK_TWENTY, extra_modifiers=modifiers)
            with self.subTest(modifiers=modifiers):
                self.assertEqual(card.difficulty_word == "Impossible", impossible)

    def test_a_tapered_pile_is_what_counts(self) -> None:
        """With #4594's light taper on condition buffs, the tapered pile is the modifier
        total the slide reads."""
        for index in range(10):
            self.buff(15, f"Admirer {index + 1}")
        result = perform_check_with_modifiers(self.ysmay, self.climbing, target_difficulty=RANK_TEN)
        # 12 x (1 + 7/8 + (7/8)^2 + (7/8)^3 + 6 x 2/3) = 87.7 -> 88, not the plain 120.
        self.assertEqual(result.total_points, 9 + 88)
        # 97 points: rank 7 (starts at 90), 7/8 through, against rank 10: chart -3.
        self.assertEqual(result.standing.roller.text, "Rank 7, 88% toward Rank 8")
        self.assertEqual(result.rank_difference, -3)
        self.assertGreater(result.standing.slid.at_least(1), 0)
