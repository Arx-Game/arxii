"""Journeys for finding people and places (#6062): the map, directions and ``where``.

The expected results are the owner's rules on the issue: players see the whole layout of a city
and no description, a square lists its public buildings, directions show the way and never move
anybody, and ``where`` groups people by place without giving away who hides from it.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi

from evennia_extensions.models import ExitProfile, PlayerAllowList, RoomProfile
from evennia_extensions.services.display import set_permanent_description
from integration_tests.test_city_map_journeys import CityScenery
from world.apartments.models import ApartmentHall, ApartmentSite
from world.areas.constants import AreaLevel
from world.areas.grid_services import create_room
from world.areas.models import Area
from world.character_creation.factories import BeginningsFactory
from world.character_sheets.models import CharacterSheet
from world.conditions.factories import ConditionStageFactory, SoulfrayTemplateFactory
from world.conditions.models import ConditionInstance
from world.locations.factories import LocationOwnershipFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterTechniqueFactory,
    PortalAnchorFactory,
    PortalAnchorKindFactory,
    TechniqueFactory,
    ensure_soulfray_config,
)
from world.magic.models import CharacterAnima, PortalAnchor
from world.roster.models import TenureDisplaySettings
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.friend_services import add_friend
from world.scenes.services import set_active_persona


class _TownWithATavern(CityScenery):
    """The city, with a tavern off the yard: a taproom for all, and a cellar that is not::

    old(0,1)   new(1,1)
    gate(0,0)  lane(1,0)  yard(2,0) -door- taproom - cellar
    """

    def setUp(self) -> None:
        super().setUp()
        self.tavern = self.area("The Gilded Hare", AreaLevel.BUILDING, self.east)
        self.taproom = create_room(area=self.tavern, name="Taproom", grid_x=0, grid_y=0)
        self.cellar = create_room(area=self.tavern, name="Smugglers' Cellar", grid_x=0, grid_y=1)
        self.cellar.is_public = False
        self.cellar.save()
        self.join(self.yard, "hare", "out", self.taproom)
        self.join(self.taproom, "down", "up", self.cellar)
        self.hobb = self.make_player("Hobb Tanner", room=self.taproom.objectdb)
        self.bram = self.make_player("Bram Cooper", room=self.taproom.objectdb)
        self.online(self.ysmay, self.hobb, self.bram)

    def online(self, *people: ObjectDB) -> None:
        sessions = patch("evennia.SESSION_HANDLER")
        handler = sessions.start()
        self.addCleanup(sessions.stop)
        handler.get_sessions.return_value = [SimpleNamespace(puppet=each) for each in people]

    def get(self, url: str, character: ObjectDB, status: int = 200) -> dict:
        page = self.api(self.account_of(character)).get(url)
        self.assertEqual(page.status_code, status, page.content)
        return page.json()

    @staticmethod
    def tenure(character: ObjectDB):
        return CharacterSheet.objects.get(pk=character.pk).roster_entry.current_tenure

    def befriend(self, who: ObjectDB, friend: ObjectDB) -> None:
        add_friend(friender_tenure=self.tenure(who), friend_tenure=self.tenure(friend))

    def hide(self, character: ObjectDB) -> None:
        shown, _ = TenureDisplaySettings.objects.get_or_create(tenure=self.tenure(character))
        shown.appear_offline = True
        shown.save()


class TheMapAPlayerSees(_TownWithATavern):
    def city_map(self, area: Area) -> dict:
        return self.get(f"/api/areas/{area.pk}/city-map/", self.ysmay)

    def test_the_whole_layout_is_there_from_the_first_day(self) -> None:
        page = self.city_map(self.west)
        self.assertEqual(
            {(r["name"], r["x"], r["y"]) for r in page["rooms"]},
            {
                ("Gate", 0, 0),
                ("Old Street", 0, 1),
                ("Lane", 1, 0),
                ("New Street", 1, 1),
                ("Yard", 2, 0),
            },
        )
        self.assertEqual(len(page["exits"]), 10)
        # Inside a building she sees the city around it.
        self.assertEqual(self.city_map(self.tavern), page)

    def test_a_square_lists_its_public_buildings_and_their_public_rooms(self) -> None:
        self.assertEqual(
            self.city_map(self.city)["buildings"],
            [
                {
                    "room_id": self.yard.pk,
                    "area_id": self.tavern.pk,
                    "name": "The Gilded Hare",
                    "rooms": [{"id": self.taproom.pk, "name": "Taproom"}],
                }
            ],
        )

    def test_a_square_lists_the_open_rooms_inside_it(self) -> None:
        """#6095: a court off the lane, a nook off the court, and a house off the nook."""
        court = create_room(area=self.east, name="Fountain Court")
        nook = create_room(area=self.east, name="Shady Nook")
        house = self.area("Court House", AreaLevel.BUILDING, self.east)
        hall = create_room(area=house, name="Hall")
        self.join(self.lane, "court", "out", court)
        self.join(court, "nook", "out", nook)
        self.join(nook, "house", "out", hall)
        page = self.city_map(self.city)
        self.assertEqual(
            [(each["name"], each["room_id"]) for each in page["inside"]],
            [("Fountain Court", self.lane.pk), ("Shady Nook", self.lane.pk)],
        )
        houses = {each["name"]: each["room_id"] for each in page["buildings"]}
        self.assertEqual(houses, {"Court House": self.lane.pk, "The Gilded Hare": self.yard.pk})
        self.assertEqual((len(page["rooms"]), len(page["exits"])), (5, 10))

        court.published_at = None
        court.save()
        told = str(self.city_map(self.city))
        for word in ("Court", "Nook"):
            self.assertNotIn(word, told)

    def test_apartments_off_a_room_inside_a_square_are_not_on_it(self) -> None:
        """#6095: the Circle is shown, and the homes off it are not."""
        circle = create_room(area=self.west, name="Resident's Circle")
        self.join(self.gate, "circle", "out", circle)
        house = self.area("Tall House", AreaLevel.BUILDING, self.west)
        hall = create_room(area=house, name="Second Floor")
        site = ApartmentSite.objects.create(circle_id=circle.pk)
        site.beginnings.add(BeginningsFactory())
        ApartmentHall.objects.create(
            site=site, building_number=1, area=house, floor=2, wing=1, room_profile=hall
        )
        self.join(circle, "house", "out", hall)
        page = self.city_map(self.city)
        self.assertEqual(
            page["inside"],
            [{"room_id": self.gate.pk, "id": circle.pk, "name": "Resident's Circle"}],
        )
        self.assertEqual([each["name"] for each in page["buildings"]], ["The Gilded Hare"])
        self.assertNotIn("Second Floor", str(page))

    def test_nothing_closed_to_her_is_on_it_or_hinted_at(self) -> None:
        set_permanent_description(self.lane.objectdb, "A lane that smells of tar.")
        hidden = self.area("Night Market", AreaLevel.NEIGHBORHOOD, self.ward)
        draft = self.street("Unopened Street", hidden, 3, 0)
        draft.published_at = None
        draft.save()
        self.join(self.yard, "east", "west", draft)
        den = self.area("Den of Thieves", AreaLevel.BUILDING, self.west)
        hall = create_room(area=den, name="Den Hall")
        hall.is_public = False
        hall.save()
        self.join(self.gate, "grate", "out", hall)
        told = str(self.city_map(self.city))
        for word in ("Night Market", "Unopened", "Den", "grate", "Cellar", "tar"):
            self.assertNotIn(word, told)
        self.assertNotIn(str(draft.pk), told.replace(str(self.city.pk), ""))
        found = self.get("/api/areas/rooms/?search=den", self.ysmay)
        self.assertEqual(found["results"], [])

    def test_a_way_that_is_secret_from_either_side_is_not_on_it(self) -> None:
        """#6300: the door of the Hare, and then the way from the lane back to the gate."""
        for room, name in ((self.yard, "hare"), (self.lane, "west")):
            way = ObjectDB.objects.get(db_location=room.objectdb, db_key=name)
            ExitProfile.objects.create(objectdb=way, search_level=2)
        page = self.city_map(self.city)
        self.assertEqual((len(page["rooms"]), len(page["exits"])), (5, 8))
        ends = {(each["from_room_id"], each["to_room_id"]) for each in page["exits"]}
        self.assertFalse(ends & {(self.gate.pk, self.lane.pk), (self.lane.pk, self.gate.pk)})
        self.assertNotIn("Gilded Hare", str(page))

    def test_a_room_is_found_by_its_name_or_its_buildings(self) -> None:
        for words in ("taproom", "gilded"):
            found = self.get(f"/api/areas/rooms/?search={words}", self.ysmay)["results"]
            self.assertEqual(
                found,
                [{"id": self.taproom.pk, "name": "Taproom", "area_name": "The Gilded Hare"}],
            )

    def test_a_kingdom_has_no_city_map(self) -> None:
        realm = self.area("The Realm", AreaLevel.KINGDOM, None)
        self.get(f"/api/areas/{realm.pk}/city-map/", self.ysmay, status=404)

    def test_a_bigger_city_asks_the_database_no_more(self) -> None:
        def asked() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.city_map(self.city)
            return len(queries)

        ContentType.objects.get_for_model(Area)
        asked()
        small = asked()
        for number in range(8):
            street = self.street(f"Row {number}", self.east, 3 + number, 0)
            house = self.area(f"House {number}", AreaLevel.BUILDING, self.east)
            self.join(street, "door", "out", create_room(area=house, name=f"Hall {number}"))
        self.assertLessEqual(asked(), small)


