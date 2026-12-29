"""Journeys for the builders: a GM staging props mid-scene, and an owner shaping,
staffing and keeping up a house (#3657 tranches 19 and 20).

Every line is typed through the command handler (``JourneyCase.telnet``) or sent
through the web dispatcher (``JourneyCase.web``); the rows asserted are the real
ones the services write. The web canvas names rooms and exits by id rather than by where the
player stands (``ShapingTheHouseFromTheCanvas``), and two of the house's actions
have no verb or button yet, so their dispatch seam is sent here directly
(``purchase_building``, ``start_building_activation``; recorded on #3657).
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi

from actions.constants import ActionBackend
from actions.player_interface import get_player_actions
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import ObjectDisplayData, RoomProfile, RoomSizeTier
from evennia_extensions.seeds import ensure_room_size_tiers
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.buildings.constants import ConditionTier
from world.buildings.factories import (
    BuildingFactory,
    BuildingKindFactory,
    BuildingListingFactory,
    BuildingPermitDetailsFactory,
    DecorationKindFactory,
    PropertyGrantProfileFactory,
)
from world.buildings.models import (
    ArchitecturalStyle,
    Building,
    BuildingListing,
    BuildingSizeTier,
    InteriorDesignDetails,
    ProjectTemplate,
    RoomDecoration,
)
from world.buildings.polish_services import apply_project_completion
from world.buildings.property_grant_services import grant_property_house
from world.buildings.room_services import link_rooms
from world.buildings.seeds import ensure_building_size_tiers
from world.conditions.factories import CapabilityTypeFactory
from world.currency.services import get_or_create_purse
from world.game_clock.models import ScheduledTaskRecord
from world.game_clock.task_registry import clear_registry, get_registered_tasks, run_due_tasks
from world.game_clock.tasks import register_all_tasks
from world.items.factories import ItemTemplateFactory, ItemTemplatePropertyFactory
from world.items.models import ItemInstance
from world.locations.constants import (
    AP_REGEN_TARGET_NAMES,
    HolderType,
    LocationParentType,
    LocationRole,
)
from world.locations.models import LocationOwnership, LocationTenancy, LocationValueModifier
from world.locations.services import grant_tenancy
from world.magic.factories import (
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    KindledStrengthTierFactory,
    ResonanceFactory,
    SubstanceFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.magic.models.trickle import TrickleAccrual
from world.magic.services.gain import get_residence_resonances, resonance_daily_tick
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
)
from world.mechanics.models import ModifierTarget, ObjectProperty
from world.mechanics.services import get_modifier_total
from world.projects.constants import ProjectKind
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import SceneFactory, SceneGMParticipationFactory
from world.scenes.models import Scene
from world.seeds.checks import seed_check_resolution_tables
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.traits.services import ensure_canonical_check_outcome

WEEKLY_UPKEEP_TASK = "buildings.weekly_upkeep"
ROOM_USAGE_FIRST_LINE = "room dig <direction>="
NOT_THE_GM = "Only the scene's GM or staff can do that."


def room_in_building(case: JourneyCase, name: str, area, *, size: RoomSizeTier, grid=(0, 0, 0)):
    """A room of the building's area, sized and placed on the grid."""
    room = case.make_room(name)
    profile, _ = RoomProfile.objects.update_or_create(
        objectdb=room,
        defaults={
            "area": area,
            "size": size,
            "grid_x": grid[0],
            "grid_y": grid[1],
            "floor": grid[2],
        },
    )
    return room, profile


def exits_named(room: ObjectDB) -> list[str]:
    return sorted(
        ObjectDB.objects.filter(
            db_typeclass_path="typeclasses.exits.Exit", db_location=room
        ).values_list("db_key", flat=True)
    )


def exit_named(room: ObjectDB, name: str) -> ObjectDB:
    return ObjectDB.objects.get(
        db_typeclass_path="typeclasses.exits.Exit", db_location=room, db_key=name
    )


def staff(case: JourneyCase, character: ObjectDB) -> None:
    """Make the character's player staff (the staging gate's first branch)."""
    account = case.account_of(character)
    account.is_staff = True
    account.save(update_fields=["is_staff"])


def own_area(persona, area) -> None:
    LocationOwnership.objects.create(
        parent_type=LocationParentType.AREA,
        area=area,
        holder_type=HolderType.PERSONA,
        holder_persona=persona,
    )


