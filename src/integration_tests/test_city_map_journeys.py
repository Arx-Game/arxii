"""Staff build a city on one map, and players walk what they built (#6002)."""

from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from evennia.objects.models import ObjectDB
from rest_framework.test import APIClient

from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.grid_services import create_exit_pair, create_room
from world.areas.models import Area
from world.gm.models import AreaBuildGrant
from world.justice.factories import AreaLawFactory, CrimeKindFactory
from world.justice.services import law_for
from world.locations.services import transfer_ownership
from world.societies.factories import OrganizationFactory

GOLD = "#c09020"
RED = "#7a1f35"
GREEN = "#2f6f4f"


class CityScenery(JourneyCase):
    """Two neighborhoods of one ward, side by side::

        old(0,1)   new(1,1)
        gate(0,0)  lane(1,0)  yard(2,0)

    The gate and the old street are in the first neighborhood, the rest in the second.
    """

    def setUp(self) -> None:
        super().setUp()
        self.city = self.area("Harbor City", AreaLevel.BARONY, None)
        self.ward = self.area("Old Town", AreaLevel.WARD, self.city)
        self.west = self.area("West Side", AreaLevel.NEIGHBORHOOD, self.ward)
        self.east = self.area("East Side", AreaLevel.NEIGHBORHOOD, self.ward)
        self.gate = self.street("Gate", self.west, 0, 0)
        self.old = self.street("Old Street", self.west, 0, 1)
        self.lane = self.street("Lane", self.east, 1, 0)
        self.new = self.street("New Street", self.east, 1, 1)
        self.yard = self.street("Yard", self.east, 2, 0)
        for start, way, back, end in (
            (self.gate, "north", "south", self.old),
            (self.gate, "east", "west", self.lane),
            (self.old, "east", "west", self.new),
            (self.lane, "north", "south", self.new),
            (self.lane, "east", "west", self.yard),
        ):
            self.join(start, way, back, end)
        self.staff = self.make_player("Apostate", room=self.gate.objectdb)
        account = self.account_of(self.staff)
        account.is_staff = True
        account.save()
        self.ysmay = self.make_player("Ysmay", room=self.gate.objectdb)

    def area(self, name: str, level: AreaLevel, parent: Area | None) -> Area:
        return Area.objects.create(
            name=name,
            slug=name.lower().replace(" ", "-"),
            level=level,
            parent=parent,
            origin=GridOrigin.AUTHORED,
        )

    @staticmethod
    def street(name: str, area: Area, x: int, y: int) -> RoomProfile:
        profile = create_room(area=area, name=name, grid_x=x, grid_y=y)
        profile.is_outdoor = True
        profile.enclosure = "open_air"
        profile.save()
        return profile

    @staticmethod
    def join(start: RoomProfile, way: str, back: str, end: RoomProfile) -> None:
        create_exit_pair(
            name=way,
            aliases=(way[0],),
            reverse_name=back,
            reverse_aliases=(back[0],),
            room_a=start.objectdb,
            room_b=end.objectdb,
        )

    def build(self, key: str, **kwargs: object) -> RoomProfile | None:
        """Run a builder action as staff; the room it made, if it made one."""
        result = self.web(self.staff, key, **kwargs).detail
        self.assertTrue(result.success, result.message)
        room_id = (result.data or {}).get("room_id")
        return RoomProfile.objects.get(pk=room_id) if room_id else None

    def refused(self, key: str, **kwargs: object) -> str:
        result = self.web(self.staff, key, **kwargs).detail
        self.assertFalse(result.success)
        return result.message

    def read(self, area: Area, character: ObjectDB | None = None) -> dict:
        client = APIClient()
        client.force_authenticate(user=self.account_of(character or self.staff))
        page = client.get(f"/api/world-builder/areas/{area.pk}/city-map/")
        self.assertEqual(page.status_code, 200, page.content)
        return page.json()

    def squares(self) -> dict[str, tuple[int, int]]:
        return {room["name"]: (room["x"], room["y"]) for room in self.read(self.city)["rooms"]}


