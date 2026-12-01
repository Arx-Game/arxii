"""Tests for OnlineCharacterSearchAPIView (GET /api/characters/online/).

Regression for #5363: a logged-in player's request to the online character list
answered 500, because the view asked RosterEntry for a ``character`` field it does
not have. These tests call the endpoint through the test client as a logged-in
account whose connection flag is set, the same state Evennia writes on login, and
do not mock the connected-accounts lookup.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    TenureDisplaySettingsFactory,
)


@tag("regression")
class OnlineCharacterSearchRegressionTests(TestCase):
    """Regression for #5363: the online list answers 200 with the connected player's characters."""

    URL = "/api/characters/online/"

    def setUp(self) -> None:
        # ObjectDB rows are identity-mapped and cannot be deep-copied by setUpTestData,
        # so the character and account are created per test here.
        self.account = AccountFactory(username="online-search-player")
        self.account.is_connected = True
        self.account.save()
        self.player_data = PlayerDataFactory(account=self.account)
        character = CharacterFactory(db_key="Bob")
        entry = RosterEntryFactory(character_sheet__character=character)
        tenure = RosterTenureFactory(roster_entry=entry, player_data=self.player_data)
        TenureDisplaySettingsFactory(tenure=tenure)

    def test_connected_player_gets_their_online_characters(self) -> None:
        self.client.force_login(self.account)
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"value": "Bob", "label": "Bob"}])

    def test_search_term_narrows_the_online_characters(self) -> None:
        self.client.force_login(self.account)
        response = self.client.get(self.URL, {"search": "Bo"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"value": "Bob", "label": "Bob"}])
        response = self.client.get(self.URL, {"search": "Zed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_a_character_whose_tenure_ended_is_not_listed(self) -> None:
        """Regression for #5363. A connected player's ended tenure still listed its character."""
        from datetime import timedelta

        from django.utils import timezone

        old = CharacterFactory(db_key="Oldname")
        entry = RosterEntryFactory(character_sheet__character=old)
        RosterTenureFactory(
            roster_entry=entry,
            player_data=self.player_data,
            end_date=timezone.now() - timedelta(days=1),
        )
        self.client.force_login(self.account)
        response = self.client.get(self.URL)
        self.assertEqual(response.json(), [{"value": "Bob", "label": "Bob"}])