class StagingAProp(JourneyCase):
    """Ysmay runs the scene in the Long Hall; Hobb and Wren play in it."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Long Hall")
        self.profile = RoomProfileFactory(objectdb=self.hall)
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.wren = self.make_player("Wren", room=self.hall)
        self.scene = SceneFactory(location=self.profile, is_active=True)
        SceneGMParticipationFactory(scene=self.scene, account=self.account_of(self.ysmay))
        self.torch = ItemTemplateFactory(name="Improv Torch")
        self.flammable = PropertyFactory(name="flammable")
        ItemTemplatePropertyFactory(item_template=self.torch, property=self.flammable)
        self.dark = PropertyFactory(name="dark")
        self.sturdy = PropertyFactory(name="sturdy")

    def staged_torch(self) -> ObjectDB:
        return ItemInstance.objects.get(template=self.torch).game_object

    def test_the_gm_conjures_a_torch_and_tags_the_room(self) -> None:
        self.assertIn("stage prop <prop>", self.telnet(self.ysmay, "stage"))
        self.assertIn("stage prop <prop>", self.telnet(self.ysmay, "stage frobnicate"))
        self.assertIn(NOT_THE_GM, self.telnet(self.hobb, "stage prop Improv Torch"))
        self.assertFalse(ItemInstance.objects.filter(template=self.torch).exists())

        self.assertIn("stage prop <prop>", self.telnet(self.ysmay, "stage prop"))
        self.assertIn("'Nothing' not found.", self.telnet(self.ysmay, "stage prop Nothing"))
        self.assertIn(
            "Created Improv Torch in this room.",
            self.telnet(self.ysmay, "stage prop Improv Torch"),
        )
        torch = self.staged_torch()
        self.assertEqual(torch.location, self.hall)
        self.assertTrue(
            ObjectProperty.objects.filter(object=torch, property=self.flammable).exists(),
            "a staged prop carries its template's default properties",
        )

        self.assertIn(
            "stage property <property> [=<target>]", self.telnet(self.ysmay, "stage property")
        )
        self.assertIn("'glowing' not found.", self.telnet(self.ysmay, "stage property glowing"))
        self.assertIn("The Long Hall is now dark.", self.telnet(self.ysmay, "stage property dark"))
        self.assertTrue(
            ObjectProperty.objects.filter(object=self.hall, property=self.dark).exists()
        )
        self.assertIn(
            "Improv Torch is now sturdy.",
            self.telnet(self.ysmay, "stage property sturdy = Improv Torch"),
        )
        self.assertTrue(ObjectProperty.objects.filter(object=torch, property=self.sturdy).exists())
        self.assertIn(
            "'Nothing' not found.", self.telnet(self.ysmay, "stage property sturdy = Nothing")
        )
        self.assertIn(NOT_THE_GM, self.telnet(self.hobb, "stage property dark"))

        # The web sends the same two actions with ids.
        result = self.web(self.ysmay, "stage_property", property="dark", target_id=torch.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "Improv Torch is now dark.")
        result = self.web(self.ysmay, "stage_prop", item_template="Improv Torch")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(ItemInstance.objects.filter(template=self.torch).count(), 2)
        result = self.web(self.ysmay, "stage_prop")
        self.assertEqual(result.detail.message, "Choose a target first.")
        result = self.web(self.ysmay, "stage_property")
        self.assertEqual(result.detail.message, "Choose a target first.")

        # Staff stage anywhere, with no scene to run (tranche 20).
        marrow = self.make_player("Marrow", room=self.make_room("The Back Stair"))
        staff(self, marrow)
        self.assertIn(
            "Created Improv Torch in this room.", self.telnet(marrow, "stage prop Improv Torch")
        )
        self.assertEqual(ItemInstance.objects.filter(template=self.torch).count(), 3)

    @tag("regression")
    def test_a_player_at_the_start_of_a_scene_may_not_stage_in_it(self) -> None:
        """Regression for #5034. Everyone present when a scene starts is its co-owner, and a
        co-owner could stage any item, tag anything, mark a substance and kindle a resonance."""
        green = self.make_room("The Green")
        orla = self.make_player("Orla", room=green)
        bram = self.make_player("Bram", room=green)
        resonance = CharacterResonanceFactory(character_sheet=orla.sheet_data).resonance
        KindledStrengthTierFactory()
        substance = SubstanceFactory()
        started = self.web(orla, "start_scene")
        self.assertTrue(started.detail.success, started.detail.message)
        scene = Scene.objects.get(location_id=green.pk, is_active=True)
        self.assertTrue(scene.is_owner(self.account_of(bram)))

        for key, kwargs in (
            ("stage_prop", {"item_template": "Improv Torch"}),
            ("stage_property", {"property": "dark"}),
            ("stage_substance", {"substance": substance.pk}),
            ("stage_substance_absent", {"substance": substance.pk}),
            ("stage_kindle", {"resonance": str(resonance.pk), "target_id": orla.pk}),
            ("gm_list_substances", {}),
            ("gm_list_kindling", {}),
        ):
            with self.subTest(key=key):
                refused = self.web(bram, key, **kwargs)
                self.assertFalse(refused.detail.success, refused.detail.message)
                self.assertEqual(refused.detail.message, NOT_THE_GM)
        self.assertFalse(ItemInstance.objects.filter(template=self.torch).exists())

    def test_a_staged_torch_offers_ignite_to_the_one_who_can(self) -> None:
        seed_check_resolution_tables()
        capability = CapabilityTypeFactory(name="generation", innate_level_tenths=0)
        technique = TechniqueFactory(intensity=1)
        TechniqueCapabilityGrantFactory(
            technique=technique, capability=capability, base_value=5, intensity_multiplier=0
        )
        CharacterTechniqueFactory(character=self.hobb.sheet_data, technique=technique)
        template = ChallengeTemplateFactory(name="Ignite Torch", severity_level=0)
        application = ApplicationFactory(
            name="Ignite",
            capability=capability,
            target_property=self.flammable,
            default_template=template,
        )
        ChallengeApproachFactory(
            challenge_template=template, application=application, display_name="Ignite it"
        )

        self.telnet(self.ysmay, "stage prop Improv Torch")
        torch = self.staged_torch()

        def ignites_for(character: ObjectDB) -> list:
            return [
                action
                for action in get_player_actions(character)
                if action.backend == ActionBackend.WORLD_INTERACTION
                and action.ref.target_object_id == torch.pk
            ]

        offered = ignites_for(self.hobb)
        # Igniting by the technique casts it (#5503). Out of a fight her control makes the
        # cast free, so the entry keeps its own name.
        self.assertEqual([action.display_name for action in offered], ["Ignite it"])
        self.assertEqual(ignites_for(self.wren), [], "Wren never learned the technique")


class HouseCase(JourneyCase):
    """The Lantern: a one-room townhouse Ysmay owns, with Hobb standing in it."""

    def setUp(self) -> None:
        super().setUp()
        ensure_room_size_tiers()
        self.modest = RoomSizeTier.objects.get(name="Modest")
        self.snug = RoomSizeTier.objects.get(name="Snug")
        self.area = AreaFactory(name="The Lantern", level=AreaLevel.BUILDING)
        self.building = BuildingFactory(
            area=self.area, kind=BuildingKindFactory(name="Townhouse"), space_budget=100
        )
        self.entry, self.entry_profile = room_in_building(
            self, "Entry Hall", self.area, size=self.modest
        )
        self.building.entry_room = self.entry_profile
        self.building.save(update_fields=["entry_room"])
        self.ysmay = self.make_player("Ysmay", room=self.entry)
        self.hobb = self.make_player("Hobb", room=self.entry)
        self.owner = self.ysmay.sheet_data.primary_persona
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.area,
            holder_type=HolderType.PERSONA,
            holder_persona=self.owner,
        )
        self.purse = get_or_create_purse(self.ysmay.sheet_data)
        self.purse.balance = 1_000
        self.purse.save()


class ShapingTheHouse(HouseCase):
    def test_digging_linking_and_dropping_rooms(self) -> None:
        told = self.telnet(self.ysmay, "room")
        self.assertIn(ROOM_USAGE_FIRST_LINE, told)
        self.assertIn(ROOM_USAGE_FIRST_LINE, self.telnet(self.ysmay, "room/frob something"))

        self.assertIn(
            "room dig <direction>=<name> [like=<like>] [size=<size>]",
            self.telnet(self.ysmay, "room/dig"),
        )
        self.assertIn("room dig", self.telnet(self.ysmay, "room/dig west="))
        self.assertIn(
            "'sideways' isn't a direction.", self.telnet(self.ysmay, "room/dig sideways=Nook")
        )
        self.assertIn(
            "Kitchen dug. Space: 50/100.", self.telnet(self.ysmay, "room/dig north=Kitchen")
        )
        kitchen = ObjectDB.objects.get(db_key="Kitchen")
        self.assertEqual(exits_named(self.entry), ["north"])
        self.assertEqual(exits_named(kitchen), ["south"])

        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, kitchen)
        self.assertIn(
            "Loft dug. Space: 60/100.",
            self.telnet(self.ysmay, "room/dig up=Loft like=Entry Hall size=Snug"),
        )
        loft = ObjectDB.objects.get(db_key="Loft")
        self.assertEqual(loft.room_profile.size, self.snug)
        self.assertIn("Room is now Snug. Space: 45/100.", self.telnet(self.ysmay, "room/size Snug"))
        self.assertIn("'Huge' not found.", self.telnet(self.ysmay, "room/size Huge"))

        self.assertIn("Type 'room/drop/confirm' to proceed.", self.telnet(self.ysmay, "room/drop"))
        self.assertIn(
            "Removing this room would cut off: Loft. Re-link them first.",
            self.telnet(self.ysmay, "room/drop/confirm"),
        )
        self.telnet(self.ysmay, "south")
        self.assertIn("room addexit <to>", self.telnet(self.ysmay, "room/addexit"))
        self.assertIn(
            "room addexit <to>",
            self.telnet(self.ysmay, "room/addexit Loft there=up the ladder"),
        )
        self.assertIn(
            "'Nowhere' not found.",
            self.telnet(self.ysmay, "room/addexit Nowhere there=there back=back"),
        )
        self.assertIn(
            "Linked to Loft.",
            self.telnet(self.ysmay, "room/addexit Loft there=up the ladder back=down the ladder"),
        )
        self.assertEqual(exits_named(self.entry), ["north", "up the ladder"])
        self.assertEqual(exits_named(loft), ["down", "down the ladder"])

        self.assertIn(
            "room renameexit <exit>", self.telnet(self.ysmay, "room/renameexit up the ladder")
        )
        self.assertIn(
            "Exit renamed.", self.telnet(self.ysmay, "room/renameexit up the ladder=the ladder")
        )
        self.assertEqual(exits_named(self.entry), ["north", "the ladder"])
        self.assertIn("'nowhere' not found.", self.telnet(self.ysmay, "room/removeexit nowhere"))
        # Loft still has its way through the Kitchen, so the ladder may go, and come back.
        self.assertIn("Exit removed.", self.telnet(self.ysmay, "room/removeexit the ladder"))
        self.assertEqual(exits_named(self.entry), ["north"])
        self.assertEqual(exits_named(loft), ["down"])
        self.assertIn(
            "Linked to Loft.",
            self.telnet(self.ysmay, "room/addexit Loft there=the ladder back=down the ladder"),
        )

        self.telnet(self.ysmay, "north")
        self.assertIn("Room removed.", self.telnet(self.ysmay, "room/drop/confirm"))
        self.assertEqual(self.ysmay.location, self.entry)
        self.assertFalse(ObjectDB.objects.filter(pk=kitchen.pk).exists())
        # The dropped room's own exits go with it; they had moved into the entry
        # hall with the rest of its contents and outlived it (tranche 19).
        self.assertEqual(exits_named(self.entry), ["the ladder"])
        self.assertEqual(exits_named(loft), ["down the ladder"])
        self.assertIn(
            "Removing that exit would cut off: Loft. Link them another way first.",
            self.telnet(self.ysmay, "room/removeexit the ladder"),
        )

        self.telnet(self.ysmay, "the ladder")
        self.assertEqual(self.ysmay.location, loft)
        self.assertIn("Room removed.", self.telnet(self.ysmay, "room/drop/confirm"))
        self.assertEqual(self.ysmay.location, self.entry)
        self.assertEqual(exits_named(self.entry), [])
        self.assertIn(
            "The entry room can't be removed", self.telnet(self.ysmay, "room/drop/confirm")
        )

    def test_naming_describing_and_mapping(self) -> None:
        self.assertIn("room name <name>", self.telnet(self.ysmay, "room/name"))
        self.assertIn("Room updated.", self.telnet(self.ysmay, "room/name The Solar"))
        self.assertIn("room desc <description>", self.telnet(self.ysmay, "room/desc"))
        self.assertIn("Room updated.", self.telnet(self.ysmay, "room/desc Warm light, worn rugs."))
        self.assertIn("Warm light, worn rugs.", self.telnet(self.ysmay, "look"))
        self.assertIn(
            "room public <public|private>", strip_ansi(self.telnet(self.ysmay, "room/public"))
        )
        self.assertIn("Room updated.", self.telnet(self.ysmay, "room/public public"))
        self.assertTrue(RoomProfile.objects.get(pk=self.entry_profile.pk).is_public)
        self.assertIn("Room updated.", self.telnet(self.ysmay, "build/public private"))
        self.assertFalse(RoomProfile.objects.get(pk=self.entry_profile.pk).is_public)
        self.assertIn("Room updated.", self.telnet(self.ysmay, "manageroom/name The Hall"))
        self.assertIn("/100", self.telnet(self.ysmay, "room/map"))

    def test_dressing_the_room_in_an_aura(self) -> None:
        """``room/aura`` tags the room with a resonance she has claimed, and ``clear`` takes
        it off; an unknown name is not found, and one she never claimed is refused."""
        copperi = ResonanceFactory(name="Copperi")
        ResonanceFactory(name="Predari")
        CharacterResonanceFactory(character_sheet=self.ysmay.sheet_data, resonance=copperi)
        tagged = LocationValueModifier.objects.filter(
            room_profile=self.entry_profile, resonance=copperi
        )

        self.assertIn("room aura <resonance>", self.telnet(self.ysmay, "room/aura"))
        self.assertIn("'Nonexistent' not found.", self.telnet(self.ysmay, "room/aura Nonexistent"))
        self.assertIn(
            "You haven't claimed that resonance.", self.telnet(self.ysmay, "room/aura Predari")
        )
        self.assertFalse(tagged.exists())
        self.assertIn(
            "You tag this room with Copperi.", self.telnet(self.ysmay, "room/aura Copperi")
        )
        self.assertTrue(tagged.exists())
        self.assertIn(
            "You untag Copperi from this room.", self.telnet(self.ysmay, "room/aura clear Copperi")
        )
        self.assertFalse(tagged.exists())

    def test_a_private_scene_keeps_its_room_off_the_public_list(self) -> None:
        """A publicly listed room hosts only public scenes (#1287): its owner cannot list it
        while a private one runs there, and staff "can never force a room public" over it."""
        refusal = "A non-public scene is happening here. It must end before the room can be public."
        self.assertIn("Room updated.", self.telnet(self.ysmay, "room/public private"))
        scene = SceneFactory(location=self.entry_profile, privacy_mode=ScenePrivacyMode.PRIVATE)
        marrow = self.make_player("Marrow", room=self.make_room("The Street"))
        account = self.account_of(marrow)
        account.is_staff = True
        account.save(update_fields=["is_staff"])

        def staff_edit(**changes: object) -> str:
            told = self.web(marrow, "staff_edit_room", room_id=self.entry.pk, **changes)
            return told.detail.message

        self.assertIn(refusal, self.telnet(self.ysmay, "room/public public"))
        self.assertEqual(staff_edit(is_public=True), refusal)
        self.assertFalse(RoomProfile.objects.get(pk=self.entry_profile.pk).is_public)
        # Staff need no standing for the rest of the edit, and a new name keeps the description.
        self.assertIn("Room updated.", self.telnet(self.ysmay, "room/desc Warm light."))
        self.assertEqual(staff_edit(name="The Long Hall"), "The Long Hall updated.")
        shown = ObjectDisplayData.objects.get(object=self.entry)
        self.assertEqual(
            (shown.longname, shown.permanent_description), ("The Long Hall", "Warm light.")
        )

        scene.is_active = False
        scene.save(update_fields=["is_active"])
        self.assertIn("Room updated.", self.telnet(self.ysmay, "room/public public"))
        self.assertTrue(RoomProfile.objects.get(pk=self.entry_profile.pk).is_public)

    def test_a_stranger_may_not_restructure(self) -> None:
        for line in (
            "room/dig north=Cellar",
            "room/size Snug",
            "room/name The Squat",
            "room/addexit Nowhere=a,b",
            "room/drop/confirm",
        ):
            told = self.telnet(self.hobb, line)
            self.assertNotIn("Room updated.", told)
            self.assertNotIn("dug.", told)
            self.assertTrue(told.strip(), f"{line!r} answered nothing")
        self.assertFalse(ObjectDB.objects.filter(db_key="Cellar").exists())
        self.assertEqual(RoomProfile.objects.get(pk=self.entry_profile.pk).size, self.modest)


class ShapingTheHouseFromTheCanvas(HouseCase):
    """The web canvas names rooms and exits by id, wherever Ysmay stands (tranche 20)."""

    def setUp(self) -> None:
        super().setUp()
        self.study, self.study_profile = room_in_building(
            self, "Study", self.area, size=self.modest, grid=(1, 0, 0)
        )
        link_rooms(
            persona=self.owner,
            room_a=self.entry,
            room_b=self.study,
            name_ab="study door",
            name_ba="hall door",
        )

    def study_size(self) -> RoomSizeTier:
        return RoomProfile.objects.get(pk=self.study_profile.pk).size

    def test_rooms_and_exits_by_id(self) -> None:
        told = self.web(self.ysmay, "resize_room", room_id=self.study.pk, size="Snug")
        self.assertEqual(told.detail.message, "Room is now Snug. Space: 35/100.")
        self.assertEqual(self.study_size(), self.snug)
        self.assertEqual(RoomProfile.objects.get(pk=self.entry_profile.pk).size, self.modest)
        told = self.web(self.ysmay, "resize_room", room_id=999999, size="Snug")
        self.assertEqual(told.detail.message, "No such room.")

        told = self.web(
            self.ysmay, "dig_room", room_id=self.study.pk, direction="north", name="Attic Stair"
        )
        self.assertEqual(told.detail.message, "Attic Stair dug. Space: 60/100.")
        self.assertEqual(exits_named(self.study), ["hall door", "north"])
        self.assertEqual(exits_named(self.entry), ["study door"])

        far, _ = room_in_building(self, "Far Wing", self.area, size=self.snug, grid=(5, 5, 0))
        told = self.web(
            self.ysmay,
            "link_rooms",
            room_id=self.study.pk,
            to_room_id=far.pk,
            name_there="arched door",
            name_back="back to the study",
        )
        self.assertEqual(told.detail.message, "Linked to Far Wing.")
        arched = exit_named(self.study, "arched door")
        self.assertEqual(arched.db_destination, far)
        told = self.web(
            self.ysmay, "rename_exit", room_id=self.entry.pk, exit_id=arched.pk, name="nope"
        )
        self.assertEqual(told.detail.message, f"'{arched.pk}' not found.")
        told = self.web(
            self.ysmay, "rename_exit", room_id=self.study.pk, exit_id=arched.pk, name="grand stair"
        )
        self.assertEqual(told.detail.message, "Exit renamed.")
        self.assertEqual(exits_named(self.study), ["grand stair", "hall door", "north"])
        told = self.web(self.ysmay, "unlink_rooms", room_id=self.study.pk, exit_id=arched.pk)
        self.assertEqual(
            told.detail.message,
            "Removing that exit would cut off: Far Wing. Link them another way first.",
        )
        self.web(
            self.ysmay,
            "link_rooms",
            room_id=self.entry.pk,
            to_room_id=far.pk,
            name_there="east",
            name_back="west",
        )
        told = self.web(self.ysmay, "unlink_rooms", room_id=self.study.pk, exit_id=arched.pk)
        self.assertEqual(told.detail.message, "Exit removed.")
        self.assertEqual(exits_named(self.study), ["hall door", "north"])
        self.assertEqual(exits_named(far), ["west"])

        told = self.web(self.ysmay, "place_room", room_id=self.study.pk)
        self.assertEqual(told.detail.message, "Pick a spot on the map.")
        told = self.web(
            self.ysmay, "place_room", room_id=self.study.pk, grid_x=0, grid_y=0, floor=0
        )
        self.assertEqual(told.detail.message, "That spot on the map is already occupied.")
        told = self.web(
            self.ysmay, "place_room", room_id=self.study.pk, grid_x=2, grid_y=2, floor=0
        )
        self.assertEqual(told.detail.message, "Room placed.")
        placed = RoomProfile.objects.get(pk=self.study_profile.pk)
        self.assertEqual((placed.grid_x, placed.grid_y), (2, 2))

    def test_standing_is_read_off_the_named_room(self) -> None:
        # Hobb is made a tenant of the entry hall while he stands in it, then goes home
        # to a hovel of his own across town.
        self.assertIn("Hobb is now a tenant here.", self.telnet(self.ysmay, "room/tenant Hobb"))
        hovel_area = AreaFactory(name="The Hovel", level=AreaLevel.BUILDING)
        hovel = BuildingFactory(
            area=hovel_area, kind=BuildingKindFactory(name="Hut"), space_budget=50
        )
        hovel_room, hovel_profile = room_in_building(self, "Hovel", hovel_area, size=self.snug)
        hovel.entry_room = hovel_profile
        hovel.save(update_fields=["entry_room"])
        own_area(self.hobb.sheet_data.primary_persona, hovel_area)
        self.hobb.location = hovel_room

        told = self.web(self.hobb, "resize_room", room_id=self.study.pk, size="Snug")
        self.assertEqual(told.detail.message, "You don't own this room.")
        self.assertEqual(self.study_size(), self.modest)
        told = self.web(self.ysmay, "resize_room", room_id=hovel_room.pk, size="Modest")
        self.assertEqual(told.detail.message, "You don't own this room.")
        self.assertEqual(RoomProfile.objects.get(pk=hovel_profile.pk).size, self.snug)

        told = self.web(self.hobb, "edit_room", room_id=self.study.pk, name="Hijacked")
        self.assertEqual(told.detail.message, "You have no standing in this room.")
        self.assertFalse(ObjectDisplayData.objects.filter(object=self.study).exists())
        told = self.web(self.ysmay, "edit_room", room_id=999999, name="Nowhere")
        self.assertEqual(told.detail.message, "No such room.")
        # A tenant redescribes his room from wherever he stands.
        told = self.web(
            self.hobb,
            "edit_room",
            room_id=self.entry.pk,
            name="Remote Edit",
            description="Lived in.",
        )
        self.assertEqual(told.detail.message, "Room updated.")
        shown = ObjectDisplayData.objects.get(object=self.entry)
        self.assertEqual(
            (shown.longname, shown.permanent_description), ("Remote Edit", "Lived in.")
        )
        # ... and the owner from her own hall, with no id at all.
        told = self.web(self.ysmay, "edit_room", name="The Hall")
        self.assertEqual(told.detail.message, "Room updated.")
        self.assertEqual(ObjectDisplayData.objects.get(object=self.entry).longname, "The Hall")


class KeepingTheHousehold(HouseCase):
    def grants_for(self, character: ObjectDB) -> list[str]:
        persona = character.sheet_data.primary_persona
        return sorted(
            LocationTenancy.objects.filter(
                room_profile=self.entry_profile, tenant_persona=persona, ends_at__isnull=True
            ).values_list("kind", flat=True)
        )

    def test_keys_tenancies_and_evictions(self) -> None:
        self.assertIn("room key <tenant>", self.telnet(self.ysmay, "room/key"))
        self.assertIn("room tenant <tenant>", self.telnet(self.ysmay, "room/tenant"))
        self.assertIn("room trustee <tenant>", self.telnet(self.ysmay, "room/trustee"))
        told = self.telnet(self.ysmay, "room/key Nobody")
        self.assertEqual(told.count("'Nobody' not found."), 1, told)

        self.assertIn("Hobb now holds a key here.", self.telnet(self.ysmay, "room/key Hobb"))
        self.assertEqual(self.grants_for(self.hobb), [LocationRole.GUEST])
        self.assertIn("Hobb is now a tenant here.", self.telnet(self.ysmay, "room/tenant Hobb"))
        self.assertIn("Hobb is now a trustee here.", self.telnet(self.ysmay, "room/trustee Hobb"))
        self.assertEqual(
            self.grants_for(self.hobb),
            sorted([LocationRole.GUEST, LocationRole.TENANT, LocationRole.TRUSTEE]),
        )

        self.assertIn("room evict <person>", self.telnet(self.ysmay, "room/evict"))
        self.assertIn("Tenancy ended.", self.telnet(self.ysmay, "room/evict Hobb"))
        self.assertEqual(
            self.grants_for(self.hobb), sorted([LocationRole.GUEST, LocationRole.TENANT])
        )
        self.assertIn("Tenancy ended.", self.telnet(self.ysmay, "room/evict Hobb"))
        self.assertEqual(self.grants_for(self.hobb), [LocationRole.GUEST])
        self.assertIn("Tenancy ended.", self.telnet(self.ysmay, "room/evict Hobb"))
        self.assertEqual(self.grants_for(self.hobb), [])
        self.assertIn("Hobb holds no grant here.", self.telnet(self.ysmay, "room/evict Hobb"))

    def test_the_ladder_of_who_may_grant_and_revoke(self) -> None:
        wren = self.make_player("Wren", room=self.entry)
        wren_persona = wren.sheet_data.primary_persona
        hobb_persona = self.hobb.sheet_data.primary_persona

        # A key alone gives no say here.
        self.assertIn("Wren now holds a key here.", self.telnet(self.ysmay, "room/key Wren"))
        self.assertIn("You have no standing in this room.", self.telnet(wren, "room/key Hobb"))
        self.assertIn("Tenancy ended.", self.telnet(self.ysmay, "room/evict Wren"))

        # A tenant hands out keys, never a tenancy or a trusteeship.
        self.assertIn("Hobb is now a tenant here.", self.telnet(self.ysmay, "room/tenant Hobb"))
        self.assertIn("Wren now holds a key here.", self.telnet(self.hobb, "room/key Wren"))
        key = LocationTenancy.objects.get(
            tenant_persona=wren_persona, kind=LocationRole.GUEST, ends_at__isnull=True
        )
        self.assertEqual(key.granted_by, hobb_persona)
        for line in ("room/tenant Wren", "room/trustee Wren"):
            self.assertIn(
                "You can hand out a key here, but not a tenancy.", self.telnet(self.hobb, line)
            )
        self.assertEqual(self.grants_for(wren), [LocationRole.GUEST])

        # A trustee installs tenants; only the owner appoints a trustee.
        self.assertIn("Hobb is now a trustee here.", self.telnet(self.ysmay, "room/trustee Hobb"))
        self.assertIn("Wren is now a tenant here.", self.telnet(self.hobb, "room/tenant Wren"))
        self.assertIn(
            "Only the owner can appoint a trustee.", self.telnet(self.hobb, "room/trustee Wren")
        )
        self.assertEqual(self.grants_for(wren), sorted([LocationRole.GUEST, LocationRole.TENANT]))

        # Revocation follows the chain of grants: the owner's tenancy outranks Hobb's key,
        # and it is not Hobb's to take back; Wren may always leave.
        self.assertIn("Wren is now a trustee here.", self.telnet(self.ysmay, "room/trustee Wren"))
        self.assertIn(
            "You didn't grant that, so you can't take it back. Only the owner can.",
            self.telnet(self.hobb, "room/evict Wren"),
        )
        self.assertIn("Tenancy ended.", self.telnet(wren, "room/evict Wren"))
        self.assertEqual(self.grants_for(wren), sorted([LocationRole.GUEST, LocationRole.TENANT]))

        # The web names the persona and the rung; the ladder is the same service.
        # The web names the persona and the rung, and the room by id, as the building
        # manager's tenant section sends them (frontend/src/buildings/components/TenantSection.tsx).
        told = self.web(
            self.ysmay,
            "assign_room_tenant",
            room_id=self.entry.pk,
            tenant_persona_id=wren_persona.pk,
            kind="landlord",
        )
        self.assertEqual(told.detail.message, "Grant a guest key, a tenancy, or a trusteeship.")
        told = self.web(
            self.ysmay, "assign_room_tenant", room_id=self.entry.pk, tenant_persona_id=999999
        )
        self.assertEqual(told.detail.message, "'999999' not found.")
        told = self.web(
            self.hobb,
            "assign_room_tenant",
            room_id=self.entry.pk,
            tenant_persona_id=wren_persona.pk,
        )
        self.assertEqual(told.detail.message, "Wren is now a tenant here.")
        # A trustee of the hall reaches it by id from the street; a tenant naming the same
        # id is held to the same ladder.
        self.hobb.location = self.make_room("The Street")
        told = self.web(
            self.hobb,
            "assign_room_tenant",
            room_id=self.entry.pk,
            tenant_persona_id=wren_persona.pk,
            kind="guest",
        )
        self.assertEqual(told.detail.message, "Wren now holds a key here.")
        told = self.web(
            wren, "assign_room_tenant", room_id=self.entry.pk, tenant_persona_id=hobb_persona.pk
        )
        self.assertEqual(told.detail.message, "You can hand out a key here, but not a tenancy.")
        self.hobb.location = self.entry
        self.assertEqual(
            LocationTenancy.objects.filter(
                tenant_persona=wren_persona, kind=LocationRole.TENANT, ends_at__isnull=True
            ).count(),
            2,
            "a second tenancy is a second row, by design",
        )
        told = self.web(self.ysmay, "end_room_tenancy", tenancy_id=999999)
        self.assertEqual(told.detail.message, "No such tenancy.")
        told = self.web(self.ysmay, "end_room_tenancy", tenancy_id=key.pk)
        self.assertEqual(told.detail.message, "Tenancy ended.")
        self.assertIsNotNone(LocationTenancy.objects.get(pk=key.pk).ends_at)

    def test_a_tenant_redescribes_and_calls_it_home(self) -> None:
        told = self.telnet(self.hobb, "room/home")
        self.assertNotIn("This is home now.", told)
        self.assertTrue(told.strip())
        self.assertIn("Hobb is now a tenant here.", self.telnet(self.ysmay, "room/tenant Hobb"))
        self.assertIn("Room updated.", self.telnet(self.hobb, "room/desc A tenant's touch."))
        told = self.telnet(self.hobb, "room/dig north=Cellar")
        self.assertNotIn("dug.", told)
        self.assertIn("This is home now.", self.telnet(self.hobb, "room/home"))
        self.assertTrue(
            LocationTenancy.objects.filter(
                room_profile=self.entry_profile,
                tenant_persona=self.hobb.sheet_data.primary_persona,
                is_primary_home=True,
            ).exists()
        )
        self.assertIn("This is home now.", self.telnet(self.ysmay, "room/home"))
        self.assertTrue(
            LocationTenancy.objects.filter(
                room_profile=self.entry_profile, tenant_persona=self.owner, is_primary_home=True
            ).exists(),
            "the owner's home is minted as her own tenancy",
        )

    def test_a_key_gives_no_home_and_a_tenancy_does(self) -> None:
        """A key is "a key to the front door and nothing else" (ADR-0305). The first room he
        rents is his home and residence, and its aura is his to draw on (#2036). Losing a key
        leaves all three, and an eviction leaves only the home he recalls to."""
        self.hobb.home = None
        sheet = self.hobb.sheet_data
        copperi = ResonanceFactory(name="Copperi")
        for player in (self.ysmay, self.hobb):
            CharacterResonanceFactory(character_sheet=player.sheet_data, resonance=copperi)
        self.assertIn("You tag this room with", self.telnet(self.ysmay, "room/aura Copperi"))

        def lives() -> tuple[int | None, int | None, set]:
            return self.hobb.db_home_id, sheet.current_residence_id, get_residence_resonances(sheet)

        self.assertIn("Hobb now holds a key here.", self.telnet(self.ysmay, "room/key Hobb"))
        self.assertEqual(lives(), (None, None, set()))
        self.assertIn("You have no standing in this room.", self.telnet(self.hobb, "room/home"))
        key = LocationTenancy.objects.get(tenant_persona=sheet.primary_persona)

        self.assertIn("Hobb is now a tenant here.", self.telnet(self.ysmay, "room/tenant Hobb"))
        settled = (self.entry.pk, self.entry_profile.pk, {copperi})
        self.assertEqual(lives(), settled)
        told = self.web(self.ysmay, "end_room_tenancy", tenancy_id=key.pk)
        self.assertEqual(told.detail.message, "Tenancy ended.")
        self.assertEqual(lives(), settled)
        self.assertIn("Tenancy ended.", self.telnet(self.ysmay, "room/evict Hobb"))
        self.assertEqual(lives(), (self.entry.pk, None, set()))

    @tag("regression")
    def test_a_trustee_lives_there_only_when_he_says_so(self) -> None:
        """Regression for #5677. "A trustee may hold real authority over a keep they have never
        slept in" (#3902), so the trusteeship is no home until he calls the hall one."""
        self.hobb.home = None
        sheet = self.hobb.sheet_data

        self.assertIn("Hobb is now a trustee here.", self.telnet(self.ysmay, "room/trustee Hobb"))
        self.assertEqual((self.hobb.db_home_id, sheet.current_residence_id), (None, None))

        self.assertIn("This is home now.", self.telnet(self.hobb, "home/set"))
        self.assertEqual(
            (self.hobb.db_home_id, sheet.current_residence_id),
            (self.entry.pk, self.entry_profile.pk),
        )

    @tag("regression")
    def test_a_home_pays_until_the_lease_that_keeps_it_is_gone(self) -> None:
        """Regression for #5677. Hobb's guild leases the hall as well. When his own tenancy ends
        he still lives there through the guild, and when the lease goes his days pay nothing."""
        self.hobb.home = None
        sheet = self.hobb.sheet_data
        copperi = ResonanceFactory(name="Copperi")
        for player in (self.ysmay, self.hobb):
            CharacterResonanceFactory(character_sheet=player.sheet_data, resonance=copperi)
        self.telnet(self.ysmay, "room/aura Copperi")
        guild = OrganizationFactory(name="The Lamplighters")
        OrganizationMembershipFactory(organization=guild, persona=sheet.primary_persona)
        lease = grant_tenancy(
            kind=LocationRole.TENANT, room_profile=self.entry_profile, tenant_organization=guild
        )

        def days_paid() -> int:
            resonance_daily_tick()
            return TrickleAccrual.objects.filter(character_sheet=sheet).count()

        self.telnet(self.ysmay, "room/tenant Hobb")
        self.assertEqual(days_paid(), 1)
        self.assertIn("Tenancy ended.", self.telnet(self.ysmay, "room/evict Hobb"))
        self.assertEqual(days_paid(), 2)
        told = self.web(self.ysmay, "end_room_tenancy", tenancy_id=lease.pk)
        self.assertEqual(told.detail.message, "Tenancy ended.")
        self.assertEqual(days_paid(), 2)


class KeepingTheHouseUp(HouseCase):
    def setUp(self) -> None:
        super().setUp()
        DecorationKindFactory(name="Great Hearth")
        DecorationKindFactory(name="Rug", amenity=50, cost_coppers=40)
        DecorationKindFactory(name="Chandelier", amenity=2500, cost_coppers=500_000)
        ProjectTemplate.objects.create(name="Gilded Hall", base_cost=10)
        ArchitecturalStyle.objects.create(name="Antique Imperial", is_default=True)
        BuildingKindFactory(name="Workshop")
        BuildingKindFactory(name="Occult Manor", is_occult=True)

    def test_fixtures_extensions_decoration_and_style(self) -> None:
        self.assertIn("room fixture <kind>", self.telnet(self.ysmay, "room/fixture"))
        self.assertIn("Great Hearth placed.", self.telnet(self.ysmay, "room/fixture Great Hearth"))
        self.assertIn(
            "Great Hearth removed.", self.telnet(self.ysmay, "room/removefixture Great Hearth")
        )
        self.assertIn(
            "'Great Hearth' not found.",
            self.telnet(self.ysmay, "room/removefixture Great Hearth"),
        )
        # A priced fixture is paid for out of the purse (tranche 20).
        self.assertIn("Rug placed. (-40c)", self.telnet(self.ysmay, "room/fixture Rug"))
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.balance, 960)
        self.assertIn("Insufficient funds", self.telnet(self.ysmay, "room/fixture Chandelier"))
        self.assertFalse(RoomDecoration.objects.filter(kind__name="Chandelier").exists())

        self.assertIn(
            "'units' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "room/extend many"),
        )
        told = self.telnet(self.ysmay, "room/extend 50")
        extension = Project.objects.get(kind=ProjectKind.BUILDING_EXTENSION)
        self.assertIn(f"Extension project #{extension.pk} opened (+50 units on completion).", told)
        self.assertEqual(extension.owner_persona, self.owner)

        self.assertIn("room[/here] decorate <template>", self.telnet(self.ysmay, "room/decorate"))
        self.assertIn(
            "'Nothing' not found.",
            self.telnet(self.ysmay, "room/decorate Nothing"),
        )
        told = self.telnet(self.ysmay, "room/decorate/here Gilded Hall")
        design = InteriorDesignDetails.objects.get(room=self.entry_profile)
        self.assertIn(f"'Gilded Hall' commissioned (project #{design.project_id}).", told)
        told = self.telnet(self.ysmay, "room/decorate Gilded Hall")
        self.assertTrue(
            InteriorDesignDetails.objects.filter(room=None, building=self.building).exists()
        )
        self.assertIn("'Gilded Hall' commissioned", told)

        self.assertIn("room style <style>", self.telnet(self.ysmay, "room/style"))
        self.assertIn("'Brutalist' not found.", self.telnet(self.ysmay, "room/style Brutalist"))
        self.assertIn(
            "The Lantern is now built in the Antique Imperial style.",
            self.telnet(self.ysmay, "room/style Antique Imperial"),
        )

        self.assertIn("room renovate <kind>", self.telnet(self.ysmay, "room/renovate"))
        self.assertIn(
            "The building is already of that kind.",
            self.telnet(self.ysmay, "room/renovate Townhouse"),
        )
        self.assertIn("'Palace' not found.", self.telnet(self.ysmay, "room/renovate Palace"))
        told = self.telnet(self.ysmay, "room/renovate Workshop")
        self.assertIn("'Workshop' renovation commissioned (project #", told)

    def test_a_finer_home_rests_its_owner_faster(self) -> None:
        """A home's comfort level less 5 is added to the action points its people regain each
        day and each week (#1514). A level is 8 from 2,500 points, and a fixture's amenity is
        points."""

        def rest() -> list[int]:
            targets = [ModifierTarget.objects.get(name=name) for name in AP_REGEN_TARGET_NAMES]
            return [get_modifier_total(self.ysmay.sheet_data, target) for target in targets]

        self.purse.balance = 2_000_000
        self.purse.save()
        # A thing can have the hall as its home. It rests nobody and stops no work on the hall.
        board = ObjectDBFactory(db_key="Notice Board", location=self.entry)
        board.home = self.entry
        self.assertIn("Rug placed.", self.telnet(self.ysmay, "room/fixture Rug"))
        self.assertIn("Chandelier placed.", self.telnet(self.ysmay, "room/fixture Chandelier"))
        self.assertIn("This is home now.", self.telnet(self.ysmay, "room/home"))
        self.assertEqual(rest(), [3, 3])
        self.assertIn(
            "Chandelier removed.", self.telnet(self.ysmay, "room/removefixture Chandelier")
        )
        self.assertEqual(rest(), [0, 0], "a rug alone leaves the hall at level 5")
        self.assertIn("Chandelier placed.", self.telnet(self.ysmay, "room/fixture Chandelier"))
        self.assertEqual(rest(), [3, 3])

    def test_the_condition_of_the_house(self) -> None:
        told = self.telnet(self.ysmay, "room/settle")
        self.assertIn("Condition: Excellent.", told)
        self.assertIn("Confirm to settle.", told)
        self.assertIn(
            "Nothing is owed on this building.", self.telnet(self.ysmay, "room/settle/confirm")
        )
        self.building.upkeep_arrears = 40
        self.building.save(update_fields=["upkeep_arrears"])
        self.assertIn("Arrears owed: 40 coppers.", self.telnet(self.ysmay, "room/settle"))
        self.assertIn(
            "You settle 40 coppers of back upkeep.", self.telnet(self.ysmay, "room/settle/confirm")
        )
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.balance, 960)

        self.assertIn("Refurbishing to Excellent costs", self.telnet(self.ysmay, "room/refurbish"))
        self.assertIn(
            "The building is already in excellent condition.",
            self.telnet(self.ysmay, "room/refurbish/confirm"),
        )
        self.building.condition_tier = ConditionTier.WORN
        self.building.save(update_fields=["condition_tier"])
        self.assertIn("Condition: Worn.", self.telnet(self.ysmay, "room/refurbish"))
        self.assertIn(
            "Insufficient funds: 9g 6s on hand.",
            self.telnet(self.ysmay, "room/refurbish/confirm"),
        )
        self.purse.balance = 1_000_000
        self.purse.save()
        self.assertIn(
            "restored to excellent condition.", self.telnet(self.ysmay, "room/refurbish/confirm")
        )
        self.building.refresh_from_db()
        self.assertEqual(self.building.condition_tier, ConditionTier.EXCELLENT)

        self.assertIn("A grand preparation will take", self.telnet(self.ysmay, "room/prepare"))
        told = self.telnet(self.ysmay, "room/prepare/confirm")
        preparation = Project.objects.get(kind=ProjectKind.BUILDING_PREPARATION)
        self.assertIn(
            f"The household begins the grand preparation (project #{preparation.pk}).", told
        )
        self.assertIn(
            f"A grand preparation is already underway (project #{preparation.pk}).",
            self.telnet(self.ysmay, "room/prepare/confirm"),
        )

        self.assertIn("Ultra upkeep is on.", self.telnet(self.ysmay, "room/ultraupkeep"))
        self.assertIn("Ultra upkeep: ON.", self.telnet(self.ysmay, "room/settle"))
        self.assertIn("Ultra upkeep is off.", self.telnet(self.ysmay, "room/ultraupkeep"))

        for line in ("room/settle", "room/refurbish/confirm", "room/ultraupkeep"):
            told = self.telnet(self.hobb, line)
            self.assertNotIn("Condition:", told)
            self.assertNotIn("Ultra upkeep", told)
            self.assertTrue(told.strip(), f"{line!r} answered nothing")

    def test_a_room_outside_any_building(self) -> None:
        """An owned plot that is no building: every building verb says so (tranche 20)."""
        yard = AreaFactory(name="The Yard")
        own_area(self.owner, yard)
        plot, _ = room_in_building(self, "The Plot", yard, size=self.modest)
        self.ysmay.location = plot
        for line in (
            "room/dig north=Shed",
            "room/renovate Workshop",
            "room/style Antique Imperial",
            "room/settle",
            "room/refurbish",
            "room/prepare",
            "room/ultraupkeep",
            "room/extend 10",
            "room/decorate Gilded Hall",
        ):
            self.assertIn(
                "This room isn't part of a building.", self.telnet(self.ysmay, line), line
            )
        self.assertFalse(ObjectDB.objects.filter(db_key="Shed").exists())
        told = self.web(self.ysmay, "start_building_activation")
        self.assertEqual(told.detail.message, "This room isn't part of a building.")
        self.assertFalse(Project.objects.exists())

    @tag("regression")
    def test_bringing_a_granted_house_to_life(self) -> None:
        """Regression for #5766. The house is hers from the grant, with no deed added by hand.

        Web only: nothing sends ``start_building_activation`` yet (recorded on #3657).
        """
        BuildingSizeTier.objects.get_or_create(tier=1, defaults={"name": "Hut", "space_budget": 50})
        profile = PropertyGrantProfileFactory(
            activation_target_tier=ConditionTier.RAMSHACKLE, activation_cost_floor_coppers=100
        )
        granted = grant_property_house(self.owner, profile)
        hall = granted.entry_room.objectdb
        self.ysmay.location = hall
        self.hobb.location = hall

        told = self.web(self.hobb, "start_building_activation")
        self.assertEqual(told.detail.message, "You don't own this room.")
        self.assertFalse(Project.objects.filter(kind=ProjectKind.BUILDING_ACTIVATION).exists())
        told = self.web(self.ysmay, "start_building_activation")
        project = Project.objects.get(kind=ProjectKind.BUILDING_ACTIVATION)
        self.assertEqual(
            told.detail.message,
            f"Activation commissioned (project #{project.pk}). Fund it via project/donate.",
        )
        self.assertEqual(project.building_activation_details.building_id, granted.pk)
        told = self.web(self.ysmay, "start_building_activation")
        self.assertEqual(told.detail.message, "An activation project is already underway.")
        told = self.web(self.ysmay, "start_building_activation", room_id=self.entry.pk)
        self.assertEqual(
            told.detail.message,
            "This building wasn't a property grant — there's nothing to activate.",
        )
        # A grant with no activation arc is alive the day it is granted.
        lively = grant_property_house(
            self.owner, PropertyGrantProfileFactory(activation_target_tier=None)
        )
        told = self.web(
            self.ysmay, "start_building_activation", room_id=lively.entry_room.objectdb_id
        )
        self.assertEqual(told.detail.message, "This house has already been brought to life.")

    def test_buying_a_listed_house(self) -> None:
        """Web only: nothing sends ``purchase_building`` yet (recorded on #3657)."""
        told = self.web(self.hobb, "purchase_building", listing_id=999999)
        self.assertEqual(told.detail.message, "No such building listing.")

        listing = BuildingListingFactory(price_coppers=5000)
        hobb_persona = self.hobb.sheet_data.primary_persona
        hobb_purse = get_or_create_purse(self.hobb.sheet_data)
        hobb_purse.balance = 10
        hobb_purse.save()
        told = self.web(self.hobb, "purchase_building", listing_id=listing.pk)
        self.assertIn("Insufficient funds", told.detail.message)
        self.assertTrue(BuildingListing.objects.get(pk=listing.pk).is_available)

        hobb_purse.balance = 10_000
        hobb_purse.save()
        told = self.web(self.hobb, "purchase_building", listing_id=listing.pk)
        self.assertEqual(told.detail.message, f"You purchase {listing.building} for 5000 coppers.")
        hobb_purse.refresh_from_db()
        self.assertEqual(hobb_purse.balance, 5000)
        sold = BuildingListing.objects.get(pk=listing.pk)
        self.assertFalse(sold.is_available)
        self.assertEqual(sold.sold_to_persona, hobb_persona)
        self.assertEqual(sold.building.owner_persona, hobb_persona)
        self.assertTrue(
            LocationOwnership.objects.filter(
                area=listing.building.area, holder_persona=hobb_persona, ended_at__isnull=True
            ).exists(),
            "the deed moved with the coin",
        )
        told = self.web(self.ysmay, "purchase_building", listing_id=listing.pk)
        self.assertEqual(told.detail.message, "That property has already sold.")


