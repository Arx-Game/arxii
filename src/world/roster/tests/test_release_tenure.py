"""A sheet nobody has put on the roster is not a player's original character (#3996)."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.roster.services.activity import (
    is_original_character,
)


class ProvenanceIsTheOcRuleTests(TestCase):
    def test_sheet_without_entry_is_not_an_original_character(self):
        assert not is_original_character(CharacterSheetFactory())
