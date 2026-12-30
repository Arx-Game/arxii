"""Staff paste a city's grid on the Import Data page and players walk it (#5866)."""

from __future__ import annotations

import re
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.urls import reverse
from evennia.objects.models import ObjectDB

from evennia_extensions.models import RoomProfile
from evennia_extensions.seeds import ensure_room_size_tiers
from integration_tests.harness import AdminJourneyCase
from web.admin.import_hub.grid import parse_table
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.factories import AreaFactory
from world.areas.grid_services import create_room
from world.areas.models import Area
from world.buildings.factories import BuildingKindFactory, PropertyGrantProfileFactory
from world.buildings.property_grant_services import grant_property_house
from world.buildings.seeds import ensure_building_size_tiers
from world.game_clock.constants import TimePhase
from world.species.sun_exposure import felt_sun_exposure

GRID = """
# a ward with one neighborhood of two streets, joined to the square that stands
area | old-town | Old Town | Ward | harbor-city | 0 | 1
area | old-town-1 | [PLACEHOLDER] Neighborhood | Neighborhood | old-town | 0 | 0
room | old-town-1/lane | Lantern Lane | 0 | 0 | 0 | | yes | [PLACEHOLDER] Empty for years.
room | old-town-1/yard | Cooper Yard | 0 | 1 | | | no |
exit | harbor-city/square | north | old-town-1/lane
exit | old-town-1/lane | north | old-town-1/yard
"""


