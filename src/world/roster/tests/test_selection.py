"""A selection left on a character the player no longer holds (#5288)."""

from __future__ import annotations

from django.test import TestCase, tag
from django.utils import timezone

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)
from world.roster.models import RosterTenure
from world.roster.services.selection import (
    selected_character,
    set_selected_entry,
)


def _entry_for(player_data):
    """Create a RosterEntry with a current active tenure for player_data —
    i.e. one of the account's "own current entries" per get_available_characters."""
    character = CharacterFactory()
    sheet = CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(player_data=player_data, roster_entry=entry)
    return entry


class SelectionOfAnEndedTenureTests(TestCase):
    @tag("regression")
    def test_selection_of_an_ended_tenure_is_no_character(self):
        """Regression for #5288. A selection left on an entry whose tenure has ended
        names no character, so the next player's character is never acted as."""
        player = PlayerDataFactory()
        entry = _entry_for(player)
        set_selected_entry(player, entry)
        tenure = RosterTenure.objects.get(player_data=player, roster_entry=entry)
        tenure.end_date = timezone.now()
        tenure.save()

        self.assertIsNone(selected_character(player.account))
