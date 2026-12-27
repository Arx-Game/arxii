"""A modifier the value table cannot size shows no size word (#5373)."""

from django.test import SimpleTestCase, tag

from world.checks.display import modifier_lines
from world.checks.modifier_values import ValueTable
from world.checks.types import ModifierContribution


class ModifierSizeWordTests(SimpleTestCase):
    @tag("regression")
    def test_a_modifier_with_no_size_fraction_has_no_size_word(self) -> None:
        """Regression for #5373. The row read "Minor" when no size had a worth."""
        row = ModifierContribution(source_kind="<kind>", source_label="<A source>", value=5)

        [line] = modifier_lines([row], roller_level=3, table=ValueTable())

        self.assertEqual(line.label, "<A source>")
        self.assertEqual(line.size, "")
        self.assertEqual(line.direction, "bonus")
