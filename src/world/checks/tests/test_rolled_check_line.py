"""A roll that no stored row holds still returns its own line every time (#5373)."""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.serializers import rolled_check_line
from world.checks.test_helpers import make_check_result


@tag("regression")
class RolledCheckLineRegressionTests(TestCase):
    def test_two_rolls_return_two_different_lines(self) -> None:
        """Regression for #5373."""
        sheet = CharacterSheetFactory()
        first = rolled_check_line(make_check_result(2), sheet)
        second = rolled_check_line(make_check_result(-2), sheet)

        self.assertEqual(first["success_level"], 2)
        self.assertEqual(second["success_level"], -2)
        self.assertNotEqual(first["success_level_name"], second["success_level_name"])
