"""A character's level is read from the sheet level writes clear, after a memory flush too."""

from __future__ import annotations

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.classes.factories import CharacterClassLevelFactory
from world.classes.models import CharacterClassLevel
from world.progression.services.skill_development import get_character_path_level


@tag("regression")
class TheLevelIsReadAfterAMemoryFlush(TestCase):
    def test_a_level_written_after_a_flush_is_read(self) -> None:
        """Regression for #5373. The character's old sheet kept the level read before it."""
        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        CharacterClassLevelFactory(character=sheet, level=2, is_primary=True)
        self.assertEqual(get_character_path_level(character), 2)
        with self.assertNumQueries(0):
            self.assertEqual(get_character_path_level(character), 2)
        held = character.sheet_data
        # A memory flush: later reads load new rows, and the character keeps its old sheet.
        CharacterSheet.flush_instance_cache()
        CharacterClassLevel.flush_instance_cache()

        row = CharacterClassLevel.objects.get(character_id=sheet.pk)
        row.level = 5
        row.save()

        self.assertIs(character.sheet_data, held)
        self.assertEqual(get_character_path_level(character), 5)