class FollowingDirections(_TownWithATavern):
    def setUp(self) -> None:
        super().setUp()
        self.connect_telnet(self.ysmay)
        self.watch(self.ysmay)

    def telnet(self, caller: ObjectDB, line: str) -> str:
        return strip_ansi(super().telnet(caller, line))

    def at(self, room: RoomProfile) -> None:
        self.assertEqual(self.ysmay.location, room.objectdb)

    def assertGuided(self, line: str) -> None:  # noqa: N802 - unittest style
        self.assertIn(line, strip_ansi(self.said(self.ysmay)))

    def shown(self) -> dict | None:
        """The directions on Ysmay's page."""
        from flows.service_functions.serializers.room_state import build_room_state_payload

        room = self.ysmay.location
        return build_room_state_payload(self.ysmay.scene_state, room.scene_state)["directions"]

    def test_she_sees_friends_on_where_and_walks_to_them(self) -> None:
        self.befriend(self.ysmay, self.hobb)
        listed = self.telnet(self.ysmay, "where")
        self.assertIn("The Gilded Hare - Taproom: Bram, Hobb", listed)

        told = self.telnet(self.ysmay, "directions hobb")
        self.assertIn("Directions to Taproom: east (3 rooms away).", told)
        # Nothing moves her: she can stay and pose as long as she likes.
        self.at(self.gate)
        self.telnet(self.ysmay, "pose watches the street.")
        self.at(self.gate)
        self.assertIn("east (3 rooms away)", self.telnet(self.ysmay, "directions"))

        self.telnet(self.ysmay, "east")
        self.assertGuided("Directions to Taproom: east (2 rooms away).")
        self.telnet(self.ysmay, "east")
        self.assertGuided("Directions to Taproom: hare (1 room away).")
        self.telnet(self.ysmay, "hare")
        self.at(self.taproom)
        self.assertTold(self.ysmay, "You have arrived: Taproom.")
        self.assertIsNone(self.shown())
        self.assertIn("aren't following", self.telnet(self.ysmay, "directions"))

    def test_a_wrong_turn_finds_a_new_way(self) -> None:
        self.telnet(self.ysmay, "directions the gilded hare")
        self.telnet(self.ysmay, "north")
        self.at(self.old)
        # Old Street, New Street, Lane, Yard, Taproom.
        self.assertGuided("(4 rooms away)")
        self.assertEqual(self.shown()["steps"][-1]["exit_name"], "hare")

    def test_the_page_marks_the_next_exit_until_she_stops(self) -> None:
        self.assertIsNone(self.shown())
        result = self.web(self.ysmay, "directions", target=self.yard.pk).detail
        self.assertTrue(result.success, result.message)
        page = self.shown()
        self.assertEqual((page["destination_id"], page["destination"]), (self.yard.pk, "Yard"))
        east = ObjectDB.objects.get(db_location=self.gate.objectdb, db_key="east")
        self.assertEqual(
            page["steps"][0],
            {"exit_id": east.pk, "exit_name": "east", "room_id": self.lane.pk},
        )
        self.assertEqual([step["room_id"] for step in page["steps"]], [self.lane.pk, self.yard.pk])
        self.assertTrue(self.web(self.ysmay, "stop_directions").detail.success)
        self.assertIsNone(self.shown())
        self.at(self.gate)

    def test_a_way_that_closes_waits_for_another(self) -> None:
        self.telnet(self.ysmay, "directions yard")
        door = ObjectDB.objects.get(db_location=self.lane.objectdb, db_key="east")
        ExitProfile.objects.create(objectdb=door, is_locked=True)
        self.telnet(self.ysmay, "north")
        self.assertGuided("Directions to Yard: no clear public path from here.")
        self.assertFalse(self.shown()["steps"])
        door.exit_profile.is_locked = False
        door.exit_profile.save()
        self.telnet(self.ysmay, "south")
        self.assertGuided("Directions to Yard: east (2 rooms away).")

    def test_no_directions_lead_through_a_secret_exit(self) -> None:
        """#6300: they answer for the public ways, for its finders too."""
        door = ObjectDB.objects.get(db_location=self.yard.objectdb, db_key="hare")
        profile = ExitProfile.objects.create(objectdb=door, search_level=2)
        profile.found_by.add(self.ysmay.sheet_data)
        self.assertIn("no clear public path", self.telnet(self.ysmay, "directions taproom"))

    def test_no_directions_lead_to_a_closed_room_or_a_draft(self) -> None:
        self.assertIn("No public place", self.telnet(self.ysmay, "directions smugglers' cellar"))
        for closed in (self.cellar, self.lane):
            if closed is self.lane:
                closed.published_at = None
                closed.save()
            result = self.web(self.ysmay, "directions", target=closed.pk).detail
            self.assertEqual(result.message, "There's no clear public path there.")
        # The lane is not open yet, so the way goes round by New Street, and that ends there.
        self.assertIn("no clear public path", self.telnet(self.ysmay, "directions yard"))
        self.assertIsNone(self.shown())

    def test_asking_again_puts_away_a_way_that_has_closed(self) -> None:
        self.telnet(self.ysmay, "directions yard")
        door = ObjectDB.objects.get(db_location=self.lane.objectdb, db_key="east")
        ExitProfile.objects.create(objectdb=door, is_locked=True)
        self.assertIn("no clear public path", self.telnet(self.ysmay, "directions yard"))
        self.assertIsNone(self.shown())

    def test_a_name_that_fits_two_places_is_asked_about(self) -> None:
        inn = self.area("The Blind Owl", AreaLevel.BUILDING, self.west)
        other = create_room(area=inn, name="Taproom")
        self.join(self.old, "owl", "out", other)
        told = self.telnet(self.ysmay, "directions taproom")
        self.assertIn("Several places fit that name", told)
        self.assertIn("Taproom, The Blind Owl", told)
        told = self.telnet(self.ysmay, "directions taproom, the blind owl")
        self.assertIn("Directions to Taproom: north (2 rooms away).", told)

    def test_somebody_on_the_list_is_found_in_an_apartment_hall(self) -> None:
        """The halls are on no map and in no search, but ``where`` names who is in them."""
        house = self.area("Tall House", AreaLevel.BUILDING, self.west)
        hall = create_room(area=house, name="Second Floor")
        site = ApartmentSite.objects.create(circle_id=self.lane.pk)
        site.beginnings.add(BeginningsFactory())
        ApartmentHall.objects.create(
            site=site, building_number=1, area=house, floor=2, wing=1, room_profile=hall
        )
        self.join(self.lane, "house", "out", hall)
        self.hobb.location = hall.objectdb
        self.assertIn("Second Floor: Hobb", strip_ansi(self.telnet(self.ysmay, "where")))
        self.assertIn(
            "Directions to Second Floor: east (2 rooms away).",
            self.telnet(self.ysmay, "directions hobb"),
        )
        self.telnet(self.ysmay, "directions stop")
        result = self.web(self.ysmay, "directions", target=hall.pk).detail
        self.assertTrue(result.success, result.message)
        self.assertIn("No public place", self.telnet(self.ysmay, "directions second floor"))
        # Off the list again, he gives the hall no directions either.
        self.hide(self.hobb)
        self.assertFalse(self.web(self.ysmay, "directions", target=hall.pk).detail.success)

    def test_the_walk_is_gone(self) -> None:
        told = self.telnet(self.ysmay, "travel yard")
        self.assertIn("Command 'travel yard' is not available", told)
        self.at(self.gate)

    def test_somebody_hidden_is_on_no_list_and_has_no_directions(self) -> None:
        self.hide(self.bram)
        self.assertNotIn("Bram", self.telnet(self.ysmay, "where"))
        self.assertEqual(
            self.telnet(self.ysmay, "directions bram").replace("bram", "x"),
            self.telnet(self.ysmay, "directions nobodyatall").replace("nobodyatall", "x"),
        )
        # Hiding is about the list: anybody in the room sees them there.
        self.telnet(self.ysmay, "directions hobb")
        for way in ("east", "east", "hare"):
            self.telnet(self.ysmay, way)
        self.assertIn("Bram", self.telnet(self.ysmay, "look"))


