"""Journeys for apartment rooms: a bedroom for every new character (#5819).

The expected behaviour is the owner's rules in the issue. Ysmay and Hobb have bedrooms off
one hall of a building that opens off the Circle; Wren lives elsewhere and has no key.
The scenario is built once; the class keeps primary keys and flushes the identity map on
its last line.
"""

from __future__ import annotations

import contextlib
import threading
from unittest.mock import patch

from django.db import IntegrityError, connection, transaction
from django.db.models import QuerySet
from django.test import TransactionTestCase, tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils import create
from evennia.utils.idmapper.models import flush_cache

from actions.definitions.world_builder import StaffSetExitDetailAction
from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile, RoomSizeTier
from integration_tests.harness import JourneyCase, untouched_post
from integration_tests.test_keeping_a_house_journeys import exit_between
from world.apartments import services as apartment_services
from world.apartments.constants import (
    DOOR_NOT_FORCEABLE_MESSAGE,
    FLOORS_PER_BUILDING,
    SLOTS_PER_HALL,
    ApartmentPiece,
    Wing,
)
from world.apartments.doors import visitor_rooms, without_apartments
from world.apartments.models import ApartmentHall, ApartmentRoom, ApartmentSite
from world.apartments.services import discarding_rooms_on_failure, grant_apartment, homes_of
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.services import get_room_profile
from world.buildings.factories import BuildingFactory
from world.buildings.room_services import exit_pair
from world.character_creation.factories import (
    BeginningsFactory,
    BeginningTraditionFactory,
    make_unknown_upbringing,
)
from world.character_creation.models import Beginnings
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet, Gender
from world.character_sheets.types import ActivityState, LifecycleState
from world.combat.services.thing_damage import things_to_strike
from world.locations.models import LocationTenancy
from world.locations.services import transfer_ownership
from world.missions.constants import ConflictMode, MissionStatus, NodeLocationMode, OptionKind
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionInstance
from world.missions.services.run import share_mission, staff_assign_mission
from world.roster.services.activity import mark_character_active
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.models import Persona
from world.scenes.real_person import objects_for_page
from world.scenes.services import active_persona_for_sheet
from world.seeds.modifier_values import seed_location_stat_bounds
from world.stories.constants import BeatOutcome

BEDROOM = "Bedroom"
BEDROOM_TEXT = "A bedroom."


def _circle(case: JourneyCase) -> int:
    """A Circle in a ward; its pk (the room's and the profile's)."""
    room = case.make_room("The Circle")
    profile = get_room_profile(room)
    profile.area = AreaFactory(level=AreaLevel.WARD)
    profile.save()
    return profile.pk


