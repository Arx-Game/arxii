"""Journeys through one let room: its door, its trustee and the home it is (#5829).

Ysmay owns a house on a street. Its hall opens west onto a small room that Hobb rents.
Tam is the house's trustee, Wren has a guest key to the small room, and Sabe is a
stranger. Each test tries the one door from the side it is about.
"""

from __future__ import annotations

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.constants import ExitKind
from evennia_extensions.models import ExitProfile
from evennia_extensions.seeds import ensure_room_size_tiers
from integration_tests.harness import ComesAndGoes, JourneyCase
from integration_tests.test_keeping_a_house_journeys import exit_between
from integration_tests.test_shaping_the_house_journeys import own_area, room_in_building
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.buildings.factories import BuildingFactory, BuildingListingFactory
from world.buildings.models import BuildingPolish, PolishCategory, RoomPolish
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome, seed_doubling_ladder
from world.currency.services import get_or_create_purse
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.locations.models import LocationTenancy
from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME
from world.mechanics.factories import PropertyFactory
from world.mechanics.models import PropertyDurability
from world.projects.constants import ProjectKind
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.room_features.models import ExitBarsDetails
from world.scenes.factories import SceneFactory
from world.scenes.models import Scene
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CharacterTraitValueFactory, CheckOutcomeFactory, StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

NOT_YOUR_ROOM = "You don't own this room."


