"""Fuzz: how a pile of modifiers counts, and the size word each one reads (#4594, #5373).

The owner's rule for a pile (#4551 decision 1, ADR-4594-A):

    Each further modifier of a tapered kind counts 7/8 of the one before it, never below 2/3,
    bonuses and penalties apart, the largest first. The character's own standing (effort, a roll
    modifier, a capability) and a vow's step are never tapered. A kind with no rule is a plain
    sum.

A roll already counts a capability and a roll modifier by itself, so the part of the pile a
caller adds to a roll leaves those two out (#4453). What is stored for each modifier is a whole
number, and the stored numbers add up to what the roll counted.

The shares below are those fractions written out, never read back from ``TaperRule``.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import SimpleTestCase as HypothesisTestCase

from world.checks.constants import ModifierSize, ModifierSourceKind
from world.checks.display import modifier_lines
from world.checks.modifier_values import BaselineTable, ValueTable
from world.checks.types import ModifierBreakdown, ModifierContribution, TaperRule

CONDITION = ModifierSourceKind.CONDITION
EQUIPMENT = ModifierSourceKind.EQUIPMENT
TAPERED = (CONDITION, EQUIPMENT)
OWN_STANDING = (
    ModifierSourceKind.EFFORT,
    ModifierSourceKind.CAPABILITY,
    ModifierSourceKind.ROLLMOD,
)
#: The kinds a roll counts by itself.
COUNTED_BY_THE_ROLL = (ModifierSourceKind.CAPABILITY, ModifierSourceKind.ROLLMOD)

TWO_THIRDS = Decimal("0.6667")
LIGHT = TaperRule(ratio=Decimal("0.875"), floor=TWO_THIRDS)
#: 1, 7/8, 49/64 and 343/512; the next power, 0.586, is under two thirds.
SHARES = (Decimal(1), Decimal("0.875"), Decimal("0.765625"), Decimal("0.669921875"))

#: One modifier: its kind, its value, and how many tenths of it are a vow's step.
Row = tuple[str, int, int]
rows = st.lists(
    st.tuples(
        st.sampled_from(TAPERED + OWN_STANDING),
        st.integers(min_value=-60, max_value=60),
        st.sampled_from((0, 0, 0, 5, 10)),
    ),
    max_size=12,
)


def _pile(drawn: list[Row], *, tapered: bool = True) -> ModifierBreakdown:
    return ModifierBreakdown(
        contributions=[
            ModifierContribution(
                source_kind=kind,
                source_label=f"<{index}>",
                value=value,
                vow_part=int(value * vow_tenths / 10),
            )
            for index, (kind, value, vow_tenths) in enumerate(drawn)
        ],
        tapers=dict.fromkeys(TAPERED, LIGHT) if tapered else {},
    )


def _by_the_rule(drawn: list[Row]) -> int:
    """What the pile is worth, worked from the owner's sentences."""
    piles: dict[tuple[str, bool], list[int]] = defaultdict(list)
    worth = Decimal(0)
    for kind, value, vow_tenths in drawn:
        if kind not in TAPERED:
            worth += value
            continue
        vow = int(value * vow_tenths / 10)
        worth += vow
        piles[kind, value > 0].append(value - vow)
    for pile in piles.values():
        for position, value in enumerate(sorted(pile, key=abs, reverse=True)):
            worth += value * (SHARES[position] if position < len(SHARES) else TWO_THIRDS)
    return int(worth.to_integral_value(rounding=ROUND_HALF_UP))


