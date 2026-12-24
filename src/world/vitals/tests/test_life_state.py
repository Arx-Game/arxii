"""Marking a character with no vitals dead changes nothing."""

from django.test import TestCase

from world.character_sheets.types import LifecycleState
from world.vitals.services import _mark_dead


class LifeStateTests(TestCase):
    def test_mark_dead_without_vitals_is_noop(self) -> None:
        """No vitals row: _mark_dead returns early and never touches lifecycle."""
        from world.character_sheets.factories import CharacterSheetFactory

        sheet = CharacterSheetFactory()
        _mark_dead(sheet)
        sheet.refresh_from_db()
        self.assertEqual(sheet.lifecycle_state, LifecycleState.ALIVE)