class OneDoorCase(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        flush_cache()
        ensure_room_size_tiers()
        self.area = AreaFactory(name="The Tall House", level=AreaLevel.BUILDING)
        size = None
        self.hall, hall_profile = room_in_building(self, "Hall", self.area, size=size)
        self.let, self.let_profile = room_in_building(
            self, "Small Room", self.area, size=size, grid=(-1, 0, 0)
        )
        self.street = self.make_room("Street")
        self.way_in = exit_between("west", self.hall, self.let)
        self.way_out = exit_between("east", self.let, self.hall)
        self.front = exit_between("door", self.street, self.hall)
        self.front_back = exit_between("out", self.hall, self.street)

        self.owner = self.make_player("Ysmay", room=self.hall)
        self.trustee = self.make_player("Tam", room=self.hall)
        self.tenant = self.make_player("Hobb", room=self.let)
        self.guest = self.make_player("Wren", room=self.hall)
        self.stranger = self.make_player("Sabe", room=self.hall)

        own_area(self.persona(self.owner), self.area)
        self.building = BuildingFactory(
            area=self.area,
            entry_room=hall_profile,
            constructed_by_persona=self.persona(self.owner),
        )
        self.building.owner_persona = self.persona(self.owner)
        self.building.save(update_fields=["owner_persona"])
        self.hall_profile = hall_profile
        self.grant(self.trustee, hall_profile, LocationRole.TRUSTEE)
        self.grant(self.trustee, self.let_profile, LocationRole.TRUSTEE)
        self.lease = self.grant(self.tenant, self.let_profile, LocationRole.TENANT)
        self.grant(self.guest, self.let_profile, LocationRole.GUEST)

    @staticmethod
    def persona(character):
        return character.sheet_data.primary_persona

    def grant(self, character, profile, kind):
        return LocationTenancyFactory(
            room_profile=profile, tenant_persona=self.persona(character), kind=kind
        )

    def stand(self, character, room) -> None:
        character.move_to(room, quiet=True, move_hooks=False)

    def walk(self, character, start, exit_name: str):
        """Type the exit's name from ``start`` and give back where they are after."""
        self.stand(character, start)
        self.telnet(character, exit_name)
        return character.location

    def bar(self, exit_obj) -> None:
        ExitBarsDetails.objects.create(
            exit_profile=ExitProfile.get_or_create_for_exit(exit_obj), level=1
        )

    def make_home_with_polish(self, character, profile) -> int:
        category, _ = PolishCategory.objects.get_or_create(name="Comfort")
        RoomPolish.objects.create(room=profile, category=category, value=10)
        self.stand(character, profile.objectdb)
        self.assertTrue(self.web(character, "set_primary_home").detail.success)
        return self.prestige(character)

    def prestige(self, character) -> int:
        persona = self.persona(character)
        persona.refresh_from_db()
        return persona.prestige_from_dwellings

    def seed_a_blow(self, character) -> None:
        """The rows a blow at a door needs: a strike check, an arm and the durability."""
        seed_check_resolution_tables()
        strength = StatTraitFactory(name="strength")
        CheckTypeTraitFactory(
            check_type=CheckTypeFactory(name="Unarmed Attack"), trait=strength, weight=1
        )
        CharacterTraitValueFactory(character=character.sheet_data, trait=strength, value=20)
        CharacterVitals.objects.create(
            character_sheet=character.sheet_data, health=100, max_health=100, base_max_health=100
        )
        PropertyDurability.objects.create(
            property=PropertyFactory(name=DEFAULT_DURABILITY_PROPERTY_NAME), default_level=1
        )


class TheDoorHolds(OneDoorCase):
    @tag("regression")
    def test_a_lock_set_inside_keeps_a_stranger_out(self) -> None:
        """Regression for #5829. The lock typed inside the room closes the way in."""
        self.assertIn("You lock east.", self.telnet(self.tenant, "lock east"))
        self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.hall)
        self.assertEqual(self.walk(self.stranger, self.let, "east"), self.hall)
        for passer in (self.tenant, self.owner, self.trustee, self.guest):
            self.assertEqual(self.walk(passer, self.hall, "west"), self.let, passer.key)
            self.assertEqual(self.walk(passer, self.let, "east"), self.hall, passer.key)

    @tag("regression")
    def test_those_with_standing_lock_and_unlock_from_outside(self) -> None:
        """Regression for #5829. Standing is asked of the locked room from either side."""
        for who in (self.tenant, self.owner, self.trustee):
            self.stand(who, self.hall)
            self.assertIn("You lock west.", self.telnet(who, "lock west"), who.key)
            self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.hall)
            self.stand(who, self.hall)
            self.assertIn("You unlock west.", self.telnet(who, "unlock west"), who.key)
            self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.let)
        for who in (self.guest, self.stranger):
            self.stand(who, self.hall)
            self.assertIn("standing in that room", self.telnet(who, "lock west"), who.key)

    @tag("regression")
    def test_bars_set_inside_keep_a_stranger_out_and_nobody_in(self) -> None:
        """Regression for #5829. Bars on either side close the way in, never the way out."""
        self.bar(self.way_out)
        self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.hall)
        self.assertEqual(self.walk(self.stranger, self.let, "east"), self.hall)
        self.assertEqual(self.walk(self.tenant, self.hall, "west"), self.let)

    @tag("regression")
    def test_the_front_door_is_locked_from_inside_against_the_street(self) -> None:
        """Regression for #5829. The house's door guards the house, not the street."""
        self.stand(self.owner, self.hall)
        self.assertIn("You lock out.", self.telnet(self.owner, "lock out"))
        self.assertEqual(self.walk(self.stranger, self.street, "door"), self.street)
        self.assertEqual(self.walk(self.stranger, self.hall, "out"), self.street)

    @tag("regression")
    def test_a_door_locked_from_its_other_side_is_locked_from_this_one_too(self) -> None:
        """Regression for #6125. The lock may sit on the way back of the door in front of you."""
        self.telnet(self.tenant, "lock east")
        self.stand(self.stranger, self.hall)
        self.assertIn("That way is locked.", self.telnet(self.stranger, "west"))

        self.stand(self.owner, self.hall)
        url = reverse("actions:target-menu", args=[self.owner.pk, "exits", self.way_in.pk])
        rows = self.api(self.account_of(self.owner)).get(url).json()["entries"]
        self.assertEqual(
            {row["key"] for row in rows} & {"lock_exit", "unlock_exit"}, {"unlock_exit"}
        )

    def test_the_owners_home_does_not_turn_an_inner_door_around(self) -> None:
        nook, _ = room_in_building(self, "Nook", self.area, size=None, grid=(1, 0, 0))
        exit_between("north", self.hall, nook)
        exit_between("south", nook, self.hall)
        self.stand(self.owner, self.hall)
        self.web(self.owner, "set_primary_home")
        self.telnet(self.owner, "lock north")
        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.hall)
        self.assertEqual(self.walk(self.stranger, nook, "south"), self.hall)

    def test_a_door_beside_it_between_the_same_rooms_stays_its_own(self) -> None:
        hatch = exit_between("hatch", self.hall, self.let)
        hatch_back = exit_between("flap", self.let, self.hall)
        self.stand(self.tenant, self.let)
        self.telnet(self.tenant, "lock flap")
        self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.let)
        self.assertEqual(self.walk(self.stranger, self.hall, hatch.key), self.hall)
        self.assertEqual(self.walk(self.stranger, self.let, hatch_back.key), self.hall)

    def test_a_room_behind_a_let_room_keeps_its_own_lock(self) -> None:
        study, _ = room_in_building(self, "Study", self.area, size=None, grid=(-2, 0, 0))
        exit_between("north", self.let, study)
        exit_between("south", study, self.let)
        self.stand(self.owner, study)
        self.telnet(self.owner, "lock south")
        self.assertEqual(self.walk(self.stranger, self.let, "north"), self.let)
        self.assertEqual(self.walk(self.stranger, study, "south"), self.let)

    def test_a_knock_is_heard_from_either_side(self) -> None:
        self.telnet(self.tenant, "lock east")
        self.watch(self.tenant, self.stranger)
        self.stand(self.stranger, self.hall)
        self.telnet(self.stranger, "knock west")
        self.assertTold(self.tenant, "Someone knocks at")
        self.telnet(self.tenant, "knock east")
        self.assertTold(self.stranger, "Someone knocks at")

    def _pick(self, start, exit_name: str) -> None:
        seed_doubling_ladder()
        CheckTypeFactory(name="Lockpicking")
        self.stand(self.tenant, self.let)
        self.telnet(self.tenant, "lock east")
        self.stand(self.stranger, start)
        with force_check_outcome(CheckOutcomeFactory(success_level=1)):
            told = self.telnet(self.stranger, f"door pick {exit_name}")
        self.assertIn(f"You pick the lock on {exit_name}.", told)
        self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.let)

    def test_the_lock_is_picked_from_outside(self) -> None:
        self._pick(self.hall, "west")

    def test_the_lock_is_picked_from_inside(self) -> None:
        self._pick(self.let, "east")

    @tag("regression")
    def test_a_blow_from_outside_breaks_bars_set_inside(self) -> None:
        """Regression for #5829. What holds the door is struck from either side."""
        self.seed_a_blow(self.stranger)
        self.bar(self.way_out)
        self.stand(self.stranger, self.hall)
        for _ in range(60):
            told = self.telnet(self.stranger, "door break west")
            if "You break through west!" in told:
                break
        self.assertIn("You break through west!", told)
        self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.let)

    def test_breaking_a_door_locked_from_both_sides_opens_it(self) -> None:
        self.seed_a_blow(self.stranger)
        self.telnet(self.tenant, "lock east")
        self.stand(self.tenant, self.hall)
        self.telnet(self.tenant, "lock west")
        self.stand(self.stranger, self.hall)
        for _ in range(60):
            told = self.telnet(self.stranger, "door break west")
            if "You break through west!" in told:
                break
        self.assertIn("You break through west!", told)
        self.assertEqual(self.walk(self.stranger, self.hall, "west"), self.let)


