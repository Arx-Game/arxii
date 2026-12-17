"""A modifier the value table cannot size shows no size word (#5373)."""

from decimal import Decimal

from django.test import SimpleTestCase, tag

from world.checks.constants import ModifierSize
from world.checks.display import modifier_lines
from world.checks.modifier_values import BaselineTable, ValueTable
from world.checks.types import ModifierContribution


def _row(value: int, size: int | None = None) -> ModifierContribution:
    return ModifierContribution(
        source_kind="<kind>", source_label="<A source>", value=value, size=size
    )


class ModifierSizeWordTests(SimpleTestCase):
    @tag("regression")
    def test_a_modifier_with_no_size_fraction_has_no_size_word(self) -> None:
        """Regression for #5373. The row read "Minor" when no size had a worth."""
        [line] = modifier_lines([_row(5)], roller_level=3, table=ValueTable())

        self.assertEqual(line.label, "<A source>")
        self.assertEqual(line.size, "")
        self.assertEqual(line.direction, "bonus")

    def test_a_penalty_with_no_size_fraction_keeps_its_direction(self) -> None:
        [line] = modifier_lines([_row(-5)], roller_level=3, table=ValueTable())

        self.assertEqual((line.size, line.direction), ("", "penalty"))

    def test_a_modifier_that_counted_for_nothing_is_left_off(self) -> None:
        self.assertEqual(modifier_lines([_row(0)], roller_level=3, table=ValueTable()), [])

    def test_a_modifier_with_its_own_size_reads_as_that_size(self) -> None:
        [line] = modifier_lines([_row(5, ModifierSize.LARGE)], roller_level=3, table=ValueTable())

        self.assertEqual(line.size, ModifierSize.LARGE.label)

    def test_an_unsized_modifier_reads_as_the_nearest_size(self) -> None:
        table = ValueTable(
            fractions={ModifierSize.MINOR: Decimal("0.1"), ModifierSize.LARGE: Decimal("0.5")},
            baselines=_flat_baselines(),
        )
        [line] = modifier_lines([_row(5)], roller_level=3, table=table)

        self.assertEqual(line.size, ModifierSize.LARGE.label)


def _flat_baselines() -> BaselineTable:
    return BaselineTable(levels=(1, 2, 3, 4), baselines=(0, 10, 20, 30))
