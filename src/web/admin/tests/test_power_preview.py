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

    def test_rank_counts_the_technique_once_and_ties_share_the_better_rank(self) -> None:
        peers = {1: 40.0, 2: 30.4, 3: 29.6, 4: 10.0, 9: 12.0}
        # Technique 9 is itself (its catalog figure is replaced by its with-vow 30);
        # 30.4 and 29.6 round to 30 and tie it, so only 40 is above.
        self.assertEqual(power_preview.catalog_rank(9, 30, peers), (2, 5))
        self.assertEqual(power_preview.catalog_rank(7, 30, peers), (2, 6))