class BuildingACityOnOneMap(CityScenery):
    """What staff build on the map, and what players walk."""

    def test_any_part_of_a_city_opens_the_whole_city(self) -> None:
        whole = self.read(self.city)
        self.assertEqual(self.read(self.ward), whole)
        self.assertEqual(self.read(self.west), whole)
        self.assertEqual(whole["areas"][0]["name"], "Harbor City")
        self.assertEqual(
            self.squares(),
            {
                "Gate": (0, 0),
                "Old Street": (0, 1),
                "Lane": (1, 0),
                "New Street": (1, 1),
                "Yard": (2, 0),
            },
        )

    def test_a_room_slipped_into_a_street_can_be_walked_through(self) -> None:
        made = self.build(
            "staff_insert_room",
            room_a_id=self.gate.pk,
            room_b_id=self.lane.pk,
            name="Bridge",
            publish=True,
        )
        # Everything east of the gate moved over by one; the west side stayed.
        self.assertEqual(
            self.squares(),
            {
                "Gate": (0, 0),
                "Old Street": (0, 1),
                "Bridge": (1, 0),
                "Lane": (2, 0),
                "New Street": (2, 1),
                "Yard": (3, 0),
            },
        )
        self.assertEqual(
            (made.area, made.is_outdoor, made.enclosure), (self.west, True, "open_air")
        )
        for step, place in (
            ("east", "Bridge"),
            ("e", "Lane"),
            ("east", "Yard"),
            ("west", "Lane"),
            ("w", "Bridge"),
            ("west", "Gate"),
            # The street that got longer is still one step.
            ("north", "Old Street"),
            ("east", "New Street"),
        ):
            self.telnet(self.ysmay, step)
            self.assertEqual(self.ysmay.location.db_key, place)

    def test_a_second_room_on_a_long_street_moves_nothing(self) -> None:
        self.build(
            "staff_insert_room", room_a_id=self.gate.pk, room_b_id=self.lane.pk, name="Bridge"
        )
        before = self.squares()
        self.build("staff_insert_room", room_a_id=self.old.pk, room_b_id=self.new.pk, name="Arch")
        self.assertEqual(self.squares(), before | {"Arch": (1, 1)})

    def test_a_street_stays_shut_until_its_new_room_is_opened(self) -> None:
        made = self.build(
            "staff_insert_room", room_a_id=self.gate.pk, room_b_id=self.lane.pk, name="Bridge"
        )
        self.telnet(self.ysmay, "east")
        self.assertEqual(self.ysmay.location, self.gate.objectdb)
        self.build("staff_publish_room", room_id=made.pk)
        self.telnet(self.ysmay, "east")
        self.assertEqual(self.ysmay.location.db_key, "Bridge")

    def test_a_one_way_street_stays_one_way(self) -> None:
        back = ObjectDB.objects.get(db_location=self.yard.objectdb, db_key="west")
        back.delete()
        made = self.build(
            "staff_insert_room",
            room_a_id=self.yard.pk,
            room_b_id=self.lane.pk,
            name="Turnstile",
            publish=True,
        )
        self.assertEqual(
            list(
                ObjectDB.objects.filter(db_location=made.objectdb).values_list(
                    "db_key", "db_destination__db_key"
                )
            ),
            [("east", "Yard")],
        )

    def test_a_room_goes_only_where_a_straight_street_is(self) -> None:
        message = "only where a straight street joins them"
        for start, end in ((self.gate, self.new), (self.gate, self.yard)):
            told = self.refused(
                "staff_insert_room", room_a_id=start.pk, room_b_id=end.pk, name="Nowhere"
            )
            self.assertIn(message, told)
        self.assertEqual(len(self.squares()), 5)

    def test_a_room_is_added_from_a_room_of_the_next_neighborhood(self) -> None:
        made = self.build(
            "staff_dig_room",
            area_id=self.west.pk,
            name="Steps",
            from_room_id=self.new.pk,
            direction="north",
        )
        self.assertEqual((made.area, made.grid_x, made.grid_y), (self.west, 1, 2))
        self.assertTrue(made.is_outdoor)
        self.build("staff_publish_room", room_id=made.pk)
        self.ysmay.location = self.new.objectdb
        self.ysmay.save()
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, made.objectdb)
        self.telnet(self.ysmay, "south")
        self.assertEqual(self.ysmay.location, self.new.objectdb)

    def test_a_room_added_in_its_neighbors_own_part_is_joined_both_ways(self) -> None:
        made = self.build(
            "staff_dig_room",
            area_id=self.east.pk,
            name="Steps",
            from_room_id=self.yard.pk,
            direction="north",
        )
        self.assertEqual((made.area, made.grid_x, made.grid_y), (self.yard.area, 2, 1))
        page = self.read(self.city)
        ways = {(e["name"], e["from_room_id"], e["to_room_id"]) for e in page["exits"]}
        self.assertIn(("north", self.yard.pk, made.pk), ways)
        self.assertIn(("south", made.pk, self.yard.pk), ways)

    def test_a_room_inside_a_square_is_kept_at_that_square(self) -> None:
        """#6095: the owner's Circle off a street, and a house that opens off the Circle."""
        before = self.squares()
        court = self.build(
            "staff_dig_room",
            area_id=self.east.pk,
            name="Fountain Court",
            from_room_id=self.yard.pk,
            direction="in",
        )
        self.assertTrue(court.is_outdoor)  # as the yard is
        # Two squares lead to it; both maps keep it at the first of them.
        self.join(self.new, "court", "yard", court)
        house = self.area("Court House", AreaLevel.BUILDING, self.east)
        self.join(court, "house", "out", create_room(area=house, name="Entry"))
        # A room with nothing leading to it, and a street that waits for its square.
        self.build("staff_dig_room", area_id=self.east.pk, name="Lost Court")
        waiting = self.build("staff_dig_room", area_id=self.east.pk, name="Waiting Street")
        self.join(self.old, "north", "south", waiting)

        page = self.read(self.city)
        self.assertEqual(
            {room["name"]: room["inside_id"] for room in page["rooms"] if room["x"] is None},
            {"Fountain Court": self.new.pk, "Lost Court": None, "Waiting Street": None},
        )
        self.assertEqual(
            page["doors"],
            [{"room_id": self.new.pk, "area_id": house.pk, "name": "Court House"}],
        )
        self.build("staff_publish_room", room_id=court.pk)
        client = self.api(self.account_of(self.ysmay))
        shown = client.get(f"/api/areas/{self.city.pk}/city-map/").json()
        self.assertEqual([each["room_id"] for each in shown["inside"]], [self.new.pk])
        after = self.squares()
        self.assertEqual({name: after[name] for name in before}, before)

        self.ysmay.move_to(self.yard.objectdb, quiet=True)
        self.telnet(self.ysmay, "Fountain Court")
        self.assertEqual(self.ysmay.location, court.objectdb)
        self.telnet(self.ysmay, "out")
        self.assertEqual(self.ysmay.location, self.yard.objectdb)

    def test_the_map_makes_space_for_a_room_where_another_stands(self) -> None:
        # North of the yard is open; east of New Street stands nothing until this room.
        self.build(
            "staff_dig_room",
            area_id=self.east.pk,
            name="Loft Row",
            from_room_id=self.yard.pk,
            direction="north",
        )
        self.build(
            "staff_dig_room",
            area_id=self.east.pk,
            name="Alley",
            from_room_id=self.new.pk,
            direction="east",
        )
        squares = self.squares()
        self.assertEqual(squares["Alley"], (2, 1))
        self.assertEqual(squares["Loft Row"], (3, 1))
        self.assertEqual(squares["Yard"], (3, 0))
        self.assertEqual(len(set(squares.values())), len(squares))

    def test_one_square_holds_one_room_whatever_the_neighborhood(self) -> None:
        told = self.refused("staff_place_room", room_id=self.old.pk, grid_x=2, grid_y=0)
        self.assertIn("already occupied", told)
        self.build("staff_place_room", room_id=self.old.pk, grid_x=2, grid_y=0, floor=1)

    def test_a_room_that_changes_neighborhood_stays_where_it_is(self) -> None:
        self.build("staff_move_room", room_id=self.lane.pk, area_id=self.west.pk)
        self.lane.refresh_from_db()
        self.assertEqual((self.lane.area, self.lane.grid_x, self.lane.grid_y), (self.west, 1, 0))
        house = self.area("Lane House", AreaLevel.BUILDING, self.west)
        self.build("staff_move_room", room_id=self.lane.pk, area_id=house.pk)
        self.lane.refresh_from_db()
        self.assertEqual((self.lane.grid_x, self.lane.grid_y), (None, None))

    def test_a_building_is_a_door_and_its_rooms_take_no_square(self) -> None:
        house = self.area("Lane House", AreaLevel.BUILDING, self.east)
        shed = self.area("Shed", AreaLevel.BUILDING, self.west)
        hall = create_room(area=house, name="Hall", grid_x=0, grid_y=0)
        self.join(self.lane, "house", "out", hall)
        page = self.read(self.city)
        self.assertEqual(
            page["doors"], [{"room_id": self.lane.pk, "area_id": house.pk, "name": "Lane House"}]
        )
        self.assertEqual(page["loose_buildings"], [{"id": shed.pk, "name": "Shed"}])
        self.assertNotIn("Hall", self.squares())
        # The hall stands on 0, 0 of its own map, and so does the gate on the city's.
        self.build("staff_place_room", room_id=hall.pk, grid_x=1, grid_y=0)

    def color(self, area: Area) -> tuple[str, str]:
        row = next(a for a in self.read(self.city)["areas"] if a["id"] == area.pk)
        return row["map_color"], row["owner_color"]

    def test_neighborhoods_follow_the_colors_of_the_house_that_owns_them(self) -> None:
        self.assertEqual(self.color(self.west), ("", ""))
        gilded = OrganizationFactory(name="House Gilded")
        transfer_ownership(area=self.ward, to_organization=gilded)
        self.assertEqual(self.color(self.west), ("", ""))
        self.build("almanach_edit_house", org_id=gilded.pk, primary_color=GOLD.upper())
        self.assertEqual(self.color(self.west), ("", GOLD))
        # The second color is kept with the house and changes nothing on the map.
        whole = self.read(self.city)
        self.build("almanach_edit_house", org_id=gilded.pk, secondary_color=GREEN)
        gilded.refresh_from_db()
        self.assertEqual((gilded.primary_color, gilded.secondary_color), (GOLD, GREEN))
        self.assertEqual(self.read(self.city), whole)
        # Land that changes hands changes color; the rest of the ward keeps its own.
        crimson = OrganizationFactory(name="House Crimson", primary_color=RED)
        transfer_ownership(area=self.east, to_organization=crimson)
        self.assertEqual((self.color(self.west)[1], self.color(self.east)[1]), (GOLD, RED))
        # A color set by hand stays when the house changes its own, until it is cleared.
        self.build("edit_area", area_id=self.west.pk, map_color=GREEN)
        self.build("almanach_edit_house", org_id=gilded.pk, primary_color=RED)
        self.assertEqual(self.color(self.west), (GREEN, RED))
        self.build("edit_area", area_id=self.west.pk, map_color="")
        self.assertEqual(self.color(self.west), ("", RED))
        for key, kwargs in (
            ("edit_area", {"area_id": self.west.pk, "map_color": "gold"}),
            ("almanach_edit_house", {"org_id": gilded.pk, "secondary_color": "gold"}),
        ):
            self.assertIn("#rrggbb", self.refused(key, **kwargs))
        self.assertEqual(self.color(self.west), ("", RED))

    def test_a_ward_moved_to_another_city_joins_that_map(self) -> None:
        port = self.area("Port City", AreaLevel.BARONY, None)
        pier = self.street("Pier", port, 0, 0)
        self.join(pier, "north", "south", self.yard)
        self.build("edit_area", area_id=self.ward.pk, parent_id=port.pk)
        rooms = self.read(port)["rooms"]
        squares = {room["name"]: (room["x"], room["y"]) for room in rooms}
        self.assertEqual(squares["Pier"], (0, 0))
        self.assertEqual(squares["Yard"], (0, 1))
        self.assertEqual(squares["Lane"], (-1, 1))
        self.assertEqual(len(set(squares.values())), 6)

    def test_a_moved_ward_keeps_its_own_shape(self) -> None:
        # The far side has no street to the rest of the ward: only its square says where it is.
        far = self.area("Far Side", AreaLevel.NEIGHBORHOOD, self.ward)
        self.street("Far Court", far, 7, 5)
        before = self.squares()
        port = self.area("Port City", AreaLevel.BARONY, None)
        self.join(self.street("Pier", port, 0, 0), "north", "south", self.yard)
        self.build("edit_area", area_id=self.ward.pk, parent_id=port.pk)
        after = {room["name"]: (room["x"], room["y"]) for room in self.read(port)["rooms"]}
        # The yard goes from (2, 0) to the square north of the pier, and the ward with it.
        for name, (x, y) in before.items():
            self.assertEqual(after[name], (x - 2, y + 1), name)

    def test_wards_that_come_to_share_a_map_take_no_square_twice(self) -> None:
        county = self.area("Wide County", AreaLevel.COUNTY, None)
        for side in ("North", "South"):
            ward = self.area(f"{side} Ward", AreaLevel.WARD, county)
            for x in range(3):
                self.street(f"{side} Street {x}", ward, x, 0)
        self.build("edit_area", area_id=county.pk, level=AreaLevel.BARONY)
        rooms = self.read(county)["rooms"]
        self.assertEqual(len({(room["x"], room["y"]) for room in rooms}), 6)
        for side in ("North", "South"):
            row = [room for room in rooms if room["name"].startswith(side)]
            self.assertEqual([room["x"] - row[0]["x"] for room in row], [0, 1, 2])

    def test_the_map_says_which_sides_lead_off_it(self) -> None:
        house = self.area("Lane House", AreaLevel.BUILDING, self.east)
        hall = create_room(area=house, name="Hall", grid_x=0, grid_y=0)
        self.join(self.lane, "south", "north", hall)
        rooms = {room["name"]: room["leads_off"] for room in self.read(self.city)["rooms"]}
        self.assertEqual(rooms["Lane"], ["south"])
        self.assertEqual(rooms["Gate"], [])

    def test_a_player_reads_nothing_and_a_game_master_their_own_part(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.account_of(self.ysmay))
        url = f"/api/world-builder/areas/{self.west.pk}/city-map/"
        self.assertEqual(client.get(url).status_code, 403)
        AreaBuildGrant.objects.create(
            account=self.account_of(self.ysmay),
            area=self.west,
            max_level=AreaLevel.NEIGHBORHOOD,
            granted_by=self.account_of(self.staff),
        )
        page = self.read(self.west, self.ysmay)
        self.assertEqual({room["name"] for room in page["rooms"]}, {"Gate", "Old Street"})
        self.assertEqual([area["name"] for area in page["areas"]], ["West Side"])
        told = self.web(
            self.ysmay,
            "staff_insert_room",
            room_a_id=self.gate.pk,
            room_b_id=self.lane.pk,
            name="Bridge",
        )
        self.assertFalse(told.detail.success)
        self.assertEqual(len(self.squares()), 5)

    def test_a_building_and_a_kingdom_have_no_city_map(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.account_of(self.staff))
        for area in (
            self.area("Lane House", AreaLevel.BUILDING, self.east),
            self.area("The Realm", AreaLevel.KINGDOM, None),
        ):
            page = client.get(f"/api/world-builder/areas/{area.pk}/city-map/")
            self.assertEqual(page.status_code, 404)

    def test_a_bigger_city_asks_the_database_no_more(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        ContentType.objects.get_for_model(Area)
        self.read(self.city)
        with CaptureQueriesContext(
            connection,
        ) as small:
            self.read(self.city)
        previous = self.yard
        for number in range(12):
            street = self.street(f"Row {number}", self.east, 3 + number, 0)
            self.join(previous, "east", "west", street)
            previous = street
        with CaptureQueriesContext(connection) as large:
            self.read(self.city)
        self.assertGreater(len(small), 0)
        self.assertLessEqual(len(large), len(small))


class APlaceDrawnOnItsNeighborsMap(CityScenery):
    """An island village a causeway joins to the city, and which is no part of it (#6062)::

    gate(0,0)  lane(1,0)  yard(2,0)  ...east...  landing  green
    """

    def setUp(self) -> None:
        super().setUp()
        self.county = self.area("Wide County", AreaLevel.COUNTY, None)
        self.city.parent = self.county
        self.city.save()
        self.isle = self.area("The Isle", AreaLevel.WARD, self.county)
        self.shore = self.area("The Shore", AreaLevel.NEIGHBORHOOD, self.isle)
        self.landing = self.street("Landing", self.isle, 0, 0)
        self.green = self.street("Green", self.shore, 1, 0)
        self.join(self.yard, "east", "west", self.landing)
        self.join(self.landing, "east", "west", self.green)

    def draw(self, area: Area, on: Area | None) -> None:
        self.build("edit_area", area_id=area.pk, drawn_with_id=on.pk if on else 0)

    def test_it_stands_at_the_end_of_the_causeway(self) -> None:
        self.assertNotIn("Landing", self.squares())
        before = self.squares()
        self.draw(self.isle, self.city)
        self.assertEqual(self.squares(), before | {"Landing": (3, 0), "Green": (4, 0)})
        # Opened from either side it is one map.
        self.assertEqual(self.read(self.shore), self.read(self.city))
        # Rooms are added and slipped in across the water, and both sides make space.
        self.build(
            "staff_insert_room", room_a_id=self.yard.pk, room_b_id=self.landing.pk, name="Bridge"
        )
        squares = self.squares()
        self.assertEqual(
            [squares[name] for name in ("Yard", "Bridge", "Landing", "Green")],
            [(2, 0), (3, 0), (4, 0), (5, 0)],
        )
        # Taken off again, it keeps its own shape on a map of its own.
        self.draw(self.isle, None)
        self.assertNotIn("Landing", self.squares())
        own = {room["name"]: (room["x"], room["y"]) for room in self.read(self.isle)["rooms"]}
        self.assertEqual(own["Green"][0] - own["Landing"][0], 1)

    def test_the_city_cannot_be_put_inside_a_place_drawn_on_it(self) -> None:
        """The two maps would each hold the other, and reading either would never end."""
        town = self.area("Tiny Town", AreaLevel.WARD, self.county)
        hold = self.area("The Hold", AreaLevel.BARONY, self.county)
        self.draw(hold, town)
        self.assertEqual(Area.objects.get(pk=hold.pk).drawn_with, town)
        told = self.refused("edit_area", area_id=town.pk, parent_id=hold.pk)
        self.assertIn("The Hold is drawn on the map of Tiny Town", told)
        self.assertEqual(Area.objects.get(pk=town.pk).parent, self.county)

    def test_the_citys_laws_do_not_reach_it(self) -> None:
        crime = CrimeKindFactory()
        law = AreaLawFactory(area=self.city, crime_kind=crime)
        self.draw(self.isle, self.city)
        self.assertEqual(law_for(self.yard.area, crime), law)
        self.assertIsNone(law_for(self.landing.area, crime))
        self.isle.refresh_from_db()
        self.assertEqual(self.isle.parent, self.county)

    def test_a_city_that_moves_takes_it_along(self) -> None:
        self.draw(self.isle, self.city)
        before = self.squares()
        duchy = self.area("Wide Duchy", AreaLevel.DUCHY, None)
        self.build("edit_area", area_id=self.city.pk, parent_id=duchy.pk)
        self.assertEqual(self.squares(), before)

    def test_only_a_whole_place_goes_on_a_whole_citys_map(self) -> None:
        port = self.area("Port City", AreaLevel.BARONY, None)
        self.draw(self.isle, self.city)
        for area, on in (
            (self.west, port),  # part of a city that has a map
            (port, self.county),  # too large to have one
            (port, port),
            (port, self.isle),  # itself drawn on the city's
            (self.city, port),  # the isle is drawn on it
        ):
            told = self.refused("edit_area", area_id=area.pk, drawn_with_id=on.pk)
            self.assertIn("map", told)
        self.assertIn("Landing", self.squares())

    def test_a_game_master_draws_on_no_map_but_their_own(self) -> None:
        AreaBuildGrant.objects.create(
            account=self.account_of(self.ysmay),
            area=self.isle,
            max_level=AreaLevel.WARD,
            granted_by=self.account_of(self.staff),
        )
        told = self.web(
            self.ysmay, "edit_area", area_id=self.isle.pk, drawn_with_id=self.city.pk
        ).detail
        self.assertFalse(told.success)
        self.assertNotIn("Landing", self.squares())
