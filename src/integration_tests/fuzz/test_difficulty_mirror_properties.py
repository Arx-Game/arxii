"""Fuzz: a difficulty below level 0 mirrors the level above it (#5350).

The owner's rule: level ``-n`` reads level ``n``'s rows negated, and a step's width at ``-n`` is
the width at ``n``. Level 0 is 0 points, a step from level 0 is the first row's width, and a
level past the authored rows is an error (nothing reads the top row in its place). A database
with no baseline rows has nothing to scale against and reads 0.

The CHECK lane is seeded once in ``setUpTestData`` with the doubling ladder (10, 30, 70, 150,
... 10230), whose steps are not evenly spaced, so a mirrored width and a clamped one differ.
"""

from __future__ import annotations

from hypothesis import given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_models import LevelTier
from world.checks.modifier_values import BaselineTable, TierTable
from world.checks.services import (
    DifficultyTables,
    difficulty_points,
    difficulty_step_points,
    level_strength,
    load_difficulty_tables,
)
from world.checks.test_helpers import DOUBLING_LADDER, seed_doubling_ladder

TOP_LEVEL = len(DOUBLING_LADDER)


class DifficultyMirrorProperties(HypothesisTestCase):
    """Strength and step points read the table exactly and mirror below level 0."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        # The ladder alone is under test, so the seeded tier jumps are worth nothing here.
        for tier in LevelTier.objects.all():
            tier.bonus_points = 0
            tier.save()

    def test_step_points_read_the_width_at_the_level(self) -> None:
        self.assertEqual(difficulty_step_points(10, 0), 10)
        self.assertEqual(difficulty_step_points(10, -2), 40)
        self.assertEqual(difficulty_step_points(10, 2), 40)
        self.assertEqual(difficulty_step_points(5, 1), 10)
        self.assertEqual(difficulty_step_points(-10, 3), -80)
        self.assertEqual(difficulty_step_points(0, 3), 0)

    def test_strength_mirrors_and_level_zero_is_nothing(self) -> None:
        self.assertEqual(level_strength(-2), -30)
        self.assertEqual(level_strength(0), 0)
        self.assertEqual(level_strength(3), 70)
        self.assertEqual(difficulty_points(-2), -30)

    def test_a_level_past_the_rows_raises(self) -> None:
        with self.assertRaises(ModifierConfigError):
            difficulty_points(TOP_LEVEL + 1)
        with self.assertRaises(ModifierConfigError):
            level_strength(-(TOP_LEVEL + 1))
        with self.assertRaises(ModifierConfigError):
            difficulty_step_points(10, TOP_LEVEL)

    def test_a_tier_jump_is_added_and_mirrors(self) -> None:
        tier = LevelTier.objects.get(start_level=3)
        tier.bonus_points = 25
        tier.save()
        tables = load_difficulty_tables()
        self.assertEqual(level_strength(3, tables), 95)
        self.assertEqual(level_strength(-3, tables), -95)
        self.assertEqual(level_strength(2, tables), 30)

    def test_an_empty_table_reads_zero(self) -> None:
        empty = DifficultyTables(baselines=BaselineTable(), tiers=TierTable())
        self.assertEqual(level_strength(3, empty), 0)
        self.assertEqual(level_strength(-3, empty), 0)
        self.assertEqual(difficulty_step_points(10, 3, empty), 0)
        self.assertEqual(difficulty_step_points(10, -3, empty), 0)

    @given(
        tenths=st.integers(min_value=-40, max_value=40),
        n=st.integers(min_value=1, max_value=TOP_LEVEL - 1),
    )
    def test_step_points_below_zero_equal_those_above(self, tenths: int, n: int) -> None:
        self.assertEqual(difficulty_step_points(tenths, -n), difficulty_step_points(tenths, n))

    @given(n=st.integers(min_value=1, max_value=TOP_LEVEL))
    def test_strength_is_odd(self, n: int) -> None:
        self.assertEqual(level_strength(-n), -level_strength(n))
        self.assertEqual(level_strength(n), DOUBLING_LADDER[n - 1])
