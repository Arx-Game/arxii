"""Tests for garble_text + comprehension services (#2993)."""

from django.test import SimpleTestCase

from world.species.language_services import garble_text


class GarbleTextTest(SimpleTestCase):
    TEXT = "the caravan leaves at dawn through the salt gate"

    def test_empty_text(self) -> None:
        self.assertEqual(garble_text("", 0.5), "...")
