"""API tests for GET /api/weather/conditions/ (#1522)."""

from datetime import UTC, datetime

from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from web.api.test_helpers import ApiClientMixin
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.game_clock.factories import GameClockFactory
from world.weather.factories import (
    RegionWeatherStateFactory,
    WeatherTypeFactory,
)

CONDITIONS_URL = "/api/weather/conditions/"


class WeatherConditionsApiTest(ApiClientMixin, APITestCase):
    def setUp(self) -> None:
        self.user = AccountFactory()
        self.region = AreaFactory(level=AreaLevel.BARONY)
        self.ward = AreaFactory(level=AreaLevel.WARD, parent=self.region)
        self.room = RoomProfileFactory(area=self.ward).objectdb

    def test_requires_authentication(self) -> None:
        response = self.client.get(CONDITIONS_URL, {"room_id": self.room.pk})
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_missing_room_id_without_selection_is_404(self) -> None:
        """Omitted room_id falls back to the caller's selected character (#3539) —
        no selection means there is nowhere to read conditions for."""
        self.client.force_authenticate(user=self.user)
        assert self.client.get(CONDITIONS_URL).status_code == status.HTTP_404_NOT_FOUND

    def test_missing_room_id_resolves_the_selected_characters_room(self) -> None:
        """The Hall's Time plate has no live session room; the durable selection
        (PlayerData.selected_entry, #3412) names whose room to read."""
        from evennia_extensions.factories import CharacterFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.stories.tests.played_by import play_as

        GameClockFactory(anchor_ic_time=datetime(1010, 7, 15, 12, 0, tzinfo=UTC), paused=True)
        storm = WeatherTypeFactory(name="Storm")
        RegionWeatherStateFactory(area=self.region, weather_type=storm)

        char = CharacterFactory(db_key="HallDocked", location=self.room)
        play_as(self.user, CharacterSheetFactory(character=char), select=True)

        self.client.force_authenticate(user=self.user)
        response = self.client.get(CONDITIONS_URL)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["weather_type"] == "Storm"
        assert response.data["season"] == "summer"

    def test_missing_room_id_with_locationless_selection_is_404(self) -> None:
        """Selection is not presence — a selected character standing nowhere
        yields no conditions rather than an error."""
        from evennia_extensions.factories import CharacterFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.stories.tests.played_by import play_as

        char = CharacterFactory(db_key="HallNowhere")
        play_as(self.user, CharacterSheetFactory(character=char), select=True)

        self.client.force_authenticate(user=self.user)
        assert self.client.get(CONDITIONS_URL).status_code == status.HTTP_404_NOT_FOUND

    def test_character_header_names_the_acting_character(self) -> None:
        """#3479 per-tab browsing identity: an own ``X-Character-ID`` resolves the
        room with no durable selection at all; a foreign one is a uniform 403."""
        from evennia_extensions.factories import CharacterFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.roster.factories import RosterTenureFactory

        GameClockFactory(anchor_ic_time=datetime(1010, 7, 15, 12, 0, tzinfo=UTC), paused=True)
        storm = WeatherTypeFactory(name="TabStorm")
        RegionWeatherStateFactory(area=self.region, weather_type=storm)

        char = CharacterFactory(db_key="TabDocked", location=self.room)
        CharacterSheetFactory(character=char)
        RosterTenureFactory(
            roster_entry__character_sheet__character=char,
            player_data__account=self.user,
        )

        self.client.force_authenticate(user=self.user)
        response = self.api_as(char).get(CONDITIONS_URL)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["weather_type"] == "TabStorm"

        foreign_tenure = RosterTenureFactory()
        response = self.client.get(
            CONDITIONS_URL,
            headers={"X-Character-ID": str(foreign_tenure.roster_entry.character_sheet_id)},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unknown_room_is_404(self) -> None:
        self.client.force_authenticate(user=self.user)
        response = self.client.get(CONDITIONS_URL, {"room_id": 9999999})
        assert response.status_code == status.HTTP_404_NOT_FOUND