class ApartmentScenario(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        circle = _circle(cls)
        site = ApartmentSite.objects.create(circle_id=circle)
        site.beginnings.add(BeginningsFactory())
        cls.site_pk = site.pk
        residents = []
        for name in ("Ysmay", "Hobb"):
            character = cls.make_player(name, room=ObjectDB.objects.get(pk=circle))
            residents.append(character)
            grant_apartment(character.character_sheet, site)
        wren = cls.make_player("Wren", room=ObjectDB.objects.get(pk=circle))
        cls.ysmay_pk, cls.hobb_pk, cls.wren_pk = *(r.pk for r in residents), wren.pk
        flush_cache()

    def who(self, pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    def room_of(self, pk: int) -> ApartmentRoom:
        return ApartmentRoom.objects.get(site_id=self.site_pk, resident_id=pk)

    def hall(self) -> ObjectDB:
        return self.room_of(self.ysmay_pk).hall.room_profile.objectdb

    def bedroom(self, pk: int) -> ObjectDB:
        return self.room_of(pk).room_profile.objectdb

    def stand_in(self, pk: int, room: ObjectDB) -> ObjectDB:
        character = self.who(pk)
        character.location = room
        character.save()
        return character

    def walk(self, character: ObjectDB, exit_name: str) -> ObjectDB:
        self.telnet(character, exit_name)
        return character.location


class TheDoorTests(ApartmentScenario):
    def test_two_residents_share_a_hall_and_their_doors_bear_their_names(self) -> None:
        wren = self.stand_in(self.wren_pk, self.hall())
        told = self.telnet(wren, "look")
        self.assertIn("Ysmay", told)
        self.assertIn("Hobb", told)
        self.assertEqual(self.room_of(self.ysmay_pk).slot, 1)
        self.assertEqual(self.room_of(self.hobb_pk).slot, 2)
        self.assertEqual(self.room_of(self.ysmay_pk).hall, self.room_of(self.hobb_pk).hall)
        self.assertEqual(self.who(self.ysmay_pk).home, self.bedroom(self.ysmay_pk))

    @tag("regression")
    def test_a_residents_name_means_the_resident_before_their_door(self) -> None:
        """Regression for #5819. A door bears its resident's name, and a lookup found both."""
        wren = self.stand_in(self.wren_pk, self.hall())
        self.stand_in(self.ysmay_pk, self.hall())
        self.assertEqual(wren.search("Ysmay", quiet=True), [self.who(self.ysmay_pk)])
        self.assertNotIn("More than one", self.telnet(wren, "look Ysmay"))

        # Out of the hall, the name near Wren means the door, and anywhere it means her.
        self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        door = self.room_of(self.ysmay_pk).door.objectdb
        self.assertEqual(wren.search("Ysmay", quiet=True), [door])
        ysmay = self.who(self.ysmay_pk)
        self.assertEqual(wren.search("Ysmay", global_search=True, quiet=True), [ysmay])
        self.assertEqual(objects_for_page("Ysmay"), [ysmay])

    def test_a_stranger_is_refused_and_a_guest_key_opens_the_door_from_the_hall(self) -> None:
        wren = self.stand_in(self.wren_pk, self.hall())
        self.assertEqual(self.walk(wren, "Ysmay"), self.hall())

        ysmay = self.stand_in(self.ysmay_pk, self.hall())
        self.assertEqual(self.walk(ysmay, "Ysmay"), self.bedroom(self.ysmay_pk))
        self.stand_in(self.wren_pk, self.bedroom(self.ysmay_pk))
        self.telnet(ysmay, "room/key Wren")

        wren = self.stand_in(self.wren_pk, self.hall())
        self.assertEqual(self.walk(wren, "Ysmay"), self.bedroom(self.ysmay_pk))
        # A guest may leave a locked room, and may not work the lock.
        door = self.room_of(self.ysmay_pk).door
        self.assertTrue(door.is_locked)
        self.assertEqual(self.walk(wren, "out"), self.hall())

    def test_the_resident_locks_and_unlocks_the_door_from_inside(self) -> None:
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        self.telnet(ysmay, "unlock out")
        wren = self.stand_in(self.wren_pk, self.hall())
        self.assertEqual(self.walk(wren, "Ysmay"), self.bedroom(self.ysmay_pk))
        self.telnet(ysmay, "lock out")
        self.assertTrue(self.room_of(self.ysmay_pk).door.is_locked)
        self.assertEqual(self.walk(wren, "out"), self.hall())
        self.assertEqual(self.walk(wren, "Ysmay"), self.hall())

    @tag("regression")
    def test_a_locked_bedroom_says_that_it_is_locked(self) -> None:
        """Regression for #6125. A visitor read "You cannot go that way." at a closed door."""
        wren = self.stand_in(self.wren_pk, self.hall())
        door = self.room_of(self.ysmay_pk).door.objectdb

        self.assertIn("That way is locked.", self.telnet(wren, "Ysmay"))
        self.assertEqual(
            self._door_menu(wren, door)["traverse_exit"]["reasons"], ["That way is locked."]
        )

        sheet = CharacterSheet.objects.get(pk=self.ysmay_pk)
        sheet.activity_state = ActivityState.INACTIVE
        sheet.save()
        by_menu = {"menu_target": {"kind": "exits", "target_id": door.pk}}
        refused = self.web(wren, "traverse_exit", **by_menu).detail.message
        self.assertEqual(refused, "You cannot go that way.")

        attic = self.make_room("Attic")
        exit_between("north", self.hall(), attic)
        attic.room_profile.published_at = None
        attic.room_profile.save(update_fields=["published_at"])
        self.assertIn("You cannot go that way.", self.telnet(wren, "north"))

    def _door_menu(self, character: ObjectDB, door: ObjectDB) -> dict[str, dict]:
        url = reverse("actions:target-menu", args=[character.pk, "exits", door.pk])
        response = self.api(self.account_of(character)).get(url)
        return {row["key"]: row for row in response.json()["entries"]}

    @tag("regression")
    def test_the_exit_menu_locks_and_unlocks_a_residents_door(self) -> None:
        """Regression for #6125. A resident had to know the typed command to let anyone in."""
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        door = self.room_of(self.ysmay_pk).door.objectdb
        way_out = exit_pair(door)[1]

        menu = self._door_menu(ysmay, way_out)
        self.assertIn("unlock_exit", menu)
        self.assertNotIn("lock_exit", menu)
        self.web(ysmay, "unlock_exit", **menu["unlock_exit"]["kwargs"])
        self.assertFalse(self.room_of(self.ysmay_pk).door.is_locked)

        menu = self._door_menu(ysmay, way_out)
        self.assertNotIn("unlock_exit", menu)
        self.web(ysmay, "lock_exit", **menu["lock_exit"]["kwargs"])
        self.assertTrue(self.room_of(self.ysmay_pk).door.is_locked)

        wren = self.stand_in(self.wren_pk, self.hall())
        by_menu = {"menu_target": {"kind": "exits", "target_id": door.pk}}
        self.assertFalse({"lock_exit", "unlock_exit"} & set(self._door_menu(wren, door)))
        self.assertFalse(self.web(wren, "unlock_exit", **by_menu).detail.success)
        self.assertTrue(self.room_of(self.ysmay_pk).door.is_locked)

    @tag("regression")
    def test_the_room_panel_shows_new_words_at_once(self) -> None:
        """Regression for #6125. The panel kept the old description until the player left."""
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        wren = self.stand_in(self.wren_pk, self.bedroom(self.ysmay_pk))
        boxes = [self.mailbox(ysmay), self.mailbox(wren)]
        for person in (ysmay, wren):
            self.connect_telnet(person)

        def shown_after(act) -> list[str]:
            for box in boxes:
                box.calls.clear()
            with patch.object(type(ysmay), "has_account", True):
                act()
            sent = [
                [kw["room_state"] for _a, kw in box.calls if "room_state" in kw] for box in boxes
            ]
            return [frames[-1][1]["room"]["description"] if frames else "" for frames in sent]

        words = "A narrow bed under a round window."
        self.assertEqual(
            shown_after(lambda: self.web(ysmay, "edit_room", description=words)), [words] * 2
        )
        self.assertEqual(
            shown_after(lambda: self.telnet(ysmay, "room/restore")), [BEDROOM_TEXT] * 2
        )

    def test_the_door_cannot_be_picked_or_broken_until_the_resident_allows_it(self) -> None:
        wren = self.stand_in(self.wren_pk, self.hall())
        door = self.room_of(self.ysmay_pk).door.objectdb
        self.assertIn(DOOR_NOT_FORCEABLE_MESSAGE, self.telnet(wren, "door pick Ysmay"))
        self.assertIn(DOOR_NOT_FORCEABLE_MESSAGE, self.telnet(wren, "door break Ysmay"))
        self.assertNotIn(door, things_to_strike(self.hall()))
        self.assertIn("at your own apartment door", self.telnet(wren, "door allow Ysmay"))

        ysmay = self.stand_in(self.ysmay_pk, self.hall())
        self.assertIn("can now be picked", self.telnet(ysmay, "door allow Ysmay"))
        self.assertNotIn(DOOR_NOT_FORCEABLE_MESSAGE, self.telnet(wren, "door pick Ysmay"))
        self.assertIn(door, things_to_strike(self.hall()))

    def test_a_grant_that_is_rolled_back_leaves_no_door_behind(self) -> None:
        def doors() -> int:
            return len([each for each in self.hall().contents if each.destination])

        before = doors()
        with (
            self.assertRaises(RuntimeError),
            discarding_rooms_on_failure(),
            transaction.atomic(),
        ):
            grant_apartment(
                CharacterSheet.objects.get(pk=self.wren_pk),
                ApartmentSite.objects.get(pk=self.site_pk),
            )
            msg = "after the room was made"
            raise RuntimeError(msg)

        self.assertEqual(doors(), before)
        room = grant_apartment(
            CharacterSheet.objects.get(pk=self.wren_pk),
            ApartmentSite.objects.get(pk=self.site_pk),
        )
        self.assertEqual(room.slot, 3)
        self.assertEqual(doors(), before + 1)

    def test_a_door_answers_to_the_first_word_and_follows_a_new_name(self) -> None:
        hall = self.hall()
        circle = ApartmentSite.objects.get(pk=self.site_pk).circle.objectdb
        bryn = self.make_player("Bryn of the Marsh", room=circle)
        room = grant_apartment(bryn.character_sheet, ApartmentSite.objects.get(pk=self.site_pk))
        bryn = self.stand_in(bryn.pk, hall)
        self.assertEqual(self.walk(bryn, "bryn"), room.room_profile.objectdb)

        ysmay = self.stand_in(self.ysmay_pk, hall)
        self.account_of(ysmay).permissions.add("Developer")
        self.telnet(ysmay, "@name me=Isolt Vane")

        wren = self.stand_in(self.wren_pk, hall)
        told = self.telnet(wren, "look")
        self.assertIn("Isolt Vane", told)
        self.assertNotIn("Ysmay", told)
        ysmay = self.who(self.ysmay_pk)
        self.assertEqual(self.walk(ysmay, "isolt"), self.bedroom(self.ysmay_pk))


class AbsentResidentTests(ApartmentScenario):
    def _payload_exits(self, character: ObjectDB) -> list[str]:
        """The exits the web room panel is sent."""
        box = self.mailbox(character)
        box.calls.clear()
        self.connect_telnet(character)
        with patch.object(type(character), "has_account", True):
            character.send_room_state()
        [frame] = [kwargs["room_state"] for _args, kwargs in box.calls if "room_state" in kwargs]
        return [row["name"] for row in frame[1]["exits"]]

    def test_an_absent_residents_door_goes_and_comes_back_with_them(self) -> None:
        sheet = CharacterSheet.objects.get(pk=self.ysmay_pk)
        sheet.activity_state = ActivityState.INACTIVE
        sheet.save()
        wren = self.stand_in(self.wren_pk, self.hall())

        self.assertNotIn("Ysmay", self.telnet(wren, "look"))
        self.assertNotIn("Ysmay", self._payload_exits(wren))
        self.assertIn("Hobb", self._payload_exits(wren))
        self.telnet(self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk)), "unlock out")
        self.assertEqual(self.walk(wren, "Ysmay"), self.hall())

        # Their own door is still there for them, and the room is kept.
        ysmay = self.stand_in(self.ysmay_pk, self.hall())
        self.assertIn("Ysmay", self._payload_exits(ysmay))
        self.assertEqual(self.walk(ysmay, "Ysmay"), self.bedroom(self.ysmay_pk))
        self.stand_in(self.wren_pk, self.bedroom(self.ysmay_pk))
        self.telnet(ysmay, "room/key Wren")
        wren = self.stand_in(self.wren_pk, self.hall())
        self.assertIn("Ysmay", self._payload_exits(wren))

        LocationTenancy.objects.filter(
            tenant_persona__character_sheet_id=self.wren_pk
        ).first().delete()
        flush_cache()
        mark_character_active(CharacterSheet.objects.get(pk=self.ysmay_pk))
        self.assertIn("Ysmay", self._payload_exits(self.who(self.wren_pk)))

    def test_a_captured_or_comatose_residents_door_still_shows(self) -> None:
        sheet = CharacterSheet.objects.get(pk=self.ysmay_pk)
        wren = self.stand_in(self.wren_pk, self.hall())
        for state in (LifecycleState.CAPTURED, LifecycleState.COMA):
            with self.subTest(state=state):
                sheet.lifecycle_state = state
                sheet.save()
                self.assertIn("Ysmay", self.telnet(wren, "look"))
                self.assertIn("Ysmay", self._payload_exits(wren))

        sheet.lifecycle_state = LifecycleState.DEAD
        sheet.save()
        self.assertNotIn("Ysmay", self._payload_exits(wren))


