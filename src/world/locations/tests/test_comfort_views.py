"""API tests for GET /api/locations/comfort/ (#1522).

The per-character comfort read is personal: it requires auth and only serves the tab's own
character. What it says is in ``integration_tests/test_gift_substance_journeys.py``.
"""

from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)

COMFORT_URL = "/api/locations/comfort/"


class ComfortSummaryApiTest(APITestCase):
    def setUp(self) -> None:
        self.user = AccountFactory()
        # Wire the account to the character via an active roster tenure so for_account finds it.
        entry = RosterEntryFactory(character_sheet=CharacterSheetFactory())
        RosterTenureFactory(
            roster_entry=entry,
            player_data=PlayerDataFactory(account=self.user),
        )

    def test_requires_authentication(self) -> None:
        response = self.client.get(COMFORT_URL)
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_no_acting_character_is_404(self) -> None:
        self.client.force_authenticate(user=self.user)
        assert self.client.get(COMFORT_URL).status_code == status.HTTP_404_NOT_FOUND

    def test_unowned_character_is_403(self) -> None:
        other_sheet = CharacterSheetFactory()
        self.client.force_authenticate(user=self.user)
        response = self.client.get(COMFORT_URL, HTTP_X_CHARACTER_ID=str(other_sheet.pk))
        assert response.status_code == status.HTTP_403_FORBIDDEN
