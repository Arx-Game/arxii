"""Tests for the PlaceSerializer's viewer_is_present field (#2156)."""

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
    RoomProfileFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import PlaceFactory, PlacePresenceFactory


class PlaceViewerIsPresentTests(APITestCase):
    """GET /api/places/?room=<room.id> reports whether the viewer's persona is present."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        cls.account = AccountFactory()
        cls.character = CharacterFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        self.room = ObjectDBFactory(
            db_key="Tavern",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.character.location = self.room
        self.client.force_authenticate(user=self.account)
        self.client.credentials(HTTP_X_CHARACTER_ID=str(self.character.pk))
        self.url = reverse("place-list")

    def test_viewer_is_present_true_when_persona_has_presence(self) -> None:
        place = PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Bar")
        PlacePresenceFactory(place=place, persona=self.persona)

        response = self.client.get(self.url, {"room": self.room.pk})

        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]
        assert len(results) == 1
        assert results[0]["viewer_is_present"] is True

    def test_viewer_is_present_false_when_no_presence(self) -> None:
        PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Corner")

        response = self.client.get(self.url, {"room": self.room.pk})

        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]
        assert len(results) == 1
        assert results[0]["viewer_is_present"] is False

    def test_unauthenticated_request_is_rejected(self) -> None:
        self.client.force_authenticate(user=None)
        PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Bar")

        response = self.client.get(self.url, {"room": self.room.pk})

        assert response.status_code in {
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        }

    def test_list_page_reuses_owned_persona_lookup_across_rows(self) -> None:
        """A list page's N rows share ONE lookup of who the tab plays, not N (#2156, #5774).

        Pinned to 9 queries with 3 places on the page: the session, the page's COUNT and
        SELECT, then for each place its presence COUNT and whether the viewer sits there.
        """
        for name in ("Bar", "Corner", "Hearth"):
            PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name=name)

        # One request first, which reads who the tab plays (roster entries, the face worn), so
        # the pin below measures the steady state and not whichever sibling test ran first.
        self.client.get(self.url, {"room": self.room.pk})

        with self.assertNumQueries(9):
            response = self.client.get(self.url, {"room": self.room.pk})

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 3

    def tearDown(self) -> None:
        self.account.clear_cached_properties()
