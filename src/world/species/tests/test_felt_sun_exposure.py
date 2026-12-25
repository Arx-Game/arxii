"""felt_sun_exposure component tests with real fixtures (#2846). SQLite tier —
nothing here fires apply_condition/remove_condition (the PG-only DISTINCT ON path)."""

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.constants import TimePhase
from world.species.sun_exposure import felt_sun_exposure


def _day_phase():
    return patch("world.species.sun_exposure.get_ic_phase", return_value=TimePhase.DAY)


class FeltSunExposureMagicTest(TestCase):
    """sun_mitigation ModifierTarget lane (content-repo-owned; absent target reads 0)."""

    def setUp(self):
        self.profile = RoomProfileFactory(is_outdoor=True)
        self.room = self.profile.objectdb
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character

    def test_absent_target_reads_zero(self):
        with _day_phase():
            exposure = felt_sun_exposure(self.character, self.room)
        self.assertEqual(exposure.magic, 0)
