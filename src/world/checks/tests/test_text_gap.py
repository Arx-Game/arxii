"""The gap in a check's text form is written one way (#5373)."""

from django.test import SimpleTestCase, tag

from world.checks.text import check_head, format_gap


class GapTextTests(SimpleTestCase):
    @tag("regression")
    def test_a_gap_of_zero_has_no_sign(self) -> None:
        """Regression for #5373. The text form read "(+0)" where the card reads "(0)"."""
        self.assertEqual(format_gap(0), "0")
        self.assertEqual(check_head("Athletics", "Hard", 0), "[Athletics · Hard (0)]")

    def test_a_gap_above_or_below_zero_carries_its_sign(self) -> None:
        self.assertEqual(format_gap(2), "+2")
        self.assertEqual(format_gap(-3), "-3")
        self.assertEqual(check_head("Athletics", "Daunting", -2), "[Athletics · Daunting (-2)]")

    def test_a_head_with_no_word_is_the_bare_name(self) -> None:
        self.assertEqual(check_head("Athletics", None, None), "[Athletics]")
