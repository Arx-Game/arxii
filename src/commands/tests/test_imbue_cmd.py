"""Tests for ImbueAction's ceremony gate (#1342). The typed line is read through the form and
is typed in ``integration_tests/test_several_resonances_journeys.py``."""

from __future__ import annotations

from unittest.mock import MagicMock

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    ImbuingRitualFactory,
    ThreadFactory,
)
from world.magic.models import PendingRitualEffect


class CmdImbueTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.cr = CharacterResonanceFactory(character_sheet=cls.sheet, balance=100)
        cls.resonance = cls.cr.resonance
        cls.thread = ThreadFactory(owner=cls.sheet, resonance=cls.resonance, name="Ember Thread")
        cls.ritual = ImbuingRitualFactory()

    def setUp(self) -> None:
        self.character = self.sheet.character
        self.character.msg = MagicMock()
        CharacterAnimaFactory(character=self.character.sheet_data)
        # Each test needs a fresh PendingRitualEffect since the action consumes it.
        PendingRitualEffect.objects.get_or_create(character=self.sheet, ritual=self.ritual)

    def test_imbue_fails_without_ceremony(self) -> None:
        """ImbueAction's prerequisite blocks imbuing without the pending effect."""
        from actions.definitions.imbue import ImbueAction

        PendingRitualEffect.objects.filter(character=self.sheet, ritual=self.ritual).delete()
        result = ImbueAction().run(
            actor=self.character,
            thread=self.thread,
            amount=1,
        )
        self.assertFalse(result.success)
        self.assertIn("Rite of Imbuing", result.message)