class EachExtraModifierCountsALittleLess(HypothesisTestCase):
    def test_the_shares_fall_by_seven_eighths_to_a_floor_of_two_thirds(self) -> None:
        self.assertEqual(
            [LIGHT.weight(position) for position in range(6)], [*SHARES, TWO_THIRDS, TWO_THIRDS]
        )

    @given(drawn=rows)
    # A smaller one drawn first still counts second: 20 and 3.5 are 24, and 4 and 17.5 are 22.
    @example(drawn=[(CONDITION, 4, 0), (CONDITION, 20, 0)])
    @example(drawn=[(CONDITION, 10, 0)])
    def test_a_pile_is_worth_what_the_owners_rule_gives(self, drawn: list[Row]) -> None:
        self.assertEqual(_pile(drawn).total, _by_the_rule(drawn))

    def test_the_largest_counts_whole_and_the_smaller_one_less(self) -> None:
        pile = _pile([(CONDITION, 4, 0), (CONDITION, 20, 0)])
        self.assertEqual([row.counted for row in pile.counted()], [Decimal("3.5"), Decimal(20)])

    def test_ten_equal_buffs_are_worth_seventy_three(self) -> None:
        """The spec's own figure: ten +10 buffs count 73, not 100 (#4594)."""
        pile = _pile([(CONDITION, 10, 0)] * 10)
        self.assertEqual(pile.total, 73)
        counted = [row.counted for row in pile.counted()]
        self.assertEqual(counted[:2], [Decimal(10), Decimal("8.75")])
        self.assertGreaterEqual(min(counted), Decimal("6.667"), "each still adds two thirds")

    def test_what_is_never_tapered_together_counts_in_full(self) -> None:
        effort, rollmod = ModifierSourceKind.EFFORT, ModifierSourceKind.ROLLMOD
        for what, drawn, total in (
            # 10 and 8.75 on each side, which cancel.
            ("bonuses and penalties", [(CONDITION, 10, 0), (CONDITION, -10, 0)] * 2, 0),
            ("two kinds", [(CONDITION, 10, 0), (EQUIPMENT, 10, 0)], 20),
            ("her own standing", [(effort, 10, 0), (effort, 10, 0), (rollmod, 5, 0)], 25),
            # 6 of 16 is the vow's: the pile is 10 and 8.75, and the vow's 6 rides on top.
            ("a vow's part", [(CONDITION, 10, 0), (CONDITION, 16, 4)], 25),
        ):
            with self.subTest(what):
                self.assertEqual(_pile(drawn).total, total)

    @given(drawn=rows)
    @example(drawn=[(CONDITION, 10, 0)] * 10)
    @example(drawn=[(CONDITION, -4, 0), (ModifierSourceKind.ROLLMOD, 2, 0)])
    def test_with_no_rules_a_pile_is_a_plain_sum(self, drawn: list[Row]) -> None:
        pile = _pile(drawn, tapered=False)
        self.assertEqual(pile.total, sum(value for _, value, _ in drawn))

    @given(drawn=rows)
    # 18.75 and the capability's 7: 26 in all, and the caller adds 19.
    @example(drawn=[(CONDITION, 10, 0), (CONDITION, 10, 0), (ModifierSourceKind.CAPABILITY, 7, 0)])
    def test_the_part_a_caller_adds_leaves_out_what_the_roll_counts_itself(
        self, drawn: list[Row]
    ) -> None:
        fed = [row for row in drawn if row[0] not in COUNTED_BY_THE_ROLL]
        self.assertEqual(_pile(drawn).extra_modifiers_total, _by_the_rule(fed))
        self.assertEqual(_pile(drawn).total, _by_the_rule(drawn))

    @given(drawn=rows)
    @example(
        drawn=[(CONDITION, 10, 0)] * 10
        + [(CONDITION, -7, 0)] * 2
        + [(ModifierSourceKind.EFFORT, 3, 0)]
    )
    def test_the_stored_numbers_add_up_to_what_the_roll_counted(self, drawn: list[Row]) -> None:
        """Each stored row is a whole number within a point of what it counted for."""
        pile = _pile(drawn)
        stored = pile.counted_values()

        self.assertEqual(sum(stored), pile.total)
        for value, counted, (kind, authored, _) in zip(stored, pile.counted(), drawn, strict=True):
            self.assertIsInstance(value, int)
            self.assertLess(abs(value - counted.counted), 1)
            if kind not in TAPERED:
                self.assertEqual(value, authored)


#: One level is 10 points wide, so a size's worth is its fraction of 10.
WORTHS = {
    ModifierSize.MINOR: 1,
    ModifierSize.MODERATE: 3,
    ModifierSize.LARGE: 5,
    ModifierSize.FULL: 10,
}
WORTH_TABLE = ValueTable(
    fractions={size: Decimal(worth) / 10 for size, worth in WORTHS.items()},
    baselines=BaselineTable(levels=(1, 2, 3, 4), baselines=(10, 20, 30, 40)),
)


class AModifierReadsAsASizeWord(HypothesisTestCase):
    """A player reads a size and a direction, never a number (#5373)."""

    @given(
        value=st.integers(min_value=-30, max_value=30),
        own_size=st.sampled_from((None, *WORTHS)),
        roller_level=st.integers(min_value=0, max_value=3),
        sized_table=st.booleans(),
    )
    @example(value=2, own_size=None, roller_level=3, sized_table=True)
    @example(value=0, own_size=ModifierSize.LARGE, roller_level=3, sized_table=True)
    @example(value=0, own_size=None, roller_level=3, sized_table=False)
    @example(value=-5, own_size=None, roller_level=3, sized_table=False)
    @example(value=5, own_size=ModifierSize.LARGE, roller_level=3, sized_table=False)
    @example(value=2, own_size=ModifierSize.FULL, roller_level=3, sized_table=True)
    @example(value=5, own_size=None, roller_level=3, sized_table=True)
    def test_its_own_size_else_the_nearest_and_the_smaller_on_a_tie(
        self, value: int, own_size: ModifierSize | None, roller_level: int, sized_table: bool
    ) -> None:
        lines = modifier_lines(
            [
                ModifierContribution(
                    source_kind=CONDITION, source_label="<source>", value=value, size=own_size
                )
            ],
            roller_level=roller_level,
            table=WORTH_TABLE if sized_table else ValueTable(),
        )

        if value == 0:
            self.assertEqual(lines, [], "a modifier that counted for nothing is left off")
            return
        [line] = lines
        self.assertEqual(line.label, "<source>")
        self.assertEqual(line.direction, "bonus" if value > 0 else "penalty")
        if own_size is not None:
            self.assertEqual(line.size, own_size.label)
        elif not sized_table:
            self.assertEqual(line.size, "", "a table with no sizes gives no size word")
        else:
            gaps = {size: abs(abs(value) - worth) for size, worth in WORTHS.items()}
            nearest = [size for size, gap in gaps.items() if gap == min(gaps.values())]
            self.assertEqual(line.size, nearest[0].label)
