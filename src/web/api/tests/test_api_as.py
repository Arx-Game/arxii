"""``api_as`` refuses a character nobody plays (#5683).

Without the refusal the request would go out signed out, and a test that expects a refusal
would pass for the wrong reason.
"""

from django.test import TestCase
from django.utils import timezone

from web.api.test_helpers import ApiClientMixin
from world.roster.factories import RosterEntryFactory, RosterTenureFactory


class ApiAsNeedsAPlayerTests(ApiClientMixin, TestCase):
    def test_a_character_nobody_plays_is_an_error(self) -> None:
        """One who never had a player, and one whose player has left."""
        never_played = RosterEntryFactory()
        left = RosterEntryFactory()
        RosterTenureFactory(roster_entry=left, end_date=timezone.now())

        for why, entry in (("never played", never_played), ("player left", left)):
            character = entry.character_sheet.character
            with (
                self.subTest(why),
                self.assertRaisesMessage(ValueError, f"Nobody plays {character.key}"),
            ):
                self.api_as(character)