class ThroughAPortal(_TownWithATavern):
    """A portal is the one way a character crosses the city in one step, typed or pressed."""

    def setUp(self) -> None:
        super().setUp()
        kind = PortalAnchorKindFactory()
        PortalAnchorFactory(room_profile=self.gate, kind=kind, name="a silvered mirror")
        PortalAnchorFactory(room_profile=self.taproom, kind=kind, name="a smoky glass")
        CharacterAnimaFactory(character=self.ysmay.sheet_data, current=10, maximum=10)
        CharacterTechniqueFactory(
            character=self.ysmay.sheet_data, technique=TechniqueFactory(travel_anchor_kind=kind)
        )

    def test_she_names_where_it_leads(self) -> None:
        told = self.telnet(self.ysmay, "portal to yard")
        self.assertIn("No portal of yours leads there.", told)
        self.assertIn("Taproom (a smoky glass)", told)
        self.assertEqual(self.ysmay.location, self.gate.objectdb)
        self.telnet(self.ysmay, "portal to taproom")
        self.assertEqual(self.ysmay.location, self.taproom.objectdb)
        self.telnet(self.ysmay, "portal to silvered mirror")
        self.assertEqual(self.ysmay.location, self.gate.objectdb)

    def test_without_one_she_is_refused(self) -> None:
        self.assertIn("No portal of yours", self.telnet(self.hobb, "portal to gate"))
        result = self.web(self.hobb, "travel_to", target=self.gate.pk).detail
        self.assertEqual(result.message, "No portal of yours leads there.")
        self.assertEqual(self.hobb.location, self.taproom.objectdb)


