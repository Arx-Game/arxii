"""The wording of a technique's rank in a builder's power preview (#4930)."""

from django.test import SimpleTestCase

from web.admin.authoring import power_preview


class RankWordingTests(SimpleTestCase):
    def test_ordinals(self) -> None:
        cases = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 11: "11th", 12: "12th", 13: "13th"}
        cases |= {21: "21st", 22: "22nd", 23: "23rd", 101: "101st", 111: "111th"}
        for number, text in cases.items():
            with self.subTest(number=number):
                self.assertEqual(power_preview.ordinal(number), text)
