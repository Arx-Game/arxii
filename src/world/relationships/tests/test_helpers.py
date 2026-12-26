"""Tests for relationship helper functions (#3957: mutual Mentor/Student tier)."""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.relationships.helpers import get_relationship_tier


class GetRelationshipTierTests(TestCase):
    """Tests for get_relationship_tier."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # bare ObjectDB characters with no CharacterSheet -- for no-sheet edge cases
        cls.char_a = CharacterFactory()
        cls.char_b = CharacterFactory()
        # Characters that have CharacterSheets (needed for relationship lookups)
        cls.sheet_a = CharacterSheetFactory()
        cls.sheet_b = CharacterSheetFactory()

    def test_returns_zero_without_relationship(self) -> None:
        """Returns 0 when no relationship exists between the characters."""
        self.assertEqual(get_relationship_tier(self.sheet_a.character, self.sheet_b.character), 0)

    def test_returns_zero_when_character_has_no_sheet(self) -> None:
        """Returns 0 when a character has no CharacterSheet attached."""
        self.assertEqual(get_relationship_tier(self.char_a, self.char_b), 0)
