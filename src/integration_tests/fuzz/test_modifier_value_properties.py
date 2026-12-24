"""Fuzz: what a sized modifier is worth, and the numbers the seeds give it (#5093, #4747).

The rules, from ADR-5093 and the docstrings of ``world.checks.modifier_values``:

- a modifier is worth its size's fraction of one level's width, at the level it applies at;
- a nonzero fraction is worth at least 1 point, and a debuff keeps its sign;
- a row staff write for exactly one level and size replaces that one number and no other;
- a source with no size, no level or no fraction has no table value, so it keeps its flat one;
- a vow moves a modifier some tenths of the way to the next size up, read from the fractions
  alone, and a debuff's step is a further penalty.

The ladder here is the standard one, 18 points at level 1 and 8 more each level, so every level is
8 points wide. A penalty is measured on the level below, and below level 1 that is the 18 points of
level 1 itself. How a fraction walks an uneven ladder is ``test_level_curve_properties``.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import (
    SimpleTestCase as HypothesisSimpleTestCase,
    TestCase as HypothesisTestCase,
)

from world.checks.constants import ModifierLane, ModifierSize
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_models import ModifierLevelBaseline, ModifierSizeFraction, ModifierValue
from world.checks.modifier_values import BaselineTable, ValueTable, load_value_table
from world.seeds.modifier_values import seed_modifier_value_tables

WIDTH = 8
WIDTH_BELOW_LEVEL_ONE = 18
STANDARD_LADDER = BaselineTable(
    levels=tuple(range(1, 31)), baselines=tuple(18 + WIDTH * n for n in range(30))
)
SIZES = tuple(ModifierSize)
#: The sizes a vow steps between, smallest first (``VOW_STEP_ANCHORS``).
ANCHORS = (
    ModifierSize.MINOR,
    ModifierSize.MODERATE,
    ModifierSize.LARGE,
    ModifierSize.MAJOR,
    ModifierSize.FULL,
)
FRACTIONS = {
    ModifierSize.MINOR: Decimal("0.125"),
    ModifierSize.MODERATE: Decimal("0.25"),
    ModifierSize.LARGE: Decimal("0.5"),
    ModifierSize.MAJOR: Decimal("0.75"),
    ModifierSize.FULL: Decimal(1),
}

levels = st.integers(min_value=1, max_value=28)
authored_values = st.integers(min_value=-30, max_value=30)


def _half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


class ASizeIsAShareOfALevel(HypothesisSimpleTestCase):
    @given(
        level=levels,
        thousandths=st.integers(min_value=0, max_value=1000),
        authored=authored_values,
    )
    # Large at level 11 is half of 8; 0.04 of 8 rounds to nothing and still counts 1.
    @example(level=11, thousandths=500, authored=-3)
    @example(level=4, thousandths=40, authored=-5)
    @example(level=4, thousandths=0, authored=5)
    @example(level=1, thousandths=500, authored=-3)
    @example(level=11, thousandths=125, authored=3)
    @example(level=11, thousandths=1000, authored=3)
    @example(level=4, thousandths=40, authored=5)
    def test_a_modifier_is_worth_its_fraction_of_the_width_and_keeps_its_sign(
        self, level: int, thousandths: int, authored: int
    ) -> None:
        fraction = Decimal(thousandths) / 1000
        table = ValueTable(fractions={ModifierSize.LARGE: fraction}, baselines=STANDARD_LADDER)
        worth = max(1, _half_up(fraction * WIDTH)) if fraction else 0

        self.assertEqual(table.value(level, ModifierSize.LARGE), worth)
        signed = table.signed_value(authored, level, ModifierSize.LARGE)
        if authored == 0:
            self.assertIsNone(signed)
        elif authored > 0:
            self.assertEqual(signed, worth)
        else:
            below = WIDTH_BELOW_LEVEL_ONE if level == 1 else WIDTH
            self.assertEqual(signed, -max(1, _half_up(fraction * below)) if fraction else 0)

    def test_the_width_is_the_step_up_from_the_modifiers_own_level(self) -> None:
        """Level 1 is 20 wide here and level 2 is 10; nothing stands in for a missing row."""
        uneven = ValueTable(
            fractions=FRACTIONS, baselines=BaselineTable(levels=(1, 2, 3), baselines=(10, 30, 40))
        )
        self.assertEqual(uneven.value(1, ModifierSize.LARGE), 10)
        self.assertEqual(uneven.value(2, ModifierSize.LARGE), 5)
        for unwritten in (3, 9):  # the top row has no step up, and level 9 has no row
            with self.subTest(level=unwritten), self.assertRaises(ModifierConfigError):
                uneven.value(unwritten, ModifierSize.LARGE)

    @given(
        level=levels,
        size=st.sampled_from(ANCHORS),
        other_level=levels,
        other_size=st.sampled_from(ANCHORS),
        written=st.integers(min_value=0, max_value=50),
    )
    @example(
        level=11,
        size=ModifierSize.LARGE,
        other_level=12,
        other_size=ModifierSize.LARGE,
        written=9,
    )
    @example(
        level=1,
        size=ModifierSize.LARGE,
        other_level=2,
        other_size=ModifierSize.LARGE,
        written=3,
    )
    @example(
        level=6,
        size=ModifierSize.LARGE,
        other_level=6,
        other_size=ModifierSize.FULL,
        written=10,
    )
    def test_a_written_row_replaces_exactly_its_own_level_and_size(
        self,
        level: int,
        size: ModifierSize,
        other_level: int,
        other_size: ModifierSize,
        written: int,
    ) -> None:
        table = ValueTable(
            overrides={(level, size): written}, fractions=FRACTIONS, baselines=STANDARD_LADDER
        )

        self.assertEqual(table.value(level, size), written)
        self.assertEqual(table.signed_value(1, level, size), written)
        self.assertEqual(table.signed_value(-1, level, size), -written)
        if (other_level, other_size) != (level, size):
            self.assertEqual(
                table.value(other_level, other_size), _half_up(FRACTIONS[other_size] * WIDTH)
            )

    @given(
        authored=authored_values,
        level=st.one_of(st.none(), levels),
        size=st.sampled_from((None, *SIZES)),
    )
    @example(authored=-3, level=11, size=ModifierSize.MINOR)
    def test_a_source_the_table_cannot_size_keeps_its_flat_value(
        self, authored: int, level: int | None, size: ModifierSize | None
    ) -> None:
        only_large = ValueTable(
            fractions={ModifierSize.LARGE: Decimal("0.5")}, baselines=STANDARD_LADDER
        )
        if level is not None and size is not None:
            self.assertEqual(
                only_large.value(level, size), 4 if size == ModifierSize.LARGE else None
            )
        sized = authored != 0 and level is not None and size == ModifierSize.LARGE
        self.assertEqual(only_large.signed_value(authored, level, size) is not None, sized)

    def test_a_lane_with_no_ladder_is_a_configuration_error(self) -> None:
        with self.assertRaises(ModifierConfigError):
            ValueTable(fractions=FRACTIONS).value(4, ModifierSize.LARGE)
        with self.assertRaises(ModifierConfigError):
            BaselineTable(lane=ModifierLane.STAT).baseline(3)

    @given(
        authored=authored_values,
        level=levels,
        position=st.integers(min_value=0, max_value=len(ANCHORS) - 1),
        tenths=st.integers(min_value=0, max_value=10),
        written=st.one_of(st.none(), st.integers(min_value=1, max_value=50)),
    )
    # Large to Major at full strength is a quarter of 8; three tenths of it round to 1.
    @example(authored=4, level=11, position=2, tenths=10, written=9)
    @example(authored=-4, level=11, position=2, tenths=10, written=None)
    @example(authored=4, level=11, position=2, tenths=3, written=None)
    @example(authored=4, level=11, position=2, tenths=5, written=None)
    @example(authored=4, level=11, position=2, tenths=10, written=None)
    @example(authored=4, level=11, position=4, tenths=10, written=None)
    def test_a_vow_moves_a_modifier_part_of_the_way_to_the_next_size(
        self, authored: int, level: int, position: int, tenths: int, written: int | None
    ) -> None:
        size = ANCHORS[position]
        table = ValueTable(
            overrides={} if written is None else {(level, size): written},
            fractions=FRACTIONS,
            baselines=STANDARD_LADDER,
        )
        if authored == 0 or position == len(ANCHORS) - 1:
            expected = 0  # nothing to move, or no fraction above the top size on this lane
        else:
            gap = FRACTIONS[ANCHORS[position + 1]] - FRACTIONS[size]
            expected = _half_up(gap * WIDTH * tenths / 10) * (1 if authored > 0 else -1)

        self.assertEqual(table.vow_step(authored, level, size, tenths), expected)

    def test_a_vow_has_nowhere_to_move_a_size_when_the_next_has_no_fraction(self) -> None:
        only_large = ValueTable(
            fractions={ModifierSize.LARGE: Decimal("0.5")}, baselines=STANDARD_LADDER
        )
        self.assertEqual(only_large.vow_step(4, 11, ModifierSize.LARGE, 10), 0)


#: What a Large modifier was worth on each lane's example ladder before values were derived
#: (``world/seeds/modifier_values.py``), at these levels.
LADDER_LEVELS = (1, 6, 11, 16, 21, 26)
LARGE_LADDERS = {
    ModifierLane.TO_HIT: (3, 10, 16, 23, 30, 36),
    ModifierLane.STAT: (3, 10, 16, 23, 30, 36),
    ModifierLane.DAMAGE: (2, 4, 6, 8, 10, 12),
    ModifierLane.PARTIAL_PROTECTION: (5, 8, 10, 13, 16, 20),
}


class TheSeededLanesKeepTheirLadders(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_modifier_value_tables()

    def test_a_large_modifier_lands_within_a_point_of_its_ladder(self) -> None:
        for lane, ladder in LARGE_LADDERS.items():
            table = load_value_table(lane)
            for level, old in zip(LADDER_LEVELS, ladder, strict=True):
                with self.subTest(lane=lane, level=level):
                    self.assertLessEqual(abs(table.value(level, ModifierSize.LARGE) - old), 1)

    def test_a_check_modifiers_worths_are_the_published_ones(self) -> None:
        """Large is 4 at every level; at level 11 each size is worth its percent of 8 points."""
        table = load_value_table(ModifierLane.CHECK)
        for level in LADDER_LEVELS:
            with self.subTest(level=level):
                self.assertEqual(table.value(level, ModifierSize.LARGE), 4)
        self.assertEqual(
            [table.value(11, size) for size in SIZES], [1, 1, 1, 1, 1, 2, 3, 4, 6, 8, 12, 16, 24]
        )

    @settings(max_examples=30)
    @given(level=levels, size=st.sampled_from(SIZES))
    @example(level=11, size=ModifierSize.TRACE)
    @example(level=11, size=ModifierSize.MINOR)
    @example(level=11, size=ModifierSize.LARGE)
    def test_a_check_modifier_is_its_named_percent_of_a_level_at_every_level(
        self, level: int, size: ModifierSize
    ) -> None:
        """A size's value is its nominal percent of a level (#5424), so Large is half of 8."""
        share = Decimal("12.5") if size == ModifierSize.MINOR else Decimal(size.value)
        # The ladder ends at level 30 and a Massive modifier reaches three levels up.
        level = min(level, 27)
        self.assertEqual(
            load_value_table(ModifierLane.CHECK).value(level, size),
            max(1, _half_up(share * WIDTH / 100)),
        )

    def test_the_seeds_write_fractions_for_every_size_and_no_fixed_numbers(self) -> None:
        self.assertFalse(ModifierValue.objects.exists())
        for lane in (ModifierLane.CHECK, *LARGE_LADDERS):
            with self.subTest(lane=lane):
                sizes = ModifierSizeFraction.objects.filter(lane=lane).values_list(
                    "size", flat=True
                )
                self.assertEqual(set(sizes), set(SIZES))
                rows = ModifierLevelBaseline.objects.filter(lane=lane).values_list(
                    "level", flat=True
                )
                self.assertEqual(sorted(rows), list(range(1, 31)))
