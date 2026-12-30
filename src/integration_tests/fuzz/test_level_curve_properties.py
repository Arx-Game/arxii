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

from decimal import Decimal

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from web.admin.tuning.required_content import _probe_check_level_baselines
from world.checks.constants import ModifierLane, ModifierSize
from world.checks.exceptions import ModifierConfigError
from world.checks.levels import (
    baseline_at_level,
    level_share,
    levels_to_points,
    points_to_level,
    points_to_level_share,
    value_at_level,
)
from world.checks.modifier_models import ModifierLevelBaseline, ModifierSizeFraction
from world.checks.modifier_values import (
    BaselineTable,
    TierTable,
    ValueTable,
    load_baselines,
)
from world.checks.services import own_level_points
from world.checks.test_helpers import DOUBLING_LADDER, seed_doubling_ladder
from world.checks.types import round_half_up
from world.magic.models import CapabilityPowerConfig
from world.magic.services.capability_curve import grant_points_from_power
from world.traits.factories import ensure_level_ladder

CHECK = ModifierLane.CHECK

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


class LevelFunctionProperties(HypothesisTestCase):
    """The level functions walk the authored table instead of multiplying one width."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def setUp(self) -> None:
        super().setUp()
        self.table = load_baselines(CHECK)

    def test_points_to_level_is_fractional_and_mirrored(self) -> None:
        self.assertEqual(points_to_level(20), Decimal("1.5"))
        self.assertEqual(points_to_level(5), Decimal("0.5"))
        self.assertEqual(points_to_level(0), Decimal(0))
        self.assertEqual(points_to_level(-20), Decimal("-1.5"))
        self.assertEqual(points_to_level(10230), Decimal(10))

    def test_value_at_level_interpolates_between_rows(self) -> None:
        self.assertEqual(value_at_level(Decimal("2.5"), CHECK), Decimal(50))
        self.assertEqual(value_at_level(Decimal("0.5"), CHECK), Decimal(5))
        self.assertEqual(value_at_level(Decimal("-1.5"), CHECK), Decimal(-20))
        self.assertEqual(value_at_level(Decimal(10), CHECK), Decimal(10230))

    def test_value_at_level_past_the_top_row_raises(self) -> None:
        with self.assertRaises(ModifierConfigError):
            value_at_level(Decimal("10.5"), CHECK)
        with self.assertRaises(ModifierConfigError):
            value_at_level(Decimal(11), CHECK)

    def test_levels_to_points_walks_up_and_down(self) -> None:
        self.assertEqual(levels_to_points(Decimal(2), holder_level=1), 60)
        self.assertEqual(levels_to_points(Decimal(-2), holder_level=1), -20)
        self.assertEqual(levels_to_points(Decimal("0.5"), holder_level=2), 20)

    def test_points_to_level_share_reads_the_walked_level(self) -> None:
        self.assertEqual(points_to_level_share(60, holder_level=1), Decimal(2))

    def test_a_penalty_walks_down_the_table_and_a_bonus_walks_up(self) -> None:
        values = ValueTable(
            fractions={
                ModifierSize.LARGE: Decimal("0.5"),
                ModifierSize.FULL: Decimal(1),
                ModifierSize.MAJOR: Decimal("1.5"),
            },
            baselines=self.table,
        )
        # Level 3 sits at 70 with 40 below it and 80 above, so half a level is 20 down, 40 up.
        self.assertEqual(values.signed_value(-1, 3, ModifierSize.LARGE), -20)
        self.assertEqual(values.signed_value(1, 3, ModifierSize.LARGE), 40)
        # One whole level down from level 1 is level 0, which is 0 points.
        self.assertEqual(values.signed_value(-1, 1, ModifierSize.FULL), -10)
        # One and a half levels down from level 1 crosses zero into the mirror.
        self.assertEqual(values.signed_value(-1, 1, ModifierSize.MAJOR), -15)

    @given(
        level=st.integers(min_value=1, max_value=TOP_LEVEL - 1),
        tenths=st.integers(min_value=1, max_value=10),
    )
    def test_a_penalty_never_exceeds_the_step_below(self, level: int, tenths: int) -> None:
        fraction = Decimal(tenths) / 10
        values = ValueTable(fractions={ModifierSize.LARGE: fraction}, baselines=self.table)
        penalty = values.signed_value(-1, level, ModifierSize.LARGE)
        bonus = values.signed_value(1, level, ModifierSize.LARGE)
        self.assertLessEqual(penalty, -1)
        self.assertLessEqual(-penalty, bonus)

    @given(
        level=st.integers(min_value=1, max_value=TOP_LEVEL - 2),
        tenths=st.integers(min_value=1, max_value=30),
    )
    def test_a_bonus_walks_up_the_table_by_its_fraction(self, level: int, tenths: int) -> None:
        """A step of ``f`` levels up is the baseline ``f`` above, minus the level's own."""
        fraction = Decimal(tenths) / 10
        values = ValueTable(fractions={ModifierSize.LARGE: fraction}, baselines=self.table)
        if level + fraction > TOP_LEVEL:
            with self.assertRaises(ModifierConfigError):
                values.signed_value(1, level, ModifierSize.LARGE)
            return
        expected = round_half_up(
            baseline_at_level(self.table, Decimal(level) + fraction)
            - Decimal(self.table.baseline(level))
        )
        self.assertEqual(values.signed_value(1, level, ModifierSize.LARGE), expected)

    @given(
        level=st.integers(min_value=1, max_value=TOP_LEVEL - 2),
        tenths=st.integers(min_value=1, max_value=30),
    )
    def test_a_penalty_walks_down_the_table_by_its_fraction(self, level: int, tenths: int) -> None:
        """A step of ``f`` levels down is the baseline ``f`` below, minus the level's own."""
        fraction = Decimal(tenths) / 10
        values = ValueTable(fractions={ModifierSize.LARGE: fraction}, baselines=self.table)
        expected = round_half_up(
            baseline_at_level(self.table, Decimal(level) - fraction)
            - Decimal(self.table.baseline(level))
        )
        self.assertEqual(values.signed_value(-1, level, ModifierSize.LARGE), expected)

    def test_a_fraction_above_one_stays_on_the_curve(self) -> None:
        """One and a half levels up from level 1 is the 1.5 point on the table, not 1.5 widths."""
        values = ValueTable(fractions={ModifierSize.MAJOR: Decimal("1.5")}, baselines=self.table)
        # Level 1 is 10, level 2 is 30, level 3 is 70: 1.5 levels up reads 50, so 40 points.
        self.assertEqual(values.signed_value(1, 1, ModifierSize.MAJOR), 40)

    def test_a_level_share_is_the_walked_level_the_points_reach(self) -> None:
        """A level 3 modifier of one level is 80 points: from level 1 (10) that reaches 90."""
        ModifierSizeFraction.objects.update_or_create(
            lane=CHECK, size=ModifierSize.FULL, defaults={"fraction": Decimal(1)}
        )
        # 80 points from holder level 1 (10 points) reaches 90, between level 3 (70) and 4 (150).
        self.assertEqual(
            level_share(ModifierSize.FULL, modifier_level=3, holder_level=1),
            points_to_level(90) - 1,
        )

    @given(
        holder_level=st.integers(min_value=0, max_value=TOP_LEVEL),
        tenths=st.integers(min_value=-100, max_value=100),
    )
    def test_levels_and_points_round_trip(self, holder_level: int, tenths: int) -> None:
        levels = Decimal(tenths) / 10
        target = holder_level + levels
        if not -TOP_LEVEL <= target <= TOP_LEVEL:
            return
        points = levels_to_points(levels, holder_level=holder_level)
        share = points_to_level_share(points, holder_level=holder_level)
        narrowest = Decimal(self.table.width(0))
        self.assertLessEqual(abs(share - levels), Decimal(1) / narrowest)