class ThroughACityGate(_TownWithATavern):
    """#6274: a gate takes any Gifted character, for 1 anima, to the hub and back only.

    The gates stand at the Gate, the Taproom and the Yard, and the Taproom is the hub.
    """

    def setUp(self) -> None:
        super().setUp()
        self.kind = PortalAnchorKindFactory(
            name="Old Gate",
            departure_verb="vanishes into",
            arrival_verb="stumbles out of",
            gifted_anima_cost=1,
            hub_room=self.taproom,
        )
        for room, name in (
            (self.gate, "the harbor gate"),
            (self.taproom, "the hub gate"),
            (self.yard, "the yard gate"),
        ):
            PortalAnchorFactory(room_profile=room, kind=self.kind, name=name)
        CharacterAuraFactory(character=self.ysmay.sheet_data)
        CharacterAnimaFactory(character=self.ysmay.sheet_data, current=2, maximum=10)
        self.cole = self.make_player("Cole Fisher", room=self.gate.objectdb)
        self.watch(self.cole, self.bram)

    def anima(self) -> int:
        return CharacterAnima.objects.get(character=self.ysmay.sheet_data).current

    def offered(self, who: ObjectDB) -> list[str]:
        page = self.get("/api/locations/portal-destinations/", who)
        return [row["room_name"] for row in page["results"]]

    def test_she_goes_to_the_hub_and_back_with_no_technique(self) -> None:
        self.assertEqual(self.offered(self.ysmay), ["Taproom"])
        result = self.web(self.ysmay, "travel_to", target=self.taproom.pk).detail
        self.assertTrue(result.success, result.message)
        self.assertEqual(self.ysmay.location, self.taproom.objectdb)
        self.assertEqual(self.anima(), 1)
        self.assertTold(self.cole, "Ysmay vanishes into the harbor gate.")
        self.assertTold(self.bram, "Ysmay stumbles out of the hub gate.")

        self.assertEqual(self.offered(self.ysmay), ["Gate", "Yard"])
        self.telnet(self.ysmay, "portal to gate")
        self.assertEqual(self.ysmay.location, self.gate.objectdb)
        self.assertEqual(self.anima(), 0)
        self.assertTold(self.bram, "Ysmay vanishes into the hub gate.")
        self.assertTold(self.cole, "Ysmay stumbles out of the harbor gate.")

    def test_no_gate_joins_two_cities(self) -> None:
        result = self.web(self.ysmay, "travel_to", target=self.yard.pk).detail
        self.assertEqual(result.message, "No portal of yours leads there.")
        self.assertEqual(self.ysmay.location, self.gate.objectdb)
        self.assertEqual(self.anima(), 2)

    def test_away_from_a_gate_none_is_offered(self) -> None:
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.offered(self.ysmay), [])
        self.assertFalse(self.web(self.ysmay, "travel_to", target=self.taproom.pk).detail.success)

    def test_a_character_with_no_magic_is_refused(self) -> None:
        self.assertEqual(self.offered(self.cole), [])
        self.assertIn("No portal of yours", self.telnet(self.cole, "portal to taproom"))
        self.assertEqual(self.cole.location, self.gate.objectdb)

    def test_a_second_gate_of_a_city_only_leads_out(self) -> None:
        staff = self.account_of(self.cole)
        staff.is_staff = True
        staff.save()
        staff_room = {"room_id": self.yard.pk, "kind_name": "Old Gate", "name": "the old gate"}
        for _ in range(2):  # taken down and put up again under the same key
            old = PortalAnchor.objects.active().get(room_profile=self.yard)
            self.web(self.cole, "staff_remove_portal_anchor", anchor_id=old.pk)
            placed = self.web(
                self.cole, "staff_place_portal_anchor", **staff_room, is_network_open=False
            ).detail
            self.assertTrue(placed.success, placed.message)
        LocationOwnershipFactory(
            on_room=True,
            room_profile=self.yard,
            holder_persona=self.ysmay.sheet_data.primary_persona,
        )
        self.web(self.ysmay, "travel_to", target=self.taproom.pk)
        self.assertEqual(self.offered(self.ysmay), ["Gate"])
        self.assertIn("No portal of yours", self.telnet(self.ysmay, "portal to yard"))

        self.ysmay.move_to(self.yard.objectdb, quiet=True)
        self.assertEqual(self.offered(self.ysmay), ["Taproom"])
        self.telnet(self.ysmay, "portal to taproom")
        self.assertEqual(self.ysmay.location, self.taproom.objectdb)
        self.assertTold(self.bram, "Ysmay stumbles out of the hub gate.")

    def test_staff_cannot_remove_the_hub_room(self) -> None:
        staff = self.account_of(self.cole)
        staff.is_staff = True
        staff.save()
        empty = self.make_room("Old Square").room_profile
        self.kind.hub_room = empty
        self.kind.save()
        result = self.web(self.cole, "staff_remove_room", room_id=empty.pk).detail
        self.assertEqual(result.message, "This room is the hub of a portal anchor kind.")
        self.assertTrue(RoomProfile.objects.filter(pk=empty.pk).exists())

    def test_lack_of_anima_brings_soulfray_and_never_a_refusal(self) -> None:
        soulfray = SoulfrayTemplateFactory()
        ConditionStageFactory(condition=soulfray, stage_order=1, severity_threshold=1)
        ensure_soulfray_config()
        anima = CharacterAnima.objects.get(character=self.ysmay.sheet_data)
        anima.current = 0
        anima.save()
        suffered = ConditionInstance.objects.filter(target=self.ysmay, condition=soulfray)
        self.assertFalse(suffered.exists())

        result = self.web(self.ysmay, "travel_to", target=self.taproom.pk).detail

        self.assertTrue(result.success, result.message)
        self.assertEqual(self.ysmay.location, self.taproom.objectdb)
        self.assertEqual(self.anima(), 0)
        self.assertGreater(suffered.get().severity, 0)

    def test_the_gates_cost_stands_for_one_who_knows_a_technique(self) -> None:
        CharacterTechniqueFactory(
            character=self.ysmay.sheet_data,
            technique=TechniqueFactory(travel_anchor_kind=self.kind, anima_cost=2),
        )
        self.telnet(self.ysmay, "portal to taproom")
        self.assertEqual(self.ysmay.location, self.taproom.objectdb)
        self.assertEqual(self.anima(), 1)

    def test_the_gifted_still_need_a_technique_for_any_other_portal(self) -> None:
        mirror = PortalAnchorKindFactory(name="Mirror")
        for room in (self.gate, self.yard):
            PortalAnchorFactory(room_profile=room, kind=mirror, name="a mirror")
        self.assertIn("No portal of yours", self.telnet(self.ysmay, "portal to yard"))
        CharacterTechniqueFactory(
            character=self.ysmay.sheet_data,
            technique=TechniqueFactory(travel_anchor_kind=mirror, anima_cost=2),
        )
        self.telnet(self.ysmay, "portal to yard")
        self.assertEqual(self.ysmay.location, self.yard.objectdb)
        self.assertEqual(self.anima(), 0)

    def test_even_the_owner_of_the_room_neither_installs_nor_dissolves_one(self) -> None:
        LocationOwnershipFactory(
            on_room=True,
            room_profile=self.gate,
            holder_persona=self.ysmay.sheet_data.primary_persona,
        )
        for told in (
            self.telnet(self.ysmay, "portal/install Old Gate=my own gate"),
            self.telnet(self.ysmay, "portal/dissolve Old Gate"),
        ):
            self.assertIn("'Old Gate' not found.", told)
        self.assertEqual(PortalAnchor.objects.active().filter(kind=self.kind).count(), 3)


