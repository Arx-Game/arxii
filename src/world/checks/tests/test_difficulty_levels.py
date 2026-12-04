"""Authored difficulty as a level (#5093): the helpers.

A standalone difficulty is a level and reads as that level's baseline; an increment is tenths
of one level's width. The data migrations that converted the old point values left the chain
with generation 3 (#4881), and the tests of their rule went with them.
"""

from decimal import Decimal

from django.test import TestCase

from world.checks.services import (
    difficulty_level_for_points,
    difficulty_points,
    difficulty_step_points,
)
from world.traits.factories import ensure_level_ladder


class DifficultyHelperTests(TestCase):
    """U-keep: pure level-to-points conversion helpers."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()

    def test_a_level_reads_as_its_baseline(self) -> None:
        self.assertEqual(difficulty_points(1), 18)
        self.assertEqual(difficulty_points(8), 18 + 8 * 7)

    def test_level_zero_is_no_difficulty(self) -> None:
        # Review focus 4: an authored 0 still asks nothing of the roller.
        self.assertEqual(difficulty_points(0), 0)
        self.assertEqual(difficulty_step_points(0, 0), 0)
        self.assertEqual(difficulty_level_for_points(0), 0)

    def test_a_level_above_the_top_baseline_reads_the_top_baseline(self) -> None:
        self.assertEqual(difficulty_points(30), 250)
        self.assertEqual(difficulty_points(45), 250)

    def test_a_step_is_tenths_of_the_levels_width(self) -> None:
        self.assertEqual(difficulty_step_points(10, 5), 8)
        self.assertEqual(difficulty_step_points(5, 5), 4)
        self.assertEqual(difficulty_step_points(3, 5), 2)  # 2.4 rounds to 2
        self.assertEqual(difficulty_step_points(Decimal("1.500"), 5), 1)  # 1.2 rounds to 1

    def test_a_negative_step_keeps_its_sign(self) -> None:
        self.assertEqual(difficulty_step_points(-10, 5), -8)

    def test_a_step_on_a_no_difficulty_base_uses_level_ones_width(self) -> None:
        self.assertEqual(difficulty_step_points(10, 0), 8)

    def test_a_step_above_the_top_level_reuses_the_top_width(self) -> None:
        self.assertEqual(difficulty_step_points(10, 45), 8)

    def test_points_land_on_the_nearest_level_ties_to_the_lower(self) -> None:
        self.assertEqual(difficulty_level_for_points(5), 0)
        self.assertEqual(difficulty_level_for_points(9), 0)  # 9 from level 0 and from level 1
        self.assertEqual(difficulty_level_for_points(10), 1)
        self.assertEqual(difficulty_level_for_points(15), 1)
        self.assertEqual(difficulty_level_for_points(45), 4)  # level 4 is 42, level 5 is 50
        self.assertEqual(difficulty_level_for_points(46), 4)  # 4 from each: the lower level
        self.assertEqual(difficulty_level_for_points(47), 5)
        self.assertEqual(difficulty_level_for_points(50), 5)
        self.assertEqual(difficulty_level_for_points(10_000), 30)


class NoLadderTests(TestCase):
    """U-keep: an empty-ladder edge no journey builds, since journeys seed the ladder."""

    def test_a_database_with_no_baselines_reads_zero(self) -> None:
        self.assertEqual(difficulty_points(5), 0)
        self.assertEqual(difficulty_step_points(10, 5), 0)
        self.assertEqual(difficulty_level_for_points(50), 0)
