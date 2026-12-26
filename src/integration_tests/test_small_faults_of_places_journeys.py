"""Journeys for small faults in exits, voyages and the building page.

The house is the one let room's (``OneDoorCase``); the road is the walking party's
(``OnTheRoadTogether``).
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.models import ExitProfile
from evennia_extensions.services.exits import set_locked
from integration_tests.test_keeping_a_house_journeys import exit_between
from integration_tests.test_one_door_journeys import OneDoorCase
from integration_tests.test_shaping_the_house_journeys import (
    exit_named,
    exits_named,
    room_in_building,
)
from integration_tests.test_voyage_party_journeys import OnTheRoadTogether
from world.locations.constants import LocationRole
from world.travel.models import Voyage


class ExitNames(OneDoorCase):
    @tag("regression")
    def test_a_room_does_not_get_two_exits_of_one_name(self) -> None:
        """Regression for a second exit of the same name, which the name then cannot pick."""
        self.stand(self.owner, self.hall)
        for line in (
            "room/addexit Small Room there=West back=ladder",
            "room/addexit Small Room there=hatch back=east",
        ):
            self.assertIn("already an exit called", self.telnet(self.owner, line), line)
        self.assertEqual(exits_named(self.hall), ["out", "west"])
        self.assertEqual(exits_named(self.let), ["east"])

        self.assertIn("already an exit called", self.telnet(self.owner, "room/renameexit west=out"))
        self.assertIn("Exit renamed.", self.telnet(self.owner, "room/renameexit west=West"))
        self.assertIn(
            "Linked to Small Room.",
            self.telnet(self.owner, "room/addexit Small Room there=north back=south"),
        )
        self.assertIn("already an exit called", self.telnet(self.owner, "room/dig north=Cellar"))
        self.assertEqual(exits_named(self.hall), ["West", "north", "out"])


class AnOldLock(OneDoorCase):
    @tag("regression")
    def test_a_second_way_in_does_not_turn_an_old_lock_around(self) -> None:
        """Regression for a lock guarding the other room once a second way was added."""
        nook, _ = room_in_building(self, "Nook", self.area, size=None, grid=(1, 0, 0))
        exit_between("north", self.hall, nook)
        exit_between("south", nook, self.hall)
        self.stand(self.owner, nook)
        self.assertIn("You lock south.", self.telnet(self.owner, "lock south"))
        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.hall)

        self.stand(self.owner, self.hall)
        self.assertIn(
            "Linked to Nook.",
            self.telnet(self.owner, "room/addexit Nook there=hatch back=ladder"),
        )

        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.hall)
        self.assertEqual(self.walk(self.stranger, nook, "south"), self.hall)
        self.assertEqual(self.walk(self.stranger, self.hall, "hatch"), nook)

    @tag("regression")
    def test_the_stronger_of_two_locks_stays_on_the_door(self) -> None:
        """Regression for a weak lock taking the place of a strong one on the same door."""
        nook, _ = room_in_building(self, "Nook", self.area, size=None, grid=(1, 0, 0))
        levels = {"north": 5, "south": 1}
        for name, (start, end) in {"north": (self.hall, nook), "south": (nook, self.hall)}.items():
            exit_obj = exit_between(name, start, end)
            profile = ExitProfile.get_or_create_for_exit(exit_obj)
            profile.lock_level = levels[name]
            profile.save(update_fields=["lock_level"])
            set_locked(exit_obj, True)

        self.stand(self.owner, self.hall)
        self.assertIn(
            "Linked to Nook.",
            self.telnet(self.owner, "room/addexit Nook there=hatch back=ladder"),
        )

        north = ExitProfile.objects.get(objectdb=exit_named(self.hall, "north"))
        self.assertEqual((north.is_locked, north.lock_level), (True, 5))
        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.hall)


class BarsAndALetHall(OneDoorCase):
    def setUp(self) -> None:
        super().setUp()
        self.nook, _ = room_in_building(self, "Nook", self.area, size=None, grid=(1, 0, 0))
        exit_between("north", self.hall, self.nook)
        self.south = exit_between("south", self.nook, self.hall)
        self.stand(self.owner, self.hall)

    def join(self) -> str:
        return self.telnet(self.owner, "room/addexit Nook there=hatch back=ladder")

    @tag("regression")
    def test_bars_set_inside_still_guard_the_same_room(self) -> None:
        """Regression for bars guarding the other room once a second way was added."""
        self.bar(self.south)
        self.assertIn("Linked to Nook.", self.join())
        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.hall)
        self.assertEqual(self.walk(self.stranger, self.nook, "south"), self.hall)

    @tag("regression")
    def test_a_way_that_would_turn_a_lock_around_is_refused(self) -> None:
        """Regression for a second way turning a lock toward a room held closer."""
        self.grant(self.tenant, self.hall_profile, LocationRole.TENANT)
        self.stand(self.owner, self.nook)
        self.assertIn("You lock south.", self.telnet(self.owner, "lock south"))
        self.stand(self.owner, self.hall)
        self.assertIn("Unlock it first.", self.join())
        self.assertEqual(exits_named(self.nook), ["south"])

        self.assertIn("You unlock north.", self.telnet(self.owner, "unlock north"))
        self.assertIn("Linked to Nook.", self.join())


class TheBuildingPage(OneDoorCase):
    def may_appoint(self, character) -> dict[str, bool]:
        page = self.api(self.account_of(character)).get(
            f"/api/buildings/manager/{self.building.pk}/"
        )
        self.assertEqual(page.status_code, 200, page.content)
        return {room["name"]: room["may_appoint_trustee"] for room in page.json()["rooms"]}

    @tag("regression")
    def test_only_the_owner_is_told_they_may_appoint_a_trustee(self) -> None:
        """Regression for a trustee being offered "Appoint a trustee"."""
        self.assertEqual(self.may_appoint(self.owner), {"Hall": True, "Small Room": True})
        self.assertEqual(self.may_appoint(self.trustee), {"Hall": False, "Small Room": False})


class OneVoyageAtATime(OnTheRoadTogether):
    @tag("regression")
    def test_a_second_voyage_is_refused(self) -> None:
        """Regression for starting another voyage while one had not departed."""
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.assertIn("already on a voyage", self.telnet(self.ysmay, "voyage Stonebridge"))
        self.assertEqual(Voyage.objects.count(), 1)

        self.telnet(self.ysmay, "voyage stop")
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.assertEqual(Voyage.objects.count(), 2)