class TemplateTests(ApartmentScenario):
    def _save_templates(
        self,
        written: dict[str, tuple[str, str]],
        *,
        delete: tuple[str, ...] = (),
        size: RoomSizeTier | None = None,
    ) -> None:
        """Save the site's admin page with these pieces written and these rows deleted."""
        url = reverse("admin:arxii_apartmentsite_change", args=[self.site_pk])
        data = untouched_post(self.client.get(url))
        total = int(data["templates-INITIAL_FORMS"])
        rows = {data[f"templates-{index}-piece"]: index for index in range(total)}
        for piece, (name, text) in written.items():
            index = rows.setdefault(piece, len(rows))
            data.update(
                {
                    f"templates-{index}-piece": piece,
                    f"templates-{index}-name": name,
                    f"templates-{index}-description": text,
                    f"templates-{index}-site": str(self.site_pk),
                    f"templates-{index}-size": str(size.pk) if size else "",
                }
            )
        for piece in delete:
            data[f"templates-{rows[piece]}-DELETE"] = "on"
        data["templates-TOTAL_FORMS"] = str(len(rows))
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.status_code)

    def test_building_and_hallway_templates_rename_and_a_deleted_one_goes_back(self) -> None:
        self.sign_in_staff()
        circle = ApartmentSite.objects.get(pk=self.site_pk).circle.objectdb
        wren = self.stand_in(self.wren_pk, circle)
        self.assertEqual(self.walk(wren, "Apartment building"), self.hall())

        roomy = RoomSizeTier.objects.create(name="Roomy", units=40)
        self._save_templates(
            {
                ApartmentPiece.BUILDING: ("Gannet House", "Weathered stone."),
                ApartmentPiece.HALLWAY: ("Gannet Landing", "A long landing."),
            },
            size=roomy,
        )
        self.assertEqual(self.room_of(self.ysmay_pk).hall.room_profile.size, roomy)

        wren = self.stand_in(self.wren_pk, circle)
        told = self.telnet(wren, "look")
        self.assertIn("Gannet House", told)
        self.assertNotIn("Apartment building", told)
        self.assertEqual(self.walk(wren, "Gannet House"), self.hall())
        told = self.telnet(wren, "look")
        self.assertIn("Gannet Landing", told)
        self.assertIn("A long landing.", told)
        area = self.room_of(self.ysmay_pk).hall.area
        self.assertEqual((area.name, area.description), ("Gannet House", "Weathered stone."))

        # A save writes only the pieces it changed: a hall named by hand keeps its name
        # while the bedrooms are renamed.
        hall = self.hall()
        hall.db_key = "The Long Landing"
        hall.save(update_fields=["db_key"])
        self._save_templates({ApartmentPiece.BEDROOM: ("Cell", "Bare boards.")})
        self.assertEqual(self.hall().key, "The Long Landing")
        self.assertEqual(self.bedroom(self.ysmay_pk).key, "Cell")

        self._save_templates({}, delete=(ApartmentPiece.BEDROOM, ApartmentPiece.BUILDING))
        self.assertEqual(self.bedroom(self.ysmay_pk).key, BEDROOM)
        wren = self.stand_in(self.wren_pk, circle)
        self.assertEqual(self.walk(wren, "Apartment building"), self.hall())

    def test_a_template_edit_reaches_untouched_rooms_only(self) -> None:
        self.sign_in_staff()
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        told = self.telnet(ysmay, "look")
        self.assertIn(BEDROOM, told)
        self.assertIn(BEDROOM_TEXT, told)
        hobb = self.stand_in(self.hobb_pk, self.bedroom(self.hobb_pk))
        self.telnet(hobb, "room/desc Nets hang from the rafters.")

        self._save_templates({ApartmentPiece.BEDROOM: ("Cell", "Bare boards.")})

        told = self.telnet(self.who(self.ysmay_pk), "look")
        self.assertIn("Cell", told)
        self.assertIn("Bare boards.", told)
        hobb = self.who(self.hobb_pk)
        told = self.telnet(hobb, "look")
        self.assertIn(BEDROOM, told)
        self.assertIn("Nets hang from the rafters.", told)

        self.telnet(hobb, "room/restore")
        told = self.telnet(hobb, "look")
        self.assertIn("Cell", told)
        self.assertIn("Bare boards.", told)