@tag("regression")
class TheWayIntoANewHouse(JourneyCase):
    """Regression for #5766. A new house had no deed and no exit, so its owner could not use it.

    Lantern Ward has one street, Lantern Street, and Ysmay and Hobb stand in it.
    """

    def setUp(self) -> None:
        super().setUp()
        ensure_room_size_tiers()
        ensure_building_size_tiers()
        self.ward = AreaFactory(name="Lantern Ward", level=AreaLevel.WARD)
        self.street = self.street_in(self.ward, "Lantern Street")
        self.ysmay = self.make_player("Ysmay", room=self.street)
        self.hobb = self.make_player("Hobb", room=self.street)
        self.cottage = PropertyGrantProfileFactory(
            building_kind=BuildingKindFactory(name="Cottage"), ward_area=self.ward
        )

    def street_in(self, area: Area, name: str) -> ObjectDB:
        """An outdoor room of ``area``, live in the world."""
        room = self.make_room(name)
        RoomProfile.objects.update_or_create(
            objectdb=room, defaults={"area": area, "is_outdoor": True}
        )
        return room

    def house_for(self, character: ObjectDB) -> Building:
        return grant_property_house(character.sheet_data.primary_persona, self.cottage)

    def hall_of(self, building: Building) -> ObjectDB:
        return building.entry_room.objectdb

    def staff_member(self) -> ObjectDB:
        marrow = self.make_player("Marrow", room=self.make_room("The Map Room"))
        staff(self, marrow)
        return marrow

    def test_she_walks_in_from_the_street_builds_and_walks_out(self) -> None:
        """Regression for #5766. A granted house had no exit from its ward."""
        hall = self.hall_of(self.house_for(self.ysmay))
        self.telnet(self.ysmay, "cottage")
        self.assertEqual(self.ysmay.location, hall)
        self.assertIn("Kitchen dug.", self.telnet(self.ysmay, "room/dig north=Kitchen"))
        self.assertEqual(exits_named(hall), ["north", "out"])
        # The house is open to a caller, who still may not build in it.
        self.telnet(self.hobb, "cottage")
        self.assertEqual(self.hobb.location, hall)
        self.assertIn("You don't own this room.", self.telnet(self.hobb, "room/dig east=Nook"))
        self.telnet(self.ysmay, "out")
        self.assertEqual(self.ysmay.location, self.street)

    def test_the_name_of_a_granted_house_does_not_say_whose_it_is(self) -> None:
        """Regression for #5766. ``where`` printed "grant for Ysmay" beside whoever stood there."""
        house = self.house_for(self.ysmay)
        self.telnet(self.hobb, "cottage")
        self.assertEqual(self.hobb.location, self.hall_of(house))

        online = [Mock(puppet=self.hobb)]
        with patch("evennia.SESSION_HANDLER.get_sessions", return_value=online):
            told = strip_ansi(self.telnet(self.hobb, "where"))

        self.assertIn("Entry Hall: Hobb", told)
        self.assertIn("Cottage at Lantern Ward", told)
        self.assertNotIn("grant for", told)

    def test_two_houses_on_one_street_have_different_names(self) -> None:
        """Regression for #5766. Each house of a ward has an exit of its own name."""
        hers = self.hall_of(self.house_for(self.ysmay))
        his = self.hall_of(self.house_for(self.hobb))
        self.assertEqual(exits_named(self.street), ["Cottage", "Cottage 2"])
        self.telnet(self.ysmay, "cottage")
        self.assertEqual(self.ysmay.location, hers)
        self.telnet(self.hobb, "cottage 2")
        self.assertEqual(self.hobb.location, his)

    def villa_on_a_permit(self) -> Building:
        """Ysmay uses a permit in Lantern Ward, pays the project, and the villa is finished."""
        kind = BuildingKindFactory(name="Villa")
        self.ward.allowed_building_kinds.add(kind)
        permit = BuildingPermitDetailsFactory(
            building_kind=kind, item_instance__holder_character_sheet=self.ysmay.sheet_data
        )
        permit.approved_wards.add(self.ward)
        told = self.web(
            self.ysmay,
            "activate_permit",
            target=permit.item_instance,
            target_size=1,
            target_grandeur=1,
        )
        self.assertTrue(told.detail.success, told.detail.message)
        project = Project.objects.get(kind=ProjectKind.BUILDING_CONSTRUCTION)
        coppers = project.threshold_target * 100
        purse = get_or_create_purse(self.ysmay.sheet_data)
        purse.balance = coppers
        purse.save()
        self.telnet(self.ysmay, f"project/donate {project.pk}={coppers}")
        ensure_canonical_check_outcome("Success")
        ensure_canonical_check_outcome("Failure")
        scan_active_projects()
        return Building.objects.get(source_project=project)

    def test_a_house_built_on_a_permit_is_hers_and_opens_on_the_street(self) -> None:
        """Regression for #5766. A finished construction project left no deed and no exit."""
        villa = self.villa_on_a_permit()
        self.assertEqual(villa.owner_persona, self.ysmay.sheet_data.primary_persona)
        self.telnet(self.ysmay, "villa")
        self.assertEqual(self.ysmay.location, self.hall_of(villa))
        self.assertIn("Kitchen dug.", self.telnet(self.ysmay, "room/dig north=Kitchen"))
        self.telnet(self.ysmay, "out")
        self.assertEqual(self.ysmay.location, self.street)

    def test_a_house_built_on_a_permit_pays_its_upkeep_from_her_purse(self) -> None:
        """Regression for #5766. With no owner named, the villa's upkeep had no purse to pay it.

        The server's own scheduler charges the week: 120 coppers of upkeep out of 500.
        """
        villa = self.villa_on_a_permit()
        apply_project_completion(
            villa,
            ProjectTemplate.objects.create(name="Marble Foyer", weekly_upkeep_cost=120),
        )
        purse = get_or_create_purse(self.ysmay.sheet_data)
        purse.balance = 500
        purse.save()
        clear_registry()
        self.addCleanup(clear_registry)
        register_all_tasks()
        for task in get_registered_tasks():
            ScheduledTaskRecord.objects.create(
                task_key=task.task_key,
                enabled=task.task_key == WEEKLY_UPKEEP_TASK,
                last_run_at=timezone.now() - timedelta(days=8),
            )
        self.assertEqual(run_due_tasks(), [WEEKLY_UPKEEP_TASK])
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 380)
        self.assertEqual(run_due_tasks(), [], "one week is charged once")
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 380)
        villa.refresh_from_db()
        self.assertEqual(villa.upkeep_arrears, 0)

    def test_a_bought_house_opens_on_the_street(self) -> None:
        """Regression for #5766. A house bought for coin had no exit from its ward either."""
        listing = BuildingListingFactory(
            price_coppers=500,
            building__area=AreaFactory(
                name="The Corner House", level=AreaLevel.BUILDING, parent=self.ward
            ),
            building__kind=BuildingKindFactory(name="Townhouse"),
        )
        hall, profile = room_in_building(
            self, "Entry Hall", listing.building.area, size=RoomSizeTier.objects.get(name="Modest")
        )
        listing.building.entry_room = profile
        listing.building.save()
        purse = get_or_create_purse(self.ysmay.sheet_data)
        purse.balance = 500
        purse.save()
        told = self.web(self.ysmay, "purchase_building", listing_id=listing.pk)
        self.assertTrue(told.detail.success, told.detail.message)
        self.telnet(self.ysmay, "townhouse")
        self.assertEqual(self.ysmay.location, hall)

    def test_a_house_waits_for_its_ward_to_get_a_street(self) -> None:
        """Regression for #5766. Staff publish the ward's first street and the house opens on it."""
        bare = AreaFactory(name="Bare Ward", level=AreaLevel.WARD)
        self.cottage.ward_area = bare
        self.cottage.save()
        hall = self.hall_of(self.house_for(self.ysmay))
        self.assertEqual(exits_named(hall), [])

        lane = self.street_in(bare, "Bare Lane")
        RoomProfile.objects.filter(objectdb=lane).update_with_reason(
            reason="the canvas digs a room unpublished", origin=GridOrigin.AUTHORED
        )
        profile = RoomProfile.objects.get(objectdb=lane)
        profile.published_at = None
        profile.is_outdoor = False
        profile.save()
        marrow = self.staff_member()
        told = self.web(marrow, "staff_publish_room", room_id=lane.pk)
        self.assertTrue(told.detail.success, told.detail.message)
        self.assertEqual(exits_named(lane), [], "an indoor room is no street")
        told = self.web(marrow, "staff_edit_room", room_id=lane.pk, is_outdoor=True)
        self.assertTrue(told.detail.success, told.detail.message)
        self.web(marrow, "staff_publish_room", room_id=lane.pk)
        self.assertEqual(exits_named(lane), ["Cottage"], "publishing again adds no second exit")
        self.ysmay.location = lane
        self.telnet(self.ysmay, "cottage")
        self.assertEqual(self.ysmay.location, hall)

    def test_she_cannot_cut_her_house_off_from_the_street(self) -> None:
        """Regression for #5766. The one way in cannot be removed from inside the house."""
        hall = self.hall_of(self.house_for(self.ysmay))
        self.ysmay.location = hall
        self.assertIn(
            "Removing that exit would cut off: Entry Hall.",
            self.telnet(self.ysmay, "room/removeexit out"),
        )
        self.assertEqual(exits_named(hall), ["out"])
        self.assertEqual(exits_named(self.street), ["Cottage"])

    def test_she_cannot_drop_the_room_the_street_leads_to(self) -> None:
        """Regression for #5766. Dropping a porch that staff linked to the street cut her off."""
        hall = self.hall_of(self.house_for(self.ysmay))
        self.ysmay.location = hall
        self.telnet(self.ysmay, "room/dig south=Porch")
        porch = ObjectDB.objects.get(db_key="Porch")
        marrow = self.staff_member()
        self.hobb.location = marrow.location
        told = self.web(marrow, "staff_unlink_rooms", exit_id=exit_named(self.street, "Cottage").pk)
        self.assertTrue(told.detail.success, told.detail.message)
        self.web(
            marrow,
            "staff_link_rooms",
            room_a_id=self.street.pk,
            room_b_id=porch.pk,
            name_ab="Porch",
            name_ba="out",
        )
        self.telnet(self.ysmay, "south")
        self.assertIn(
            "Removing this room would cut off: Entry Hall.",
            self.telnet(self.ysmay, "room/drop/confirm"),
        )
        self.assertEqual(self.ysmay.location, porch)

    def test_a_caller_shown_out_stands_in_the_street(self) -> None:
        """Regression for #5766. "north" sorts before "out", so he was shown into her kitchen."""
        hall = self.hall_of(self.house_for(self.ysmay))
        self.ysmay.location = hall
        self.hobb.location = hall
        self.telnet(self.ysmay, "room/dig north=Kitchen")
        self.telnet(self.ysmay, "expel Hobb")
        self.assertEqual(self.hobb.location, self.street)

    def test_a_house_follows_the_streets_staff_move_and_remove(self) -> None:
        """Regression for #5766. A house lost its way in with its street, or never got one."""
        hall = self.hall_of(self.house_for(self.ysmay))
        lane = self.street_in(self.ward, "Lamp Lane")
        marrow = self.staff_member()
        for character in (self.ysmay, self.hobb):
            character.location = marrow.location
        told = self.web(marrow, "staff_remove_room", room_id=self.street.pk)
        self.assertTrue(told.detail.success, told.detail.message)
        self.assertEqual(exits_named(lane), ["Cottage"])
        self.assertEqual(exits_named(hall), ["out"])

        # A house of a bare ward opens when a street is moved in, or an area that has one.
        for name, moves_an_area in (("Ash Ward", False), ("Birch Ward", True)):
            ward = AreaFactory(name=name, level=AreaLevel.WARD, origin=GridOrigin.AUTHORED)
            self.cottage.ward_area = ward
            self.cottage.save()
            waiting = self.hall_of(self.house_for(self.hobb))
            self.assertEqual(exits_named(waiting), [])
            row = AreaFactory(name=f"{name} Row", level=AreaLevel.NEIGHBORHOOD)
            road = self.street_in(row, f"{name} Road")
            if moves_an_area:
                told = self.web(marrow, "edit_area", area_id=row.pk, parent_id=ward.pk)
            else:
                told = self.web(marrow, "staff_move_room", room_id=road.pk, area_id=ward.pk)
            self.assertTrue(told.detail.success, told.detail.message)
            self.assertEqual(exits_named(waiting), ["out"], name)

    def test_a_building_nobody_owns_stays_shut(self) -> None:
        """Regression for #5766. Publishing a street opens owned houses only."""
        area = AreaFactory(name="The Shell", level=AreaLevel.BUILDING, parent=self.ward)
        building = BuildingFactory(area=area)
        shell, profile = room_in_building(
            self, "Shell Hall", area, size=RoomSizeTier.objects.get(name="Modest")
        )
        building.entry_room = profile
        building.save()
        self.web(self.staff_member(), "staff_publish_room", room_id=self.street.pk)
        self.assertEqual(exits_named(shell), [])