class WhoIsOutAndWhere(_TownWithATavern):
    def where(self, viewer: ObjectDB) -> list[dict]:
        return self.get("/api/areas/presence/", viewer)["where"]

    def test_the_rooms_carry_their_place_and_their_people(self) -> None:
        self.befriend(self.ysmay, self.hobb)
        tavern, gate = self.where(self.ysmay)
        self.assertEqual(
            [area["name"] for area in tavern["areas"]],
            ["Harbor City", "Old Town", "East Side", "The Gilded Hare"],
        )
        self.assertEqual((tavern["room_id"], tavern["room_name"]), (self.taproom.pk, "Taproom"))
        self.assertEqual(
            [(p["name"], p["first_name"], p["is_friend"]) for p in tavern["people"]],
            [("Bram Cooper", "Bram", False), ("Hobb Tanner", "Hobb", True)],
        )
        self.assertEqual([p["name"] for p in gate["people"]], ["Ysmay"])
        # Bram has made no friends, so nobody is marked for him.
        self.assertFalse(any(p["is_friend"] for r in self.where(self.bram) for p in r["people"]))

    def test_a_mask_does_not_show_whose_friend_is_under_it(self) -> None:
        self.befriend(self.ysmay, self.hobb)
        mask = PersonaFactory(
            character_sheet=self.hobb.sheet_data,
            persona_type=PersonaType.TEMPORARY,
            name="Fox Mask",
        )
        set_active_persona(self.hobb.sheet_data, mask)
        people = {p["name"]: p["is_friend"] for r in self.where(self.ysmay) for p in r["people"]}
        self.assertEqual(people, {"Bram Cooper": False, "Fox Mask": False, "Ysmay": False})
        self.assertIn("None of your friends", self.telnet(self.ysmay, "where friends"))

    def test_private_rooms_and_hidden_people_are_left_out(self) -> None:
        self.bram.location = self.cellar.objectdb
        self.hide(self.hobb)
        self.assertEqual([room["room_name"] for room in self.where(self.ysmay)], ["Gate"])
        PlayerAllowList.objects.create(
            owner=self.tenure(self.hobb).player_data,
            allowed_player=self.tenure(self.ysmay).player_data,
        )
        self.assertEqual(
            [room["room_name"] for room in self.where(self.ysmay)], ["Taproom", "Gate"]
        )

    def test_a_room_not_open_yet_is_not_named(self) -> None:
        self.taproom.published_at = None
        self.taproom.save()
        self.assertEqual([room["room_name"] for room in self.where(self.ysmay)], ["Gate"])

    def test_the_typed_list_can_be_narrowed(self) -> None:
        self.assertIn("None of your friends", self.telnet(self.ysmay, "where friends"))
        self.befriend(self.ysmay, self.hobb)
        for line in ("where friends", "where/friends", "where tanner"):
            told = self.telnet(self.ysmay, line)
            self.assertIn("Taproom: Bram, |gHobb|n", told, line)
            self.assertNotIn("Gate", told, line)
        self.assertIn("Nobody of that name", self.telnet(self.ysmay, "where Zed"))

    def test_a_crowd_asks_the_database_no_more(self) -> None:
        def asked(*people: ObjectDB) -> int:
            self.online(*people)
            self.where(self.ysmay)
            with CaptureQueriesContext(connection) as queries:
                self.where(self.ysmay)
            return len(queries)

        few = asked(self.ysmay, self.hobb)
        crowd = [self.make_player(f"Guest {n}", room=self.taproom.objectdb) for n in range(6)]
        self.assertLessEqual(asked(self.ysmay, self.hobb, *crowd), few)