class TheDoorWithAWayRound(OneDoorCase):
    """The hall and a study, both the owner's, joined by a door and by a gallery."""

    def setUp(self) -> None:
        super().setUp()
        self.study, _ = room_in_building(self, "Study", self.area, size=None, grid=(1, 0, 0))
        self.gallery, _ = room_in_building(self, "Gallery", self.area, size=None, grid=(1, 1, 0))
        self.into = exit_between("north", self.hall, self.study)
        self.back = exit_between("south", self.study, self.hall)
        for name, start, end in (
            ("stair", self.hall, self.gallery),
            ("down", self.gallery, self.hall),
            ("arch", self.gallery, self.study),
            ("out", self.study, self.gallery),
        ):
            exit_between(name, start, end)

    def assert_shut_both_ways(self) -> None:
        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.hall)
        self.assertEqual(self.walk(self.stranger, self.study, "south"), self.study)

    @tag("regression")
    def test_one_lock_shuts_both_ways_and_unlocks_from_either_side(self) -> None:
        """Regression for #5829. A way round does not turn the lock away from the room."""
        for room, typed in ((self.hall, "north"), (self.study, "south")):
            self.stand(self.owner, self.study)
            self.assertEqual(self.telnet(self.owner, "lock south").count("You lock"), 1)
            self.assert_shut_both_ways()
            # A second look at the same door asks for no tenancy again.
            with CaptureQueriesContext(connection) as asked:
                self.assert_shut_both_ways()
            self.assertEqual([q for q in asked if "locationtenancy" in q["sql"].lower()], [])
            self.stand(self.owner, room)
            self.assertIn(f"You unlock {typed}.", self.telnet(self.owner, f"unlock {typed}"))
            self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.study)
            self.assertEqual(self.walk(self.stranger, self.study, "south"), self.hall)

    @tag("regression")
    def test_bars_shut_both_ways_and_a_break_in_needs_one_of_them(self) -> None:
        """Regression for #5829. Bars go on both exits of a door with a way round."""
        self.stand(self.owner, self.study)
        self.put_up_bars(self.owner, "south")
        self.assert_shut_both_ways()
        self.seed_a_blow(self.stranger)
        self.stand(self.stranger, self.hall)
        for _ in range(60):
            told = self.telnet(self.stranger, "door break north")
            if "You break through north!" in told:
                break
        self.assertIn("You break through north!", told)
        self.assertEqual(self.walk(self.stranger, self.hall, "north"), self.study)
        # The bars broken in the hall go up again from the study, at the same level.
        self.stand(self.owner, self.study)
        self.put_up_bars(self.owner, "south")
        self.assert_shut_both_ways()

    @tag("regression")
    def test_locking_every_door_of_a_room_shuts_nobody_inside(self) -> None:
        """Regression for #5829. The last way round of a room guards that room alone."""
        self.stand(self.owner, self.hall)
        self.telnet(self.owner, "lock north")
        for room, typed in ((self.gallery, "arch"), (self.study, "out")):
            with self.subTest(locked_from=room.key):
                self.stand(self.owner, room)
                self.telnet(self.owner, f"lock {typed}")
                self.assertEqual(self.walk(self.stranger, self.gallery, "arch"), self.gallery)
                self.assertEqual(self.walk(self.stranger, self.study, "out"), self.gallery)
                self.telnet(self.owner, f"unlock {typed}")
        self.assert_shut_both_ways()

    @tag("regression")
    def test_bars_on_the_last_way_round_shut_nobody_inside(self) -> None:
        """Regression for #5829. Bars ordered in the room go on the exit that leads into it."""
        self.stand(self.owner, self.hall)
        self.telnet(self.owner, "lock north")
        self.stand(self.owner, self.study)
        self.put_up_bars(self.owner, "out")
        self.assertEqual(self.walk(self.stranger, self.gallery, "arch"), self.gallery)
        self.assertEqual(self.walk(self.stranger, self.study, "out"), self.gallery)

    def put_up_bars(self, character, exit_name: str) -> None:
        """Type the order for bars, pay for the work and let it finish."""
        told = self.telnet(character, f"defense install bars exit={exit_name}")
        self.assertEqual(told.count("A project to raise this defense"), 1, told)
        project = Project.objects.filter(kind=ProjectKind.ROOM_DEFENSE_INSTALLATION).latest("pk")
        purse = get_or_create_purse(character.sheet_data)
        purse.balance = project.threshold_target * 100
        purse.save(update_fields=["balance"])
        self.telnet(character, f"project/donate {project.pk}={project.threshold_target * 100}")
        ensure_canonical_check_outcome("Success")
        ensure_canonical_check_outcome("Failure")
        scan_active_projects()