class MissionTests(ApartmentScenario):
    def test_finishing_the_sites_mission_gives_a_second_room_and_keeps_the_home(self) -> None:
        template = MissionTemplateFactory(name="Enter the watch")
        node = MissionNodeFactory(template=template, key="entry", is_entry=True)
        MissionOptionFactory(node=node)
        watch = ApartmentSite.objects.create(circle_id=_circle(self), mission_template=template)
        ysmay = self.who(self.ysmay_pk)
        home = self.bedroom(self.ysmay_pk)

        for _ in range(2):
            run = staff_assign_mission(template, ysmay)
            with self.captureOnCommitCallbacks(execute=True):
                self.telnet(ysmay, f"mission resolve {run.pk} option=1")

        [room] = ApartmentRoom.objects.filter(site=watch, resident_id=self.ysmay_pk)
        self.assertEqual(room.slot, 1)
        self.assertEqual(ysmay.home, home)
        self.assertEqual(CharacterSheet.objects.get(pk=self.ysmay_pk).current_residence_id, home.pk)

    def _run_of_two(self, beat_outcome: str) -> ApartmentSite:
        """Ysmay and Hobb end a shared mission whose only route records ``beat_outcome``."""
        template = MissionTemplateFactory(name=f"The gate, {beat_outcome}")
        node = MissionNodeFactory(
            template=template, key="entry", is_entry=True, conflict_mode=ConflictMode.GROUP_VOTE
        )
        option = MissionOptionFactory(node=node, option_kind=OptionKind.BRANCH)
        MissionOptionRouteFactory(option=option, target_node=None, beat_outcome=beat_outcome)
        site = ApartmentSite.objects.create(circle_id=_circle(self), mission_template=template)
        ysmay, hobb = self.who(self.ysmay_pk), self.who(self.hobb_pk)
        run = staff_assign_mission(template, ysmay)
        share_mission(run, hobb)
        with self.captureOnCommitCallbacks(execute=True):
            for step in ("pick", "vote"):
                for each in (ysmay, hobb):
                    self.telnet(each, f"mission {step} {run.pk} option=1")
        run.refresh_from_db()
        self.assertIsNone(run.current_node)
        return site

    def test_every_member_of_a_run_that_succeeds_gets_a_room(self) -> None:
        site = self._run_of_two(BeatOutcome.SUCCESS)
        residents = ApartmentRoom.objects.filter(site=site).values_list("resident_id", flat=True)
        self.assertCountEqual(residents, [self.ysmay_pk, self.hobb_pk])

    def test_a_run_that_fails_gives_nobody_a_room(self) -> None:
        site = self._run_of_two(BeatOutcome.FAILURE)
        self.assertFalse(ApartmentRoom.objects.filter(site=site).exists())


class HomeStepTests(ApartmentScenario):
    def _run(self, pk: int):
        template = MissionTemplateFactory(name=f"First steps {pk}")
        node = MissionNodeFactory(
            template=template, key="entry", is_entry=True, location_mode=NodeLocationMode.HOME
        )
        node.locations.set([get_room_profile(self.circle())])
        MissionOptionFactory(node=node)
        return staff_assign_mission(template, self.who(pk))

    def circle(self) -> ObjectDB:
        return ApartmentSite.objects.get(pk=self.site_pk).circle.objectdb

    def resolve(self, pk: int, room: ObjectDB, run) -> str:
        """The run's status after ``pk`` tries its first option while standing in ``room``."""
        self.telnet(self.stand_in(pk, room), f"mission resolve {run.pk} option=1")
        return MissionInstance.objects.get(pk=run.pk).status

    def test_a_home_step_leads_a_character_to_their_own_room(self) -> None:
        run = self._run(self.hobb_pk)
        self.assertEqual(self.resolve(self.hobb_pk, self.circle(), run), MissionStatus.ACTIVE)
        client = self.api(self.account_of(self.who(self.hobb_pk)))
        self.assertIn(BEDROOM, str(client.get("/api/missions/journal/").json()))
        self.assertNotEqual(
            self.resolve(self.hobb_pk, self.bedroom(self.hobb_pk), run), MissionStatus.ACTIVE
        )

    def test_each_member_of_a_shared_run_is_led_to_their_own_home(self) -> None:
        run = self._run(self.hobb_pk)
        share_mission(run, self.who(self.ysmay_pk))
        hobbs_room = self.bedroom(self.hobb_pk)
        away = self.telnet(
            self.stand_in(self.ysmay_pk, hobbs_room), f"mission pick {run.pk} option=1"
        )
        ysmays_room = self.bedroom(self.ysmay_pk)
        home = self.telnet(
            self.stand_in(self.ysmay_pk, ysmays_room), f"mission pick {run.pk} option=1"
        )
        self.assertIn("There are no options to choose", away)
        self.assertIn("You pick", home)

    def test_a_character_with_no_home_uses_the_listed_rooms(self) -> None:
        run = self._run(self.wren_pk)
        self.assertNotEqual(self.resolve(self.wren_pk, self.circle(), run), MissionStatus.ACTIVE)


