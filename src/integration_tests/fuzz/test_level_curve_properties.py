"""Fuzz: the level baseline and tier tables are exact and mirrored below zero (#5350).

The owner's rule: a level below 0 mirrors its positive twin. Level ``-n`` reads level ``n``'s
rows negated, and the width at ``-n`` equals the width at ``n``. A level with no authored row
raises an error; nothing fills it in. Level 0 is 0 points by definition, and the top authored
level has no width (the step up from it needs the next row).

The CHECK lane is seeded once in ``setUpTestData`` with the doubling ladder (10, 30, 70, 150,
... 10230), whose steps are not evenly spaced, so a walked table and one width multiplied out
read differently.
"""

from __future__ import annotations

from hypothesis import given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_values import BaselineTable, TierTable, load_baselines
from world.checks.test_helpers import DOUBLING_LADDER, seed_doubling_ladder

TOP_LEVEL = len(DOUBLING_LADDER)


class LevelTableProperties(HypothesisTestCase):
    """Strict reads at every level, and a mirror below zero."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def setUp(self) -> None:
        super().setUp()
        self.table = load_baselines(ModifierLane.CHECK)

    def test_fixture_values(self) -> None:
        table = self.table
        self.assertEqual(table.baseline(0), 0)
        self.assertEqual(table.baseline(-2), -30)
        self.assertEqual(table.baseline(3), 70)
        self.assertEqual(table.width(0), 10)
        self.assertEqual(table.width(1), 20)
        self.assertEqual(table.width(-2), 40)

    def test_a_level_with_no_row_raises(self) -> None:
        with self.assertRaises(ModifierConfigError):
            self.table.baseline(TOP_LEVEL + 1)
        with self.assertRaises(ModifierConfigError):
            self.table.baseline(-(TOP_LEVEL + 1))

    def test_the_top_authored_level_has_no_width(self) -> None:
        with self.assertRaises(ModifierConfigError):
            self.table.width(TOP_LEVEL)
        with self.assertRaises(ModifierConfigError):
            self.table.width(-TOP_LEVEL)

    def test_a_gap_in_the_rows_raises_and_is_not_filled_in(self) -> None:
        gappy = BaselineTable(levels=(1, 2, 4), baselines=(10, 30, 150))
        with self.assertRaises(ModifierConfigError):
            gappy.baseline(3)
        with self.assertRaises(ModifierConfigError):
            gappy.width(2)
        with self.assertRaises(ModifierConfigError):
            gappy.baseline(-3)

    def test_the_tier_bonus_mirrors(self) -> None:
        tiers = TierTable(starts=(3,), totals=(25,))
        self.assertEqual(tiers.bonus(-3), -25)
        self.assertEqual(tiers.bonus(-2), 0)
        self.assertEqual(tiers.bonus(2), 0)
        self.assertEqual(tiers.bonus(3), 25)

    @given(n=st.integers(min_value=1, max_value=TOP_LEVEL))
    def test_baseline_below_zero_mirrors_above(self, n: int) -> None:
        self.assertEqual(self.table.baseline(-n), -self.table.baseline(n))
        self.assertEqual(self.table.baseline(n), DOUBLING_LADDER[n - 1])

    @given(n=st.integers(min_value=1, max_value=TOP_LEVEL - 1))
    def test_width_below_zero_equals_width_above(self, n: int) -> None:
        self.assertEqual(self.table.width(-n), self.table.width(n))
        self.assertEqual(self.table.width(n), self.table.baseline(n + 1) - self.table.baseline(n))

    @given(
        n=st.integers(min_value=1, max_value=20),
        total=st.integers(min_value=1, max_value=1000),
    )
    def test_tier_bonus_is_odd(self, n: int, total: int) -> None:
        tiers = TierTable(starts=(n,), totals=(total,))
        for level in range(-25, 26):
            self.assertEqual(tiers.bonus(-level), -tiers.bonus(level))