class TheWindow(OneDoorCase):
    def test_a_window_asks_about_the_room_it_is_in(self) -> None:
        window = ExitProfile.get_or_create_for_exit(self.way_out)
        window.exit_kind = ExitKind.WINDOW
        window.save(update_fields=["exit_kind"])
        for who in (self.stranger, self.guest):
            self.stand(who, self.let)
            self.assertIn("standing in that room", self.telnet(who, "window open east"), who.key)
        self.assertFalse(ExitProfile.objects.get(pk=window.pk).is_open)
        self.stand(self.tenant, self.let)
        self.assertIn("You open east.", self.telnet(self.tenant, "window open east"))
        self.assertTrue(ExitProfile.objects.get(pk=window.pk).is_open)
        # The other side is the owner's hall, where the tenant holds nothing.
        self.stand(self.tenant, self.hall)
        self.assertIn("standing in that room", self.telnet(self.tenant, "window open west"))


class TheTrusteeAndTheOwner(OneDoorCase):
    @tag("regression")
    def test_a_trustee_shapes_the_house(self) -> None:
        """Regression for #5829. A trustee runs what the building services allow."""
        self.stand(self.trustee, self.hall)
        self.assertIn("Nook dug.", self.telnet(self.trustee, "room/dig north=Nook"))
        self.assertIn("Exit renamed.", self.telnet(self.trustee, "room/renameexit north=arch"))
        self.assertIn("would cut off", self.telnet(self.trustee, "room/removeexit arch"))

    @tag("regression")
    def test_a_trustee_joins_two_rooms_and_drops_one(self) -> None:
        """Regression for #5829. A trustee adds a way between two rooms and removes a room."""
        self.stand(self.trustee, self.hall)
        joined = self.telnet(self.trustee, "room/addexit Small Room there=hatch back=ladder")
        self.assertIn("Linked to Small Room.", joined)
        self.assertEqual(self.walk(self.tenant, self.let, "ladder"), self.hall)
        self.stand(self.trustee, self.let)
        self.assertIn("Room removed.", self.telnet(self.trustee, "room/drop/confirm"))
        self.assertFalse(
            LocationTenancy.objects.filter(tenant_persona=self.persona(self.tenant)).exists()
        )

    def test_what_is_the_owners_alone_stays_so(self) -> None:
        self.stand(self.trustee, self.hall)
        for line in ("room/ultraupkeep", "room/settle", "room/refurbish", "room/prepare"):
            self.assertIn(NOT_YOUR_ROOM, self.telnet(self.trustee, line), line)
        self.stand(self.tenant, self.let)
        self.assertIn(NOT_YOUR_ROOM, self.telnet(self.tenant, "room/dig south=Cellar"))

    @tag("regression")
    def test_a_trustee_opens_the_building_page(self) -> None:
        """Regression for #5829. The page and the room panel answer a trustee."""
        client = self.api_as(self.trustee)
        page = client.get(f"/api/buildings/manager/{self.building.pk}/")
        self.assertEqual(page.status_code, 200)
        comfort = client.get(f"/api/buildings/manager/room/{self.hall.pk}/comfort/")
        self.assertEqual(comfort.status_code, 200)
        panel = client.get(reverse("buildings:building-manager-for-room", args=[self.hall.pk]))
        self.assertTrue(panel.json()["can_manage"])
        tenant = self.api_as(self.tenant)
        refused = tenant.get(f"/api/buildings/manager/{self.building.pk}/")
        self.assertEqual(refused.status_code, 403)