class EvenLadderProperties(HypothesisTestCase):
    """On an evenly spaced table the walk and one width multiplied out agree."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()

    @given(
        holder_level=st.integers(min_value=1, max_value=29),
        tenths=st.integers(min_value=-290, max_value=290),
    )
    def test_levels_to_points_is_levels_times_the_width(
        self, holder_level: int, tenths: int
    ) -> None:
        levels = Decimal(tenths) / 10
        # Level 0 to level 1 is 18 wide on this ladder, so stay on or above level 1.
        if not 1 <= holder_level + levels <= 30:
            return
        width = load_baselines(CHECK).width(holder_level)
        self.assertEqual(
            levels_to_points(levels, holder_level=holder_level),
            round_half_up(levels * Decimal(width)),
        )


class EveryLevelACapabilityCanReachHasARow(HypothesisTestCase):
    """Levels come from authored rows, so a roll can read only a level that has one.

    Spec (``world/magic/services/capability_curve.py``): "power adds levels... as many steps up
    the authored CHECK rows", and a walk that needs a row the CHECK lane lacks raises
    ``ModifierConfigError``. With 10 power per level and a sensitivity of 1, ``10 * m`` power adds
    ``m`` levels, so a grant of level ``k``'s points lands on level ``k + m``'s points. The top of
    the ladder is reachable, and one step past it is an error, never an invented row. The Required
    content probe names a level with no row (#5093, #5350), so staff see the hole before a roll
    reads it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=10)

    @given(
        start=st.integers(min_value=1, max_value=TOP_LEVEL),
        added=st.integers(min_value=0, max_value=TOP_LEVEL + 2),
    )
    @example(start=1, added=TOP_LEVEL - 1)
    @example(start=1, added=TOP_LEVEL)
    def test_power_walks_whole_levels_up_the_rows_and_stops_at_the_top(
        self, start: int, added: int
    ) -> None:
        base = DOUBLING_LADDER[start - 1]

        def raised() -> int:
            return grant_points_from_power(base, power=10 * added, sensitivity=Decimal(1))

        if start + added <= TOP_LEVEL:
            self.assertEqual(raised(), DOUBLING_LADDER[start + added - 1])
        else:
            with self.assertRaises(ModifierConfigError):
                raised()

    @given(
        level=st.integers(min_value=1, max_value=TOP_LEVEL),
        tenths=st.integers(min_value=-100, max_value=10 * TOP_LEVEL),
    )
    @example(level=TOP_LEVEL, tenths=20)
    def test_a_share_of_a_rank_is_points_at_every_level(self, level: int, tenths: int) -> None:
        """A character at the top of the rows still gets a bonus of more than one rank (#6127)."""
        points = own_level_points(tenths, level)
        self.assertEqual((points > 0, points < 0), (tenths > 0, tenths < 0))

    def test_the_probe_finds_no_gap_in_a_complete_ladder(self) -> None:
        result = _probe_check_level_baselines()
        self.assertFalse([each for each in result.missing if each.startswith("level ")])

    @given(hole=st.integers(min_value=1, max_value=TOP_LEVEL - 1))
    def test_the_probe_names_a_level_with_no_row(self, hole: int) -> None:
        ModifierLevelBaseline.objects.get(lane=CHECK, level=hole).delete()
        result = _probe_check_level_baselines()
        self.assertFalse(result.present)
        self.assertIn(f"level {hole}", result.missing)
        with self.assertRaises(ModifierConfigError):
            load_baselines(CHECK).baseline(hole)
