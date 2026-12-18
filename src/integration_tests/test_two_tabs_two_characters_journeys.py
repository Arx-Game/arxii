"""A player with two characters open acts as each one from its own tab (#5593).

One account plays Kestrel and Marlow, and Kestrel is its saved selection. Each browser tab
sends its own character in the ``X-Character-ID`` header. The ships page is the page the
player opens here, because each character owns one ship.

Expected values come from ADR-0302 ("two tabs reading as two characters get two answers
from one account", "falls back to the column when absent") and from the maintainer's ruling
on #5593 that a forged header must never act for a character the account does not play.
"""

from __future__ import annotations

from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status
from rest_framework.response import Response

from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import SelectionError
from world.ships.factories import ShipDetailsFactory

SHIPS_URL = "/api/ships/"


class TwoTabsTwoCharactersJourney(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern")
        kestrel = cls.make_player("Kestrel", room=room)
        account = cls.account_of(kestrel)
        marlow = CharacterFactory(db_key="Marlow", location=room)
        marlow_sheet = CharacterSheetFactory(character=marlow)
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=marlow_sheet),
            player_data=account.player_data,
            end_date=None,
        )
        stranger = cls.make_player("Stranger", room=room)

        cls.account_pk = account.pk
        cls.kestrel_pk = kestrel.pk
        cls.marlow_pk = marlow.pk
        cls.stranger_pk = stranger.pk
        cls.kestrel_ship_pk = ShipDetailsFactory(
            building__owner_persona=kestrel.sheet_data.primary_persona
        ).pk
        cls.marlow_ship_pk = ShipDetailsFactory(
            building__owner_persona=marlow_sheet.primary_persona
        ).pk
        flush_cache()

    def ships_as(self, character_id: object | None) -> Response:
        """The ships page as one tab asks for it. ``None`` is a tab with no identity yet."""
        client = self.api(AccountDB.objects.get(pk=self.account_pk))
        if character_id is None:
            return client.get(SHIPS_URL)
        return client.get(SHIPS_URL, headers={"X-Character-ID": str(character_id)})

    def listed(self, response: Response) -> list[int]:
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [row["id"] for row in response.data["results"]]

    def test_each_tab_lists_its_own_characters_ships(self) -> None:
        self.assertEqual(self.listed(self.ships_as(self.marlow_pk)), [self.marlow_ship_pk])
        self.assertEqual(self.listed(self.ships_as(self.kestrel_pk)), [self.kestrel_ship_pk])

    def test_a_tab_with_no_identity_acts_as_the_saved_selection(self) -> None:
        self.assertEqual(self.listed(self.ships_as(None)), [self.kestrel_ship_pk])

    def test_a_header_for_a_character_the_account_does_not_play_is_refused(self) -> None:
        unknown_pk = self.stranger_pk + 100_000
        for character_id in (self.stranger_pk, unknown_pk, "\u00b2"):
            with self.subTest(character_id=character_id):
                response = self.ships_as(character_id)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(response.data["detail"], SelectionError.user_message)
