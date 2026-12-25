"""Tests for CharacterXP models."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.progression.models import CharacterXP


class CharacterXPModelTest(TestCase):
    """Test CharacterXP model."""

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character

    def test_create_locked_xp(self):
        """Test creating locked (non-transferable) XP record."""
        xp = CharacterXP.objects.create(
            character=self.sheet,
            total_earned=30,
            total_spent=0,
            transferable=False,
        )
        assert xp.current_available == 30
        assert xp.transferable is False

    def test_create_unlocked_xp(self):
        """Test creating unlocked (transferable) XP record."""
        xp = CharacterXP.objects.create(
            character=self.sheet,
            total_earned=50,
            total_spent=10,
            transferable=True,
        )
        assert xp.current_available == 40
        assert xp.transferable is True