class ApprovalTests(FinalizationTestMixin, JourneyCase):
    """Approval through the review API, as staff do it."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self._setup_finalization_base(self, prefix="Lodger", height_min=700, height_max=800)
        Gender.objects.get_or_create(key="female", defaults={"display_name": "Female"})
        self.square = self.make_room("Gate Square")
        self.area.default_starting_room = get_room_profile(self.square)
        self.area.save()
        self.site = ApartmentSite.objects.create(circle_id=_circle(self))
        self.site.beginnings.add(self.beginnings)
        self.staff = AccountDB.objects.create(username="reviewer", is_staff=True)

    def _approve(self, first_name: str, player: str) -> CharacterSheet:
        self.account = AccountDB.objects.create(username=player)
        draft = self._create_base_draft(first_name=first_name)
        response = self.api(self.account).post(f"/api/character-creation/drafts/{draft.pk}/submit/")
        self.assertEqual(response.status_code, 201, response.content)
        url = f"/api/character-creation/applications/{response.json()['id']}/"
        staff = self.api(self.staff)
        self.assertEqual(staff.post(f"{url}claim/").status_code, 200)
        approved = staff.post(f"{url}approve/", {"comment": ""}, format="json")
        self.assertEqual(approved.status_code, 200, approved.content)
        return CharacterSheet.objects.get(character__db_key__startswith=first_name)

    def test_two_characters_of_one_beginning_get_two_rooms_in_one_hall(self) -> None:
        first = self._approve("Aveline", "player_one")
        second = self._approve("Bettany", "player_two")

        rooms = list(ApartmentRoom.objects.filter(site=self.site).order_by("slot"))
        self.assertEqual([room.resident_id for room in rooms], [first.pk, second.pk])
        self.assertEqual(rooms[0].hall, rooms[1].hall)
        self.assertFalse(LocationTenancy.objects.filter(room_profile_id=self.square.pk).exists())
        self.assertEqual(first.character.db.prelogout_location, self.square)
        self.assertEqual(first.character.home, rooms[0].room_profile.objectdb)
        self.assertEqual(first.current_residence_id, rooms[0].room_profile_id)

    def test_characters_of_two_beginnings_share_the_first_building_that_lists_them(self) -> None:
        """#6202. The second Beginning is on a later building too, and the first one is used."""
        both = [self.beginnings, self._another_beginning()]
        self.sign_in_staff()
        url = reverse("admin:arxii_apartmentsite_change", args=[self.site.pk])
        page = untouched_post(self.client.get(url))
        response = self.client.post(url, {**page, "beginnings": [each.pk for each in both]})
        self.assertEqual(response.status_code, 302)
        later = ApartmentSite.objects.create(circle_id=self.site.circle_id)
        later.beginnings.add(both[1])

        first = self._approve("Aveline", "player_one")
        self.beginnings = both[1]
        self.unknown_upbringing = make_unknown_upbringing(both[1])
        second = self._approve("Bettany", "player_two")

        rooms = list(ApartmentRoom.objects.order_by("slot"))
        self.assertEqual([room.resident_id for room in rooms], [first.pk, second.pk])
        self.assertEqual({room.hall.site_id for room in rooms}, {self.site.pk})
        self.assertEqual(rooms[0].hall, rooms[1].hall)

    def _another_beginning(self) -> Beginnings:
        beginning = BeginningsFactory(starting_area=self.area)
        beginning.allowed_species.add(self.species)
        BeginningTraditionFactory(beginning=beginning, tradition=self.tradition)
        return beginning

    def test_a_beginning_with_no_site_approves_and_gives_no_room(self) -> None:
        self.site.delete()
        sheet = self._approve("Aveline", "player_one")

        self.assertFalse(ApartmentRoom.objects.exists())
        self.assertFalse(LocationTenancy.objects.exists())
        self.assertEqual(sheet.character.db.prelogout_location, self.square)