class StaffPasteAGrid(AdminJourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_grid_paste")
        self.city = Area.objects.create(
            name="Harbor City",
            slug="harbor-city",
            level=AreaLevel.BARONY,
            origin=GridOrigin.AUTHORED,
        )
        square = create_room(
            area=self.city, name="The Square", grid_x=0, grid_y=0, fixture_key="harbor-city/square"
        )
        self.square = square.objectdb

    def check(self, text: str) -> str:
        page = self.client.post(self.url, {"text": text, "action": "check"})
        self.assertEqual(page.status_code, 200)
        return page.content.decode()

    def paste(self, text: str, **ticked: str) -> str:
        """Check the table, then press create with what that preview posted."""
        found = re.search(r'name="digest" value="([0-9a-f]+)"', self.check(text))
        self.assertIsNotNone(found)
        page = self.client.post(
            self.url,
            {"text": text, "action": "create", "digest": found.group(1), **ticked},
            follow=True,
        )
        return page.content.decode()

    def assertNothingMade(self) -> None:  # noqa: N802 - unittest style
        self.assertEqual(list(Area.objects.all()), [self.city])
        self.assertEqual(RoomProfile.objects.filter(area=self.city).count(), 1)

    def test_an_open_grid_can_be_walked_there_and_back(self) -> None:
        self.assertIn("6 to create", self.check(GRID))
        self.assertNothingMade()
        told = self.paste(GRID, publish="on")
        self.assertIn("Created 2 area(s), 2 room(s) as open to players", told)
        ysmay = self.make_player("Ysmay", room=self.square)
        self.telnet(ysmay, "north")
        self.assertIn("Empty for years.", self.telnet(ysmay, "look"))
        self.telnet(ysmay, "n")
        self.assertEqual(ysmay.location.db_key, "Cooper Yard")
        self.telnet(ysmay, "south")
        self.telnet(ysmay, "south")
        self.assertEqual(ysmay.location, self.square)

    def test_new_streets_join_the_citys_map_where_their_exits_say(self) -> None:
        self.paste(GRID)
        self.paste(
            "room | harbor-city/quay | Quay | 0 | 0\n"
            "exit | old-town-1/yard | east | harbor-city/quay"
        )
        rooms = RoomProfile.objects.order_by("pk").values_list(
            "objectdb__db_key", "grid_x", "grid_y"
        )
        self.assertEqual(
            list(rooms),
            [
                ("The Square", 0, 0),
                ("Lantern Lane", 0, 1),
                ("Cooper Yard", 0, 2),
                ("Quay", 1, 2),
            ],
        )

    def test_a_draft_grid_keeps_players_out(self) -> None:
        self.assertIn("2 room(s) as drafts", self.paste(GRID))
        ysmay = self.make_player("Ysmay", room=self.square)
        self.telnet(ysmay, "north")
        self.assertEqual(ysmay.location, self.square)

    def test_a_street_is_open_to_the_sky_and_a_yard_marked_no_is_not(self) -> None:
        self.paste(GRID)
        self.assertEqual(
            list(
                RoomProfile.objects.filter(area__slug="old-town-1")
                .order_by("grid_y")
                .values_list("fixture_key", "is_outdoor", "enclosure", "origin")
            ),
            [
                ("old-town-1/lane", True, "open_air", "authored"),
                ("old-town-1/yard", False, "walled", "authored"),
            ],
        )

    def test_no_sun_reaches_a_roofed_street(self) -> None:
        self.paste(
            GRID
            + "room | old-town-1/arcade | Arcade | 1 | 0 | -1 | | roofed |\n"
            + "exit | old-town-1/lane | down | old-town-1/arcade",
            publish="on",
        )
        arcade = RoomProfile.objects.get(fixture_key="old-town-1/arcade")
        self.assertEqual((arcade.is_outdoor, arcade.enclosure), (True, "roofed"))
        ysmay = self.make_player("Ysmay", room=self.square)
        with patch("world.species.sun_exposure.get_ic_phase", return_value=TimePhase.DAY):
            self.telnet(ysmay, "north")
            self.assertGreater(felt_sun_exposure(ysmay, ysmay.location).base, 0)
            self.telnet(ysmay, "down")
            self.assertEqual(ysmay.location, arcade.objectdb)
            self.assertEqual(felt_sun_exposure(ysmay, ysmay.location).base, 0)

    def test_the_same_table_twice_adds_nothing(self) -> None:
        self.paste(GRID)
        before = ObjectDB.objects.count()
        again = self.check(GRID)
        self.assertIn("0 to create", again)
        self.assertIn("6 skipped", again)
        self.paste(GRID)
        self.assertEqual(ObjectDB.objects.count(), before)

    def test_one_bad_row_stops_the_whole_table(self) -> None:
        bad_rows = {
            "area | far-end | Far End | Ward | nowhere": "unknown parent area",
            "area | far-end | Far End | Kingdom | harbor-city": "smaller than the one it is in",
            "area | far-end | Far End | Ward | harbor-city | 0 | 1": "map square 0, 1 is taken",
            "area | Far End | Far End | Ward | harbor-city": "a slug is lower-case words",
            "room | nowhere/hall | Hall": "unknown area",
            "room | old-town-1/hall |": "no name",
            "room | old-town-1/hall | Hall | 0 | 1": "map square 0, 1 is taken",
            "room | old-town-1/hall | Hall | 5": "give both x and y",
            "room | old-town-1/hall | Hall | 5 | a lot": "whole number",
            "room | old-town-1/hall | Hall | 5 | 5 | 0 | Endless": "unknown size",
            "room | old-town-1/hall | Hall | 5 | 5 | 0 | | maybe": "outdoors is yes, no or roofed",
            "exit | old-town-1/lane | north | harbor-city/square": "already has an exit north",
            "exit | old-town-1/yard | sideways | harbor-city/square": "unknown direction",
            "exit | old-town-1/yard | up | old-town-1/attic": "unknown room",
            "exit | old-town-1/yard | up | old-town-1/yard": "cannot lead to itself",
            "door | old-town-1/yard": "a row starts with area, room or exit",
            "room | old-town-1/yard | Other Yard | 5 | 5": "line 6 already makes this room",
            "area | old-town-1 | Other | Neighborhood | old-town": "line 4 already makes this area",
        }
        for line, reason in bad_rows.items():
            with self.subTest(line=line):
                page = self.check(GRID + line)
                self.assertIn("1 error(s)", page)
                self.assertIn(reason, page)
                self.paste(GRID + line)
                self.assertNothingMade()

    def test_a_description_is_kept_as_typed(self) -> None:
        words = "It reads |rCLOSED|n, || so."
        self.paste(f"{GRID}room | old-town-1/sign | Sign | 5 | 5 | | | | {words}")
        sign = RoomProfile.objects.get(fixture_key="old-town-1/sign")
        self.assertEqual(sign.objectdb.display_data.permanent_description, words)

    def test_create_pressed_twice_makes_one_grid(self) -> None:
        """The second press carries the first one's preview, which no longer holds."""
        digest = re.search(r'name="digest" value="([0-9a-f]+)"', self.check(GRID)).group(1)
        press = {"text": GRID, "action": "create", "digest": digest}
        self.client.post(self.url, press)
        before = ObjectDB.objects.count()
        page = self.client.post(self.url, press)
        self.assertIn("changed since the preview", page.content.decode())
        self.assertEqual(ObjectDB.objects.count(), before)

    def test_exits_alone_are_logged_under_the_area_they_leave(self) -> None:
        create_room(area=self.city, name="The Well", fixture_key="harbor-city/well")
        self.paste("exit | harbor-city/square | west | harbor-city/well")
        entry = LogEntry.objects.get(object_id=str(self.city.pk))
        self.assertIn("0 rooms and 1 pairs of exits", entry.change_message)

    def test_an_owned_house_opens_on_a_street_the_table_opens(self) -> None:
        ward = AreaFactory(
            name="Bare Ward",
            slug="bare-ward",
            level=AreaLevel.WARD,
            parent=self.city,
            origin=GridOrigin.AUTHORED,
        )
        ensure_room_size_tiers()
        ensure_building_size_tiers()
        cottage = PropertyGrantProfileFactory(
            building_kind=BuildingKindFactory(name="Cottage"), ward_area=ward
        )
        ysmay = self.make_player("Ysmay", room=self.square)
        hall = grant_property_house(ysmay.sheet_data.primary_persona, cottage).entry_room
        self.paste("room | bare-ward/lane | Bare Lane | 0 | 0 | | | yes |", publish="on")
        lane = RoomProfile.objects.get(fixture_key="bare-ward/lane").objectdb
        ways = ObjectDB.objects.filter(db_location=lane, db_destination=hall.objectdb)
        self.assertEqual(ways.count(), 1)

    def test_a_longer_table_reads_the_database_no_more_often(self) -> None:
        longer = GRID + "".join(
            f"room | old-town-1/street-{i} | Street | {i} | 9\n" for i in range(60)
        )
        with self.assertNumQueries(4):
            parse_table(GRID)
        with self.assertNumQueries(4):
            parse_table(longer)

    def test_staff_who_are_not_superusers_are_refused(self) -> None:
        helper = self.account_of(self.make_player("Hobb", room=self.square))
        helper.is_staff = True
        helper.save()
        self.client.force_login(helper)
        self.assertEqual(self.client.get(self.url).status_code, 403)
