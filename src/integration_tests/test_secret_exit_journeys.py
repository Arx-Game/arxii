"""Journeys for secret exits and the one search of a room that finds them (#6300).

The Ward has a secret way "down" to the Cellar; the way back "up" is an ordinary exit. Ysmay and
Hobb stand in the Ward, and Bram in the Cellar. The expected results are the rules on the issue:
whoever has not found the exit is answered as if it were not there, a find is the finder's alone
and lasts, coming out through it teaches it, and so does following somebody through.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.models import ExitProfile
from flows.service_functions.serializers.room_state import build_room_state_payload
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.buildings.factories import BuildingFactory
from world.buildings.models import Building
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import CheckCapture, force_every_check_outcome
from world.clues.constants import SEARCH_CHECK_TYPE_NAME
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.locations.constants import LocationParentType
from world.locations.factories import LocationOwnershipFactory
from world.room_features.factories import TrapFactory
from world.roster.services.staff_characters import mint_gm_character
from world.scenes.services import active_persona_for_sheet
from world.seeds.investigation_checks import seed_investigation_check_content
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

NOTHING_FOUND = "You search but turn up nothing."


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
class SecretExits(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_level_ladder()
        seed_investigation_check_content()
        ward, cellar = cls.make_room("The Ward"), cls.make_room("The Cellar")
        down = cls.exit_between("down", ward, cellar)
        cls.up_pk = cls.exit_between("up", cellar, ward).pk
        ExitProfile.objects.create(objectdb=down, search_level=2)
        cls.ward_pk, cls.cellar_pk, cls.down_pk = ward.pk, cellar.pk, down.pk
        homes = {"Ysmay": ward, "Hobb": ward, "Bram": cellar}
        cls.pks = {name: cls.make_player(name, room=room).pk for name, room in homes.items()}
        for pk in cls.pks.values():
            pool = ActionPointPool.get_or_create_for_character(ObjectDB.objects.get(pk=pk))
            pool.current = 200
            pool.save()
        cls.found_pk = CheckOutcomeFactory(name="<found>", success_level=1).pk
        cls.missed_pk = CheckOutcomeFactory(name="<missed>", success_level=-1).pk
        flush_cache()

    @staticmethod
    def exit_between(name: str, start: ObjectDB, end: ObjectDB) -> ObjectDB:
        return evennia_create.create_object(
            "typeclasses.exits.Exit", key=name, location=start, destination=end
        )

    def setUp(self) -> None:
        super().setUp()
        self.ysmay, self.hobb, self.bram = (
            ObjectDB.objects.get(pk=self.pks[name]) for name in ("Ysmay", "Hobb", "Bram")
        )
        self.ward, self.cellar, self.down = (
            ObjectDB.objects.get(pk=pk) for pk in (self.ward_pk, self.cellar_pk, self.down_pk)
        )
        for each in (self.ysmay, self.hobb, self.bram):
            self.connect_telnet(each)
        self.watch(self.ysmay, self.hobb, self.bram)

    # -- steps and what is seen -------------------------------------------------

    def type(self, character: ObjectDB, line: str) -> str:
        with self.captureOnCommitCallbacks(execute=True):
            return strip_ansi(self.telnet(character, line))

    def search(self, character: ObjectDB, *, finds: bool = True) -> tuple[str, CheckCapture]:
        outcome = CheckOutcome.objects.get(pk=self.found_pk if finds else self.missed_pk)
        with force_every_check_outcome(outcome) as capture:
            return self.type(character, "search"), capture

    def panel(self, character: ObjectDB) -> list[str]:
        """The exits on ``character``'s page."""
        room = character.location
        page = build_room_state_payload(character.scene_state, room.scene_state)
        return [each["name"] for each in page["exits"]]

    def menu_status(self, character: ObjectDB) -> int:
        url = reverse("actions:target-menu", args=[character.pk, "exits", self.down.pk])
        return self.api(self.account_of(character)).get(url).status_code

    def assertKnows(self, character: ObjectDB) -> None:  # noqa: N802 - unittest style
        """She stands in the Ward and sees the way down on every surface."""
        self.assertEqual(self.panel(character), ["down"])
        self.assertIn("down", self.type(character, "look"))
        self.assertEqual(self.menu_status(character), 200)

    def assertKnowsNothing(self, character: ObjectDB) -> None:  # noqa: N802
        """Nothing in the Ward tells them that there is a way down."""
        self.assertEqual(self.panel(character), [])
        self.assertNotIn("down", self.type(character, "look"))
        typed = self.type(character, "down")
        self.assertTrue(typed.startswith("Command 'down' is not available."), typed)
        looked = self.type(character, "look sideways")
        self.assertEqual(
            self.type(character, "look down"),
            looked.replace("sideways", "down"),
        )
        knocked = self.type(character, "knock sideways")
        self.assertEqual(
            self.type(character, "knock down"),
            knocked.replace("sideways", "down"),
        )
        self.assertEqual(self.menu_status(character), 404)
        by_number = self.web(character, "traverse_exit", target=self.down.pk).detail
        no_such = self.web(character, "traverse_exit", target=0).detail
        self.assertEqual((by_number.success, by_number.message), (False, no_such.message))
        self.assertEqual(character.location, self.ward)

    # -- finding it -------------------------------------------------------------

    def test_a_miss_says_nothing_and_a_find_is_hers_alone_and_lasts(self) -> None:
        self.assertKnowsNothing(self.ysmay)
        missed, _ = self.search(self.ysmay, finds=False)
        self.assertEqual(missed.strip(), NOTHING_FOUND)
        self.assertKnowsNothing(self.ysmay)

        told, _ = self.search(self.ysmay)
        self.assertIn("You find a secret exit:\n  down", told)
        self.assertKnows(self.ysmay)
        self.assertKnowsNothing(self.hobb)

        self.type(self.ysmay, "down")
        self.assertEqual(self.ysmay.location, self.cellar)
        self.type(self.ysmay, "up")
        self.assertKnows(self.ysmay)
        again, _ = self.search(self.ysmay)
        self.assertEqual(again.strip(), NOTHING_FOUND)

    def test_the_web_search_finds_it_too(self) -> None:
        with force_every_check_outcome(CheckOutcome.objects.get(pk=self.found_pk)):
            result = self.web(self.ysmay, "search").detail
        self.assertEqual(result.message, "You find a secret exit:\n  down")
        self.assertKnows(self.ysmay)

    def test_a_way_into_a_closed_room_is_not_found(self) -> None:
        self.cellar.room_profile.published_at = None
        self.cellar.room_profile.save()
        told, _ = self.search(self.ysmay)
        self.assertEqual(told.strip(), NOTHING_FOUND)
        self.assertFalse(self.down.exit_profile.found_by.exists())

    # -- other ways of learning it ------------------------------------------------

    def test_coming_out_through_it_teaches_it(self) -> None:
        with patch.object(type(self.bram), "has_account", True):  # the look goes to a window
            told = self.type(self.bram, "up")
        self.assertIn("down", told)  # the look on arrival lists it at once
        self.assertKnows(self.bram)
        self.assertKnowsNothing(self.hobb)

    def test_a_follower_goes_through_and_learns_it(self) -> None:
        self.type(self.hobb, "follow ysmay")
        self.search(self.ysmay)
        self.type(self.ysmay, "down")
        self.assertEqual(self.hobb.location, self.cellar)
        self.type(self.hobb, "unfollow")
        self.type(self.hobb, "up")
        self.assertKnows(self.hobb)

    def test_people_see_her_go_but_not_where(self) -> None:
        self.search(self.ysmay)
        self.type(self.ysmay, "down")
        gone = strip_ansi(self.said(self.hobb))
        self.assertIn("Ysmay is leaving The Ward.", gone)
        self.assertNotIn("Cellar", gone)
        self.assertTold(self.bram, "from The Ward")  # "up" is plain to see down there

        self.type(self.ysmay, "up")
        back = strip_ansi(self.said(self.hobb))
        self.assertIn("Ysmay arrives to The Ward.", back)
        self.assertNotIn("Cellar", back)

    def test_a_knock_from_below_does_not_name_it(self) -> None:
        self.type(self.bram, "knock up")
        self.assertTold(self.hobb, "Someone knocks at a door.")

    def test_a_lock_picked_on_it_is_not_named_to_the_others(self) -> None:
        self.search(self.ysmay)
        self.down.exit_profile.is_locked = True
        self.down.exit_profile.save()
        with force_every_check_outcome(CheckOutcome.objects.get(pk=self.found_pk)):
            self.type(self.ysmay, "door pick down")
        self.assertTold(self.hobb, "the lock on a door")
        self.assertNotIn("down", self.said(self.hobb))

    def test_the_owner_of_a_house_is_not_shown_it_before_she_finds_it(self) -> None:
        house = self.own_the_house()
        url = reverse("buildings:building-manager-detail", args=[house.pk])

        def listed() -> list[str]:
            page = self.api(self.account_of(self.ysmay)).get(url)
            return [each["name"] for each in page.json()["exits"]]

        self.assertEqual(listed(), ["up"])
        self.search(self.ysmay)
        self.assertCountEqual(listed(), ["up", "down"])
        with patch("world.buildings.room_services.finds_by_real_name", return_value=True):
            self.down.exit_profile.found_by.clear()
            self.assertCountEqual(listed(), ["up", "down"])  # staff and a GM miss none

    def test_the_owner_cannot_rename_or_remove_it_before_she_finds_it(self) -> None:
        self.own_the_house()
        for line in ("room renameexit {}=stairs", "room removeexit {}"):
            with self.subTest(line=line):
                self.assertEqual(
                    self.type(self.ysmay, line.format("down")).replace("down", "zzqx"),
                    self.type(self.ysmay, line.format("zzqx")),
                )
        by_number, by_no_number = (
            self.web(self.ysmay, "rename_exit", exit_id=pk, name="stairs").detail.message
            for pk in (self.down.pk, 987654)
        )
        self.assertEqual(by_number.replace(str(self.down.pk), "987654"), by_no_number)
        self.down.refresh_from_db()
        self.assertEqual(self.down.db_key, "down")
        self.search(self.ysmay)
        self.type(self.ysmay, "room renameexit down=stairs")
        self.assertEqual(ObjectDB.objects.get(pk=self.down.pk).db_key, "stairs")

    # -- one search for everything --------------------------------------------------

    def test_one_search_rolls_one_check_and_names_everything(self) -> None:
        hiding = ConditionTemplateFactory(
            category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.hobb, condition=hiding)
        TrapFactory(
            room_profile=self.ward.room_profile,
            name="<a tripwire>",
            detect_check_type=CheckTypeFactory(name="Notice Wires"),
        )
        told, rolls = self.search(self.ysmay)
        self.assertIn("You spot someone hidden:\n  Hobb", told)
        self.assertIn("You find a secret exit:\n  down", told)
        self.assertIn("You spot a trap:\n  <a tripwire>", told)
        names = [call.check_type.name for call in rolls.calls]
        self.assertEqual(names, [SEARCH_CHECK_TYPE_NAME] * 3)

    def test_a_trap_walked_into_rolls_its_own_check(self) -> None:
        TrapFactory(
            room_profile=self.ward.room_profile,
            name="<a tripwire>",
            detect_check_type=CheckTypeFactory(name="Notice Wires"),
        )
        with force_every_check_outcome(CheckOutcome.objects.get(pk=self.found_pk)) as rolls:
            told = self.telnet(self.bram, "up")
        self.assertIn("<a tripwire>", told)
        self.assertEqual([call.check_type.name for call in rolls.calls], ["Notice Wires"])

    # -- staff ------------------------------------------------------------------------

    def set_level(self, staff: ObjectDB, level: int | None) -> str:
        result = self.web(
            staff, "staff_set_exit_detail", exit_id=self.down.pk, search_level=level
        ).detail
        return result.message

    def test_staff_see_it_and_make_it_an_ordinary_exit_and_back(self) -> None:
        warden = self.make_player("Warden", room=self.ward)
        account = self.account_of(warden)
        account.is_staff = True
        account.save()
        staff = mint_gm_character(account, "Warden's Staff")
        staff.move_to(self.ward)
        self.assertEqual(self.panel(staff), ["down"])

        url = f"/api/world-builder/areas/room-detail/?room_id={self.ward_pk}"
        exits = self.api(account).get(url).json()["exits"]
        self.assertEqual([each["search_level"] for each in exits], [2])
        self.assertEqual(self.set_level(staff, 9999), "No check has level 9999.")
        self.assertKnowsNothing(self.hobb)
        self.assertEqual(self.set_level(staff, None), "Exit updated.")
        self.assertKnows(self.hobb)
        self.assertEqual(self.set_level(staff, 3), "Exit updated.")
        self.assertKnowsNothing(self.hobb)
        self.assertNotEqual(self.set_level(self.hobb, None), "Exit updated.")
        self.assertKnowsNothing(self.hobb)

    def test_nobody_is_shown_out_through_it(self) -> None:
        self.own_the_ward()
        self.assertIn("no way to show them out", self.type(self.ysmay, "expel hobb"))
        self.assertEqual(self.hobb.location, self.ward)

    def own_the_house(self) -> Building:
        house = BuildingFactory()
        for room in (self.ward, self.cellar):
            room.room_profile.area = house.area
            room.room_profile.save()
        house.entry_room = self.ward.room_profile
        house.save()
        self.own_the_ward()
        return house

    def own_the_ward(self) -> None:
        LocationOwnershipFactory(
            parent_type=LocationParentType.ROOM,
            area=None,
            room_profile=self.ward.room_profile,
            holder_persona=active_persona_for_sheet(self.ysmay.sheet_data),
        )