class TheHomeThatIsGone(OneDoorCase, ComesAndGoes):
    def buy_the_house(self, buyer) -> None:
        listing = BuildingListingFactory(building=self.building, price_coppers=5)
        purse = get_or_create_purse(buyer.sheet_data)
        purse.balance = 100
        purse.save()
        bought = self.web(buyer, "purchase_building", listing_id=listing.pk)
        self.assertTrue(bought.detail.success, bought.detail.message)

    @tag("regression")
    def test_giving_up_the_room_takes_its_prestige(self) -> None:
        """Regression for #5829. A home that was given up counts for nothing."""
        self.assertEqual(self.make_home_with_polish(self.tenant, self.let_profile), 10)
        self.web(self.tenant, "end_room_tenancy", tenancy_id=self.lease.pk)
        self.assertEqual(self.prestige(self.tenant), 0)

    @tag("regression")
    def test_dropping_the_room_takes_its_prestige(self) -> None:
        """Regression for #5829. A removed room is nobody's home."""
        self.assertEqual(self.make_home_with_polish(self.tenant, self.let_profile), 10)
        self.stand(self.owner, self.let)
        self.assertIn("Room removed.", self.telnet(self.owner, "room/drop/confirm"))
        self.assertEqual(self.prestige(self.tenant), 0)
        self.assertFalse(
            LocationTenancy.objects.filter(tenant_persona=self.persona(self.tenant)).exists()
        )

    @tag("regression")
    def test_dropping_the_room_ends_the_scene_in_it(self) -> None:
        """Regression for the scene of a removed room that ran on for ever, because somebody
        had lost the connection there a moment before."""
        self.stand(self.owner, self.let)
        self.arrive(self.owner)
        self.arrive(self.tenant)
        scene = SceneFactory(room=self.let)
        self.leave(self.tenant)
        self.assertIn("Room removed.", self.telnet(self.owner, "room/drop/confirm"))
        self.assertFalse(Scene.objects.get(pk=scene.pk).is_active)

    @tag("regression")
    def test_an_owner_can_drop_the_room_they_call_home(self) -> None:
        """Regression for #5829. The owner's home ends with the room, and no error."""
        self.assertEqual(self.make_home_with_polish(self.owner, self.let_profile), 10)
        self.assertIn("Room removed.", self.telnet(self.owner, "room/drop/confirm"))
        self.assertEqual(self.prestige(self.owner), 0)

    @tag("regression")
    def test_selling_the_house_takes_the_buildings_prestige(self) -> None:
        """Regression for #5829. The building's polish follows its deed."""
        category, _ = PolishCategory.objects.get_or_create(name="Splendour")
        BuildingPolish.objects.create(building=self.building, category=category, value=30)
        self.assertEqual(self.make_home_with_polish(self.owner, self.hall_profile), 40)
        self.buy_the_house(self.stranger)
        # The room they called home is polished still; the house is no longer theirs.
        self.assertEqual(self.prestige(self.owner), 10)

    @tag("regression")
    def test_buying_the_house_one_lives_in_adds_the_buildings_prestige(self) -> None:
        """Regression for #5829. The building's polish counts for its new owner at once."""
        category, _ = PolishCategory.objects.get_or_create(name="Splendour")
        BuildingPolish.objects.create(building=self.building, category=category, value=30)
        self.assertEqual(self.make_home_with_polish(self.tenant, self.let_profile), 10)
        self.buy_the_house(self.tenant)
        self.assertEqual(self.prestige(self.tenant), 40)