class ManyResidentsTests(JourneyCase):
    """Halls filling, and the cost of looking and granting at 1 and at 180 residents."""

    def _sheet(self, number: int) -> CharacterSheet:
        return self.make_player(f"Lodger{number}", room=self.circle).character_sheet

    def _count(self, act) -> int:
        with CaptureQueriesContext(connection) as queries:
            act()
        return len(queries)

    def _measure(self, site_pk: int, visitor_pk: int, number: int) -> tuple[int, int]:
        """Queries to grant resident ``number``, then to look at their hall again."""
        sheet_pk = self._sheet(number).pk
        flush_cache()
        site = ApartmentSite.objects.get(pk=site_pk)
        sheet = CharacterSheet.objects.get(pk=sheet_pk)
        rooms: list[ApartmentRoom] = []
        granting = self._count(lambda: rooms.append(grant_apartment(sheet, site)))
        visitor = ObjectDB.objects.get(pk=visitor_pk)
        visitor.location = rooms[0].hall.room_profile.objectdb
        visitor.save()
        self.telnet(visitor, "look")
        looking = self._count(lambda: self.telnet(visitor, "look"))
        return granting, looking

    def test_a_full_building_is_followed_by_a_second_off_the_same_circle(self) -> None:
        circle_pk = _circle(self)
        self.circle = ObjectDB.objects.get(pk=circle_pk)
        site = ApartmentSite.objects.create(circle_id=circle_pk)
        site.beginnings.add(BeginningsFactory())
        first = grant_apartment(self._sheet(1), site).hall
        # The last hall of building 1, full, stands for the 3,600 residents before this one.
        ApartmentHall.objects.create(
            site=site,
            building_number=1,
            area=first.area,
            floor=FLOORS_PER_BUILDING,
            wing=Wing.NORTHWEST,
            room_profile=get_room_profile(self.make_room("The last hall")),
            bedroom_count=SLOTS_PER_HALL,
        )

        room = grant_apartment(self._sheet(3601), site)

        room = ApartmentRoom.objects.select_related("hall").get(pk=room.pk)
        self.assertEqual(
            (room.hall.building_number, room.hall.floor, room.hall.wing, room.slot),
            (2, 1, Wing.CENTRAL, 1),
        )
        self.assertNotEqual(room.hall.area_id, first.area_id)
        visitor = self.make_player("Visitor", room=self.circle)
        self.telnet(visitor, "Apartment building 2")
        told = self.telnet(visitor, "look")
        self.assertIn("Lodger3601", told)
        self.assertNotIn("Lodger1,", told)

    def test_halls_fill_in_order_and_the_cost_does_not_grow(self) -> None:
        circle_pk = _circle(self)
        self.circle = ObjectDB.objects.get(pk=circle_pk)
        site = ApartmentSite.objects.create(circle_id=circle_pk)
        site.beginnings.add(BeginningsFactory())
        visitor = self.make_player("Visitor", room=self.circle)
        grant_apartment(self._sheet(1), site)
        at_one = self._measure(site.pk, visitor.pk, 2)
        for number in range(3, 180):
            self.circle = ObjectDB.objects.get(pk=circle_pk)
            grant_apartment(self._sheet(number), ApartmentSite.objects.get(pk=site.pk))
        self.circle = ObjectDB.objects.get(pk=circle_pk)
        at_180 = self._measure(site.pk, visitor.pk, 180)

        rooms = ApartmentRoom.objects.filter(site=site).select_related("hall")
        places = [(r.hall.floor, r.hall.wing, r.slot) for r in rooms.order_by("pk")]
        self.assertEqual(places[19], (1, Wing.CENTRAL, 20))
        self.assertEqual(places[20], (1, Wing.NORTH, 1))
        self.assertEqual(places[179], (1, Wing.NORTHWEST, 20))
        self.circle = ObjectDB.objects.get(pk=circle_pk)
        upstairs = grant_apartment(self._sheet(181), ApartmentSite.objects.get(pk=site.pk))
        self.assertEqual((upstairs.hall.floor, upstairs.hall.wing), (2, Wing.CENTRAL))
        self.assertEqual(at_one, at_180)


class ColdHallTests(ApartmentScenario):
    """The first look after the server starts costs the same however many doors there are."""

    def _cold_counts(self, hall_pk: int) -> tuple[int, int]:
        """Queries for a first telnet ``look`` and a first web room send in the hall."""
        counts = []
        for act in ("look", "web"):
            visitor = self.stand_in(self.wren_pk, ObjectDB.objects.get(pk=hall_pk))
            self.connect_telnet(visitor)
            flush_cache()
            # An object with anything held in memory survives a plain flush; a restart
            # keeps none of them.
            ObjectDB.flush_instance_cache(force=True)
            visitor = ObjectDB.objects.get(pk=self.wren_pk)
            self.connect_telnet(visitor)
            with (
                patch.object(type(visitor), "has_account", True),
                CaptureQueriesContext(connection) as queries,
            ):
                if act == "look":
                    self.telnet(visitor, "look")
                else:
                    visitor.send_room_state()
            counts.append(len(queries))
        return counts[0], counts[1]

    def test_two_doors_cost_what_twenty_do(self) -> None:
        hall_pk = self.hall().pk
        self._cold_counts(hall_pk)  # warms what a server keeps whatever the room
        at_two = self._cold_counts(hall_pk)
        for number in range(3, 21):
            circle = ObjectDB.objects.get(pk=ApartmentSite.objects.get(pk=self.site_pk).circle_id)
            sheet = self.make_player(f"Lodger{number}", room=circle).character_sheet
            grant_apartment(sheet, ApartmentSite.objects.get(pk=self.site_pk))
        at_twenty = self._cold_counts(hall_pk)
        self.assertEqual(at_two, at_twenty)


@tag("postgres")
class TwoGrantsAtOnceTests(TransactionTestCase):
    """Two characters granted at one site at once take two slots of one hall (#5819).

    Two real calls on two real Postgres connections, held between reading the hall and
    filling the slot (the shape of ``world/buildings/tests/test_way_in_race.py``).
    """

    def setUp(self) -> None:
        seed_location_stat_bounds()  # moving in reads the home's comfort
        circle = create.create_object("typeclasses.rooms.Room", key="The Circle", nohome=True)
        RoomProfile.objects.filter(objectdb=circle).delete()
        ward = AreaFactory(level=AreaLevel.WARD)
        RoomProfileFactory(objectdb=circle, area=ward, is_public=True)
        site = ApartmentSite.objects.create(circle_id=circle.pk)
        site.beginnings.add(BeginningsFactory())
        self.site_pk = site.pk
        first, *self.racer_pks = [CharacterSheetFactory().pk for _ in range(3)]
        grant_apartment(CharacterSheet.objects.get(pk=first), site)

    def _race(self) -> list[tuple[int, int]]:
        """Grant two characters at once; the (hall, slot) of each bedroom afterwards."""
        rendezvous = threading.Barrier(2)
        original = apartment_services._hall_with_a_free_slot
        failures: list[BaseException] = []

        def find_hall_then_wait(site: ApartmentSite) -> ApartmentHall:
            # A broken barrier (the other call is waiting for the lock) lets this one go on.
            hall = original(site)
            with contextlib.suppress(threading.BrokenBarrierError):
                rendezvous.wait(timeout=1)
            return hall

        def call(sheet_pk: int) -> None:
            try:
                grant_apartment(
                    CharacterSheet.objects.get(pk=sheet_pk),
                    ApartmentSite.objects.get(pk=self.site_pk),
                )
            except BaseException as exc:  # noqa: BLE001 - re-raised on the test thread
                failures.append(exc)
            finally:
                connection.close()

        with patch.object(apartment_services, "_hall_with_a_free_slot", find_hall_then_wait):
            threads = [threading.Thread(target=call, args=(pk,)) for pk in self.racer_pks]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        if failures:
            raise failures[0]
        return sorted(
            ApartmentRoom.objects.filter(site_id=self.site_pk).values_list("hall_id", "slot")
        )

    def test_two_grants_at_once_take_two_slots(self) -> None:
        rooms = self._race()
        self.assertEqual([slot for _hall, slot in rooms], [1, 2, 3])
        self.assertEqual(len({hall for hall, _slot in rooms}), 1)

    def test_the_race_is_real_without_the_lock(self) -> None:
        """Control: with the site's lock taken out, the two calls want the same slot."""

        def unlocked(*_args: object, **_kwargs: object) -> QuerySet[ApartmentSite]:
            return ApartmentSite.objects.get_queryset()

        with (
            patch.object(ApartmentSite.objects, "select_for_update", unlocked),
            self.assertRaises(IntegrityError),
        ):
            self._race()


class KnockTests(ApartmentScenario):
    def heard(self, character: ObjectDB, act) -> str:
        """What ``character`` is told while ``act`` runs."""
        box = self.mailbox(character)
        start = len(box.lines)
        act()
        return " ".join(str(line) for line in box.lines[start:])

    def test_the_room_behind_hears_a_knock_and_not_who_made_it(self) -> None:
        wren = self.stand_in(self.wren_pk, self.hall())
        hobb = self.stand_in(self.hobb_pk, self.hall())
        self.mailbox(hobb)
        told_empty: list[str] = []
        by_wren = self.heard(hobb, lambda: told_empty.append(self.telnet(wren, "knock Ysmay")))

        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        told_full: list[str] = []
        inside = self.heard(ysmay, lambda: told_full.append(self.telnet(wren, "knock Ysmay")))

        self.assertEqual(told_empty, told_full)
        self.assertIn("You knock at Ysmay's door.", told_full[0])
        self.assertIn("Wren knocks at Ysmay's door.", by_wren)
        self.assertIn("Someone knocks at the door.", inside)
        self.assertNotIn("Wren", inside)

        # From inside, the hall hears, by the door's own name.
        from_inside = self.heard(wren, lambda: self.telnet(ysmay, "knock out"))
        self.assertIn("Someone knocks at Ysmay's door.", from_inside)
        self.assertNotIn("Ysmay knocks", from_inside)

    def test_the_web_knocks_from_the_exit_menu_and_by_the_exit(self) -> None:
        wren = self.stand_in(self.wren_pk, self.hall())
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        door = self.room_of(self.ysmay_pk).door.objectdb
        by_exit = {"exit_id": door.pk}
        by_menu = {"menu_target": {"kind": "exits", "target_id": door.pk}}
        for kwargs in (by_exit, by_menu):
            result, inside = self.knock_on_the_web(wren, ysmay, kwargs)
            self.assertIn("Someone knocks at the door.", inside)
            self.assertNotIn("Wren", inside)
            self.assertTrue(result.detail.success)
            self.assertFalse(result.detail.data)

    def knock_on_the_web(self, knocker: ObjectDB, listener: ObjectDB, kwargs: dict):
        results = []
        heard = self.heard(listener, lambda: results.append(self.web(knocker, "knock", **kwargs)))
        return results[0], heard

    def test_staff_cannot_open_up_a_locked_bedroom_from_inside(self) -> None:
        """#6091: the way out says nothing of the lock on the door, which is on the hall side."""
        door = self.room_of(self.ysmay_pk).door.objectdb
        way_out = exit_pair(door)[1]
        staff = self.who(self.wren_pk)
        staff.db_account.is_staff = True
        staff.db_account.save(update_fields=["is_staff"])
        for each in (door, way_out):
            refused = StaffSetExitDetailAction().run(staff, exit_id=each.pk, kind="open_way")
            self.assertIn("locked or barred", refused.message)

    def test_a_stranger_cannot_knock_on_an_absent_residents_door(self) -> None:
        sheet = CharacterSheet.objects.get(pk=self.ysmay_pk)
        sheet.activity_state = ActivityState.INACTIVE
        sheet.save()
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        wren = self.stand_in(self.wren_pk, self.hall())
        door = self.room_of(self.ysmay_pk).door.objectdb

        inside = self.heard(ysmay, lambda: self.telnet(wren, "knock Ysmay"))
        inside += self.heard(
            ysmay,
            lambda: self.web(wren, "knock", menu_target={"kind": "exits", "target_id": door.pk}),
        )
        self.assertNotIn("knocks", inside)


class RoomSearchTests(ApartmentScenario):
    def test_ordinary_room_searches_leave_out_halls_and_bedrooms(self) -> None:
        self.sign_in_staff()
        circle = ApartmentSite.objects.get(pk=self.site_pk).circle
        picker = {
            "app_label": "arxii",
            "model_name": "apartmentsite",
            "field_name": "circle",
        }
        for url, params, name in (
            ("/api/world-builder/areas/room-search/", {}, "search"),
            (reverse("admin:autocomplete"), picker, "term"),
        ):
            with self.subTest(url=url):
                found = self.client.get(url, {**params, name: "Circle"})
                self.assertContains(found, "The Circle")
                self.assertEqual(found.status_code, 200)
                for word in ("Bedroom", "Hallway"):
                    found = self.client.get(url, {**params, name: word})
                    self.assertNotContains(found, word)
        self.assertEqual(
            set(without_apartments(RoomProfile.objects.filter(area__isnull=False))), {circle}
        )


class VisitorsEntryTests(ApartmentScenario):
    def circle(self) -> ObjectDB:
        return ApartmentSite.objects.get(pk=self.site_pk).circle.objectdb

    def test_a_key_holder_is_taken_straight_to_the_room(self) -> None:
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        wren = self.stand_in(self.wren_pk, ysmay.location)
        self.telnet(ysmay, "room/key Wren")

        wren = self.stand_in(self.wren_pk, self.circle())
        told = self.telnet(wren, "visit")
        self.assertIn("Ysmay", told)
        self.assertNotIn("Hobb", told)
        self.telnet(wren, "visit ysmay")
        self.assertEqual(self.who(self.wren_pk).location, self.bedroom(self.ysmay_pk))

        # Their own room is listed too, and the web takes them there.
        hobb = self.stand_in(self.hobb_pk, self.circle())
        self.assertIn("Hobb", self.telnet(hobb, "visit"))
        self.web(hobb, "visit", room_id=self.room_of(self.hobb_pk).pk)
        self.assertEqual(self.who(self.hobb_pk).location, self.bedroom(self.hobb_pk))

    def test_a_visit_shows_the_room_once(self) -> None:
        ysmay = self.stand_in(self.ysmay_pk, self.circle())
        self.connect_telnet(ysmay)
        box = self.mailbox(ysmay)
        with patch.object(type(ysmay), "has_account", True):
            self.web(ysmay, "visit", room_id=self.room_of(self.ysmay_pk).pk)
        self.assertEqual(ysmay.location, self.bedroom(self.ysmay_pk))
        self.assertEqual(box.text.count(BEDROOM_TEXT), 1)

    def test_without_a_key_the_refusal_does_not_say_who_lives_there(self) -> None:
        wren = self.stand_in(self.wren_pk, self.circle())
        lived_in = self.telnet(wren, "visit Ysmay")
        nobody = self.telnet(wren, "visit Ygraine")
        self.assertEqual(lived_in.replace("Ysmay", "Ygraine"), nobody)
        self.assertEqual(self.who(self.wren_pk).location, self.circle())
        self.web(wren, "visit", room_id=self.room_of(self.ysmay_pk).pk)
        self.assertEqual(self.who(self.wren_pk).location, self.circle())

    def test_an_absent_residents_room_is_listed_for_a_key_holder(self) -> None:
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        self.stand_in(self.wren_pk, ysmay.location)
        self.telnet(ysmay, "room/key Wren")
        sheet = CharacterSheet.objects.get(pk=self.ysmay_pk)
        sheet.activity_state = ActivityState.INACTIVE
        sheet.save()

        wren = self.stand_in(self.wren_pk, self.circle())
        self.assertIn("Ysmay", self.telnet(wren, "visit"))
        self.telnet(wren, "visit Ysmay")
        self.assertEqual(self.who(self.wren_pk).location, self.bedroom(self.ysmay_pk))

    def test_the_list_is_one_query_however_many_live_there(self) -> None:
        hobb = self.stand_in(self.hobb_pk, self.circle())
        persona = active_persona_for_sheet(hobb.character_sheet)
        circle_id = hobb.location.pk
        with self.assertNumQueries(1):
            names = [each.door.objectdb.db_key for each in visitor_rooms(circle_id, persona)]
        self.assertEqual(names, ["Hobb"])
        site = ApartmentSite.objects.get(pk=self.site_pk)
        for number in range(8):
            character = self.make_player(f"Extra{number}", room=hobb.location)
            grant_apartment(character.character_sheet, site)
        with self.assertNumQueries(1):
            visitor_rooms(circle_id, persona)

    def _panel(self, pk: int, room: ObjectDB) -> dict:
        character = self.stand_in(pk, room)
        client = self.api(self.account_of(character))
        return client.get(f"/api/buildings/manager/for-room/{room.pk}/").json()

    def test_the_room_panel_is_sent_the_entry_and_a_residents_controls(self) -> None:
        in_circle = self._panel(self.hobb_pk, self.circle())
        self.assertEqual(
            in_circle["visitor_entries"],
            [{"room_id": self.room_of(self.hobb_pk).pk, "name": "Hobb"}],
        )
        self.assertIsNone(in_circle["resident_room"])
        self.assertEqual(self._panel(self.wren_pk, self.circle())["visitor_entries"], [])

        at_home = self._panel(self.hobb_pk, self.bedroom(self.hobb_pk))
        controls = at_home["resident_room"]
        self.assertFalse(controls["allows_forcing"])
        self.web(self.who(self.hobb_pk), "allow_door_forcing", exit_id=controls["exit_id"])
        self.assertTrue(self.room_of(self.hobb_pk).allows_forcing)
        self.assertIsNone(self._panel(self.wren_pk, self.bedroom(self.hobb_pk))["resident_room"])


class HomesTests(ApartmentScenario):
    def _homes(self, reader_pk: int, sheet_pk: int) -> list[dict]:
        client = self.api(self.account_of(self.who(reader_pk)))
        return client.get(f"/api/character-sheets/{sheet_pk}/homes/").json()

    def test_anyone_reads_the_homes_a_character_holds_as_themselves(self) -> None:
        room = self.room_of(self.ysmay_pk)
        ward = ApartmentSite.objects.get(pk=self.site_pk).circle.area
        house = AreaFactory(level=AreaLevel.BUILDING, name="Lantern House", parent=ward)
        BuildingFactory(area=house)
        sheet = CharacterSheet.objects.get(pk=self.ysmay_pk)
        transfer_ownership(area=house, to_persona=sheet.primary_persona)
        # Held under another face, so no page of hers says so.
        other = PersonaFactory(character_sheet=sheet, persona_type=PersonaType.ESTABLISHED)
        hidden = AreaFactory(level=AreaLevel.BUILDING, name="Hidden House", parent=ward)
        BuildingFactory(area=hidden)
        transfer_ownership(area=hidden, to_persona=other)
        # A guest key to a friend's room is no home of the guest's.
        ysmay = self.stand_in(self.ysmay_pk, self.bedroom(self.ysmay_pk))
        self.stand_in(self.wren_pk, ysmay.location)
        self.telnet(ysmay, "room/key Wren")

        homes = self._homes(self.wren_pk, self.ysmay_pk)

        self.assertEqual([row["name"] for row in homes], ["Lantern House", BEDROOM])
        self.assertEqual(homes[0]["where"], ward.name)
        self.assertIn(room.hall.area.name, homes[1]["where"])
        self.assertEqual(self._homes(self.ysmay_pk, self.wren_pk), [])
        told = self.telnet(self.who(self.wren_pk), "sheet/homes Ysmay")
        self.assertIn("Ysmay's Homes", told)
        self.assertIn("Lantern House", told)
        self.assertNotIn("Hidden House", told)

    def test_the_cost_does_not_grow_with_the_homes(self) -> None:
        persona = CharacterSheet.objects.get(pk=self.ysmay_pk).primary_persona
        flush_cache()
        persona = Persona.objects.get(pk=persona.pk)
        with CaptureQueriesContext(connection) as one:
            homes_of(persona)
        site = ApartmentSite.objects.get(pk=self.site_pk)
        for number in range(4):
            house = AreaFactory(
                level=AreaLevel.BUILDING, name=f"House {number}", parent=site.circle.area
            )
            BuildingFactory(area=house)
            transfer_ownership(area=house, to_persona=persona)
        flush_cache()
        persona = Persona.objects.get(pk=persona.pk)
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(homes_of(persona)), 5)
        self.assertEqual(len(one.captured_queries), len(many.captured_queries))
        self.assertLessEqual(len(many.captured_queries), 2)
