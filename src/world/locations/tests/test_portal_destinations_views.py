"""API tests for GET /api/locations/portal-destinations/ (#2222).

Personal like comfort: only serves a character the requesting account actually plays. These
tests pin the view's auth/ownership envelope and that a locked anchor is invisible to a
stranger. What a traveler is shown is in ``integration_tests/test_keeping_a_house_journeys.py``.
"""

from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
    RoomProfileFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import (
    CharacterTechniqueFactory,
    PortalAnchorFactory,
    PortalAnchorKindFactory,
    TechniqueFactory,
)
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory

PORTAL_DESTINATIONS_URL = "/api/locations/portal-destinations/"


def _make_room(key: str):
    room = ObjectDBFactory(db_key=key, db_typeclass_path="typeclasses.rooms.Room")
    room_profile = RoomProfileFactory(objectdb=room)
    return room, room_profile


class PortalDestinationsApiTest(APITestCase):
    def setUp(self) -> None:
        self.user = AccountFactory()
        self.origin, self.origin_rp = _make_room("Origin")
        self.character = CharacterFactory(location=self.origin)
        self.sheet = CharacterSheetFactory(character=self.character)
        # Wire the account to the character via an active roster tenure so for_account finds it.
        entry = RosterEntryFactory(character_sheet=self.sheet)
        RosterTenureFactory(
            roster_entry=entry,
            player_data=PlayerDataFactory(account=self.user),
        )

    def test_requires_authentication(self) -> None:
        response = self.client.get(PORTAL_DESTINATIONS_URL)
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_no_acting_character_is_404(self) -> None:
        self.client.force_authenticate(user=self.user)
        response = self.client.get(PORTAL_DESTINATIONS_URL)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unowned_character_is_403(self) -> None:
        other_sheet = CharacterSheetFactory()
        self.client.force_authenticate(user=self.user)
        response = self.client.get(PORTAL_DESTINATIONS_URL, HTTP_X_CHARACTER_ID=str(other_sheet.pk))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_locked_anchor_invisible_to_stranger(self) -> None:
        kind = PortalAnchorKindFactory()
        technique = TechniqueFactory(travel_anchor_kind=kind)
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        _dest, dest_rp = _make_room("Locked Room")
        PortalAnchorFactory(room_profile=dest_rp, kind=kind, is_network_open=False)

        self.client.force_authenticate(user=self.user)
        response = self.client.get(PORTAL_DESTINATIONS_URL, HTTP_X_CHARACTER_ID=str(self.sheet.pk))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []
