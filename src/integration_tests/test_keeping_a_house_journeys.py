"""Journeys through a house and its doors (#3657, tranche 13): ``lock``, ``unlock``,
``pick``, ``break``, ``desc``, ``@set``, ``@name``, ``@sethome``, ``portal`` and
``functionary``.

Hobb holds the Lantern; Ysmay comes and goes; Marrow is staff. Each journey types
what a person types through the command handler and asserts what they were told
and what the rows hold.
"""

from __future__ import annotations

from django.test import tag
from django.urls import reverse
from evennia.utils.ansi import strip_ansi
from evennia.utils.create import create_object

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import ExitProfile, ObjectDisplayData
from evennia_extensions.services.exits import is_locked
from flows.factories import SceneDataManagerFactory
from integration_tests.harness import JourneyCase
from typeclasses.companions import CompanionObject
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.services import _room_display_name
from world.buildings.constants import ConditionTier
from world.buildings.factories import BuildingFactory
from world.buildings.upkeep_services import set_condition_tier
from world.character_sheets.models import ProfileTextVersion
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.test_helpers import seed_damage_levels
from world.companions.factories import CompanionFactory
from world.currency.services import get_or_create_purse
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.services.materialize import materialize_item_game_object_in_room
from world.locations.constants import LocationRole
from world.locations.factories import LocationOwnershipFactory, LocationTenancyFactory
from world.locations.models import LocationTenancy
from world.magic.factories import (
    CharacterTechniqueFactory,
    PortalAnchorFactory,
    PortalAnchorKindFactory,
    TechniqueFactory,
)
from world.magic.models import PortalAnchor
from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory
from world.mechanics.models import ObjectDamage, ObjectProperty, PropertyDurability
from world.npc_services.factories import NPCRoleFactory
from world.npc_services.functionaries import functionaries_in_room
from world.npc_services.models import Functionary
from world.room_features.models import ExitBarsDetails
from world.seeds.checks import seed_check_resolution_tables
from world.societies.models import LegendEntry
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckOutcomeFactory,
    StatTraitFactory,
)
from world.vitals.models import CharacterVitals


def staff(case: JourneyCase, character) -> None:
    account = case.account_of(character)
    account.is_staff = True
    account.save(update_fields=["is_staff"])
    account.permissions.add("Admin")


def exit_between(name: str, room, destination):
    """An exit of the game's own typeclass from ``room`` to ``destination``."""
    exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
    exit_obj.location = room
    exit_obj.destination = destination
    exit_obj.save()
    return exit_obj


def description_of(obj) -> str:
    """The description ``look`` shows for ``obj``."""
    return SceneDataManagerFactory().initialize_state_for_object(obj).description


class _TheLanternsGate(JourneyCase):
    """The Lantern, a building in excellent condition, its gate to the yard, Hobb its tenant
    and Ysmay with a strong arm; the gate is an oak, level-1 durable thing."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()  # the outcome tiers a blow with no roll lands as
        seed_damage_levels()  # the placeholder level tables a blow's damage is read from
        self.lantern = self.make_room("The Lantern")
        self.yard = self.make_room("The Yard")
        area = AreaFactory(level=AreaLevel.BUILDING)
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.profile.area = area
        self.profile.save(update_fields=["area"])
        self.building = BuildingFactory(area=area, condition_tier=ConditionTier.EXCELLENT)
        # The room behind the gate is the one let: a lock guards it, not the Lantern (#5829).
        yard_profile = RoomProfileFactory(objectdb=self.yard)
        yard_profile.area = area
        yard_profile.save(update_fields=["area"])
        self.gate = exit_between("gate", self.lantern, self.yard)
        exit_between("back", self.yard, self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        LocationTenancyFactory(
            room_profile=yard_profile,
            tenant_persona=self.hobb.sheet_data.primary_persona,
            kind=LocationRole.TENANT,
        )
        self.watch(self.hobb)
        # A blow at a gate is damage against it: a strike skill and a strong arm for Ysmay,
        # and the gate a level-1 durable thing.
        strength = StatTraitFactory(name="strength")
        CheckTypeTraitFactory(
            check_type=CheckTypeFactory(name="Unarmed Attack"), trait=strength, weight=1
        )
        CharacterTraitValueFactory(character=self.ysmay.sheet_data, trait=strength, value=20)
        CharacterVitals.objects.create(
            character_sheet=self.ysmay.sheet_data, health=100, max_health=100, base_max_health=100
        )
        durable = PropertyFactory(name="Oak")
        PropertyDurability.objects.create(property=durable)
        ObjectPropertyFactory(object=self.gate, property=durable, value=1)
        # Nothing is unbreakable: a thing with no durable property is tough by this row.
        PropertyDurability.objects.create(
            property=PropertyFactory(name=DEFAULT_DURABILITY_PROPERTY_NAME), default_level=1
        )

    def break_through(
        self, line: str = "door break gate", limit: int = 80, name: str = "gate"
    ) -> int:
        """Ysmay strikes until something gives; how many strikes it took. Each blow before
        the last is told she battered the gate and it held."""
        for strike in range(1, limit + 1):
            told = self.telnet(self.ysmay, line)
            if f"You break through {name}!" in told:
                return strike
            self.assertIn(f"You batter {name} and it holds.", told)
        self.fail(f"nothing gave in {limit} strikes")
        return limit


class LockingTheDoor(_TheLanternsGate):
    """Hobb, a tenant of the Lantern, locks its gate; Ysmay finds her own way through:
    the "lock_exit", "unlock_exit", "pick_lock" and "break_exit" actions, typed. The
    Lantern is a building in excellent condition, and every break wears it."""

    def test_a_tenant_locks_the_gate_and_a_guest_is_kept_out(self) -> None:
        self.assertIn("You don't have standing in that room.", self.telnet(self.ysmay, "lock gate"))
        self.assertFalse(is_locked(self.gate))
        self.assertIn("You lock gate.", self.telnet(self.hobb, "lock gate"))
        self.assertTrue(is_locked(self.gate))

        self.assertIn("You cannot go that way.", self.telnet(self.ysmay, "gate"))
        self.assertEqual(self.ysmay.location, self.lantern)
        self.telnet(self.hobb, "gate")
        self.assertEqual(self.hobb.location, self.yard)
        self.telnet(self.hobb, "back")
        self.assertEqual(self.hobb.location, self.lantern)

        self.assertIn(
            "You don't have standing in that room.", self.telnet(self.ysmay, "unlock gate")
        )
        self.assertIn("You unlock gate.", self.telnet(self.hobb, "unlock gate"))
        self.assertFalse(is_locked(self.gate))
        self.telnet(self.ysmay, "gate")
        self.assertEqual(self.ysmay.location, self.yard)

        # An absent exit is the shared not-found line, with the structured frame.
        box = self.mailbox(self.hobb)
        first_frame = len(box.calls)
        self.assertIn("'nowhere' not found.", self.telnet(self.hobb, "lock nowhere"))
        self.assertEqual(
            box.calls[first_frame:],
            [
                ((("'nowhere' not found.", {"type": "error"}),), {}),
                (
                    (None,),
                    {
                        "command_error": {
                            "error": "'nowhere' not found.",
                            "command": "lock nowhere",
                        }
                    },
                ),
            ],
        )
        # A line with no exit reads back the line it is typed as.
        for line, reply in (
            ("lock", "lock <exit>"),
            ("unlock", "unlock <exit>"),
            ("door pick", "door pick <exit>"),
            ("door break", "door break <exit>"),
        ):
            self.assertIn(reply, self.telnet(self.hobb, line), line)

    def test_an_intruder_picks_or_breaks_a_locked_gate(self) -> None:
        not_locked = "That is not a valid target. The gate is not locked."
        self.assertIn(not_locked, self.telnet(self.ysmay, "door pick gate"))
        self.assertIn(not_locked, self.telnet(self.ysmay, "door break gate"))
        self.telnet(self.hobb, "lock gate")

        # Lockpicking is a check staff author; without it the attempt is refused.
        self.assertIn(
            "Lockpicking isn't available right now.", self.telnet(self.ysmay, "door pick gate")
        )
        self.assertTrue(is_locked(self.gate))
        CheckTypeFactory(name="Lockpicking")
        told = self.telnet(self.ysmay, "door pick gate")
        self.assertTrue(
            "You pick the lock on gate." in told or "You fail to pick the lock on gate." in told,
            told,
        )
        picked = not is_locked(self.gate)
        self.assertEqual("You pick the lock on gate." in told, picked)
        if picked:
            self.assertTold(self.hobb, "Ysmay picks the lock on gate.")
        else:
            self.assertTold(self.hobb, "Ysmay fumbles with the lock on gate.")
        self.assertTrue(LegendEntry.objects.filter(title="Lockpicking at gate").exists())

        # The same roll forced each way: a fumble leaves the gate locked, a pick opens it.
        if picked:
            self.telnet(self.hobb, "lock gate")
        with force_check_outcome(CheckOutcomeFactory(name="Fumbled", success_level=-1)) as roll:
            told = self.telnet(self.ysmay, "door pick gate")
        self.assertEqual(roll.check_type.name, "Lockpicking")
        self.assertIn("You fail to pick the lock on gate.", told)
        self.assertTrue(is_locked(self.gate))
        self.assertTold(self.hobb, "Ysmay fumbles with the lock on gate.")
        with force_check_outcome(CheckOutcomeFactory(name="Picked", success_level=1)):
            told = self.telnet(self.ysmay, "door pick gate")
        self.assertIn("You pick the lock on gate.", told)
        self.assertFalse(is_locked(self.gate))
        self.assertTold(self.hobb, "Ysmay picks the lock on gate.")
        self.assertEqual(LegendEntry.objects.filter(title="Lockpicking at gate").count(), 3)

        self.telnet(self.hobb, "lock gate")
        strikes = self.break_through()
        self.assertFalse(is_locked(self.gate))
        if strikes > 1:
            self.assertTold(self.hobb, "Ysmay batters gate and it holds.")
        self.assertTold(
            self.hobb, "Ysmay breaks through gate! A loud crack echoes through the area."
        )
        self.assertTrue(LegendEntry.objects.filter(title="Break-in at gate").exists())
        self.telnet(self.ysmay, "gate")
        self.assertEqual(self.ysmay.location, self.yard)
        # The break wore the house: one tier, from excellent to good.
        self.building.refresh_from_db()
        self.assertEqual(self.building.condition_tier, ConditionTier.GOOD)

    def test_bars_hold_a_guest_until_they_are_broken_down(self) -> None:
        bars = ExitBarsDetails.objects.create(
            exit_profile=ExitProfile.get_or_create_for_exit(self.gate), level=3
        )
        exit_between("side door", self.lantern, self.yard)

        # Unlocked but barred: a guest is held at the gate and not at the side door; the
        # tenant passes; a lock pick finds nothing to pick.
        self.assertFalse(is_locked(self.gate))
        self.assertIn("You cannot go that way.", self.telnet(self.ysmay, "gate"))
        self.assertEqual(self.ysmay.location, self.lantern)
        self.telnet(self.ysmay, "side door")
        self.assertEqual(self.ysmay.location, self.yard)
        self.telnet(self.ysmay, "back")
        self.telnet(self.hobb, "gate")
        self.assertEqual(self.hobb.location, self.yard)
        self.telnet(self.hobb, "back")
        self.assertIn(
            "That is not a valid target. The gate is not locked.",
            self.telnet(self.ysmay, "door pick gate"),
        )

        # Locked and barred: a pick clears the lock alone, and the bars still hold her.
        self.telnet(self.hobb, "lock gate")
        CheckTypeFactory(name="Lockpicking")
        with force_check_outcome(CheckOutcomeFactory(name="Picked", success_level=1)):
            self.assertIn("You pick the lock on gate.", self.telnet(self.ysmay, "door pick gate"))
        self.assertFalse(is_locked(self.gate))
        self.assertIn("You cannot go that way.", self.telnet(self.ysmay, "gate"))
        self.assertEqual(self.ysmay.location, self.lantern)
        bars.refresh_from_db()
        self.assertEqual((bars.level, bars.dissolved_at), (3, None))

        # A strike is damage against the bars: the first leaves them standing and the lock
        # shut, with the damage it did on the exit. The blow that empties the pool dissolves
        # the bars, wears the house a tier and makes a deed; the gate behind stays locked.
        self.telnet(self.hobb, "lock gate")
        self.assertIn("You batter gate and it holds.", self.telnet(self.ysmay, "door break gate"))
        bars.refresh_from_db()
        self.assertEqual((bars.level, bars.dissolved_at), (3, None))
        self.assertGreater(ObjectDamage.objects.get(objectdb=self.gate).damage_taken, 0)
        self.assertTrue(is_locked(self.gate))
        self.assertEqual(LegendEntry.objects.filter(title="Break-in at gate").count(), 0)
        self.break_through()
        bars.refresh_from_db()
        self.assertIsNotNone(bars.dissolved_at)
        self.assertEqual(ObjectDamage.objects.get(objectdb=self.gate).damage_taken, 0)
        self.assertTrue(is_locked(self.gate))
        self.building.refresh_from_db()
        self.assertEqual(self.building.condition_tier, ConditionTier.GOOD)
        self.assertIn("You cannot go that way.", self.telnet(self.ysmay, "gate"))

        # The next strikes work on the door behind, and breaking its lock lets her through.
        self.break_through()
        self.assertFalse(is_locked(self.gate))
        self.building.refresh_from_db()
        self.assertEqual(self.building.condition_tier, ConditionTier.FINE)
        self.telnet(self.ysmay, "gate")
        self.assertEqual(self.ysmay.location, self.yard)
        self.telnet(self.ysmay, "back")
        self.assertIn(
            "That is not a valid target. The gate is not locked.",
            self.telnet(self.ysmay, "door break gate"),
        )
        self.assertEqual(LegendEntry.objects.filter(title="Break-in at gate").count(), 2)

        # A decayed house can fall no further.
        set_condition_tier(self.building, ConditionTier.DECAYED)
        self.telnet(self.hobb, "lock gate")
        self.break_through()
        self.building.refresh_from_db()
        self.assertEqual(self.building.condition_tier, ConditionTier.DECAYED)

    def test_a_gate_with_nothing_durable_about_it_breaks_by_the_default_toughness(self) -> None:
        plain = exit_between("postern", self.lantern, self.yard)
        self.telnet(self.hobb, "lock postern")

        self.break_through("door break postern", name="postern")

        self.assertFalse(is_locked(plain))


class DescribingTheHouse(JourneyCase):
    """Marrow, staff, writes what the Lantern and the things in it look like."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.marrow = self.make_player("Marrow", room=self.lantern)
        staff(self, self.marrow)
        self.rock = ObjectDBFactory(db_key="rock", location=self.lantern)

    def test_a_description_is_what_look_shows(self) -> None:
        self.assertIn(
            "The description was set on The Lantern.",
            self.telnet(self.marrow, "desc A grey hall with no windows."),
        )
        self.assertEqual(description_of(self.lantern), "A grey hall with no windows.")
        self.assertIsNone(self.lantern.attributes.get("desc"))  # noqa: EVENNIA_DESC proves the retired Attribute stays unwritten
        self.assertIn("A grey hall with no windows.", self.telnet(self.ysmay, "look"))

        self.assertIn(
            "The description was set on rock.",
            self.telnet(self.marrow, "desc rock = A rock worn smooth by the river."),
        )
        self.assertIn("A rock worn smooth by the river.", self.telnet(self.ysmay, "look rock"))
        self.telnet(self.marrow, "desc rock = First line.%rSecond line.")
        self.assertEqual(description_of(self.rock), "First line.\nSecond line.")

        # A character's description is her sheet's, with the history kept.
        self.ysmay.sheet_data.additional_desc = "Tall, with ink-stained fingers."
        self.ysmay.sheet_data.save(update_fields=["additional_desc"])
        self.telnet(self.marrow, "desc Ysmay = Tall, with a scar through one brow.")
        self.ysmay.sheet_data.refresh_from_db()
        self.assertEqual(
            self.ysmay.sheet_data.additional_desc, "Tall, with a scar through one brow."
        )
        versions = ProfileTextVersion.objects.filter(
            profile=self.ysmay.sheet_data.true_profile
        ).order_by("pk")
        self.assertEqual(
            [version.text for version in versions],
            ["Tall, with ink-stained fingers.", "Tall, with a scar through one brow."],
        )
        self.assertEqual(versions.last().edited_by, self.account_of(self.marrow))

        # An item's description is its instance's.
        template = ItemTemplateFactory(name="Desc cup", description="A dented copper cup.")
        instance = ItemInstanceFactory(template=template)
        cup = materialize_item_game_object_in_room(instance, self.lantern)
        self.telnet(self.marrow, "desc Desc cup = A copper cup engraved%rwith a heron.")
        instance.refresh_from_db()
        self.assertEqual(instance.custom_description, "A copper cup engraved\nwith a heron.")
        self.assertEqual(description_of(cup), "A copper cup engraved\nwith a heron.")

        # A player has no builder verbs at all: the lock keeps the command itself away.
        self.assertIn(
            "Command 'desc rock = Mine now.' is not available.",
            self.telnet(self.ysmay, "desc rock = Mine now."),
        )
        self.assertEqual(description_of(self.rock), "First line.\nSecond line.")
        self.assertIn("Usage: desc [<obj> =] <description>", self.telnet(self.marrow, "desc"))
        # Evennia's own setdesc (any player, their own character) is gone with it.
        self.assertIn(
            "Command 'setdesc Mine.' is not available.", self.telnet(self.ysmay, "setdesc Mine.")
        )
        self.assertIn(
            "Command 'setdesc Mine.' is not available.", self.telnet(self.marrow, "setdesc Mine.")
        )

    def test_the_line_editor_edits_what_look_shows(self) -> None:
        self.telnet(self.marrow, "desc rock = A river rock.")
        told = self.telnet(self.marrow, "desc/edit rock")
        self.assertIn("Line Editor [desc]", told)
        self.telnet(self.marrow, "A split rock.")
        self.assertIn("Saved.", self.telnet(self.marrow, ":wq"))
        self.assertEqual(description_of(self.rock), "A river rock.\nA split rock.")
        self.assertIsNone(self.rock.attributes.get("desc"))  # noqa: EVENNIA_DESC proves the retired Attribute stays unwritten

        told = self.telnet(self.marrow, "@set/edit rock/desc")
        self.assertIn("Line Editor [desc]", told)
        self.assertIn("A split rock.", self.telnet(self.marrow, ":"))
        self.telnet(self.marrow, ":q")
        self.assertEqual(description_of(self.rock), "A river rock.\nA split rock.")

    def test_set_desc_is_the_same_description(self) -> None:
        self.assertIn(
            "Set the description of rock.",
            self.telnet(self.marrow, "@set rock/desc = A river rock."),
        )
        self.assertEqual(description_of(self.rock), "A river rock.")
        self.assertIsNone(self.rock.attributes.get("desc"))  # noqa: EVENNIA_DESC proves the retired Attribute stays unwritten
        self.assertIn(
            "Description of rock: A river rock.", self.telnet(self.marrow, "@set rock/desc")
        )
        self.telnet(self.marrow, '@set rock/desc = "Mine," it says.')
        self.assertEqual(description_of(self.rock), '"Mine," it says.')
        self.assertIn(
            "Set desc on its own: set <obj>/desc = <text>",
            self.telnet(self.marrow, '@set rock/desc/weight = "Hi"'),
        )
        self.assertIsNone(self.rock.attributes.get("weight"))
        self.telnet(self.marrow, "@set rock/weight = 12")
        self.assertEqual(self.rock.attributes.get("weight"), 12)
        self.assertIn(
            "Cleared the description of rock.", self.telnet(self.marrow, "@set rock/desc =")
        )
        self.assertEqual(ObjectDisplayData.objects.get(object=self.rock).permanent_description, "")
        self.telnet(self.marrow, "@set Ysmay/desc = Grey-eyed.")
        self.ysmay.sheet_data.refresh_from_db()
        self.assertEqual(self.ysmay.sheet_data.additional_desc, "Grey-eyed.")
        self.assertIn(
            "Command '@set rock/desc = Mine' is not available.",
            self.telnet(self.ysmay, "@set rock/desc = Mine"),
        )
        self.assertEqual(ObjectDisplayData.objects.get(object=self.rock).permanent_description, "")

    def test_a_name_reaches_everywhere_it_shows(self) -> None:
        ObjectDisplayData.objects.update_or_create(object=self.lantern, defaults={"longname": ""})
        self.assertIn(
            "Object's name changed to 'Lantern Hall'.",
            self.telnet(self.marrow, "@name here = Lantern Hall"),
        )
        self.lantern.refresh_from_db()
        self.assertEqual(self.lantern.db_key, "Lantern Hall")
        self.assertEqual(
            ObjectDisplayData.objects.get(object=self.lantern).longname, "Lantern Hall"
        )
        self.assertEqual(_room_display_name(self.lantern), "Lantern Hall")

        self.telnet(self.marrow, "@name Ysmay = Ysolde")
        self.ysmay.sheet_data.primary_persona.refresh_from_db()
        self.assertEqual(self.ysmay.key, "Ysolde")
        self.assertEqual(self.ysmay.sheet_data.primary_persona.name, "Ysolde")

        template = ItemTemplateFactory(name="Plain cup")
        instance = ItemInstanceFactory(template=template)
        cup = materialize_item_game_object_in_room(instance, self.lantern)
        self.telnet(self.marrow, "@name Plain cup = Heron cup")
        instance.refresh_from_db()
        self.assertEqual(instance.custom_name, "Heron cup")
        self.assertEqual(cup.key, "Heron cup")

        companion = CompanionFactory(owner=self.ysmay.sheet_data, name="Old Hound")
        hound = create_object(CompanionObject, key="Old Hound", location=self.lantern)
        companion.objectdb = hound
        companion.save(update_fields=["objectdb"])
        self.telnet(self.marrow, "@name Old Hound = Ember")
        companion.refresh_from_db()
        self.assertEqual(companion.name, "Ember")
        self.assertEqual(hound.key, "Ember")

        ObjectDisplayData.objects.update_or_create(
            object=self.rock, defaults={"longname": "A stock rock"}
        )
        self.assertIn(
            "Object's name changed to 'Riverstone' (stone).",
            self.telnet(self.marrow, "@name rock = Riverstone;stone"),
        )
        self.assertEqual(self.rock.key, "Riverstone")
        self.assertEqual(ObjectDisplayData.objects.get(object=self.rock).longname, "Riverstone")
        self.assertIn("stone", self.rock.aliases.all())

        self.assertIn(
            "Command '@name Riverstone = Mine' is not available.",
            self.telnet(self.ysmay, "@name Riverstone = Mine"),
        )
        self.assertEqual(self.rock.key, "Riverstone")
        self.assertIn(
            "Usage: name <obj> = <newname>[;alias;alias;...]", self.telnet(self.marrow, "@name")
        )
        # Evennia's @spawn and @copy, which made objects Arx does not read, are gone.
        self.assertIn(
            "Command '@spawn rock' is not available.", self.telnet(self.marrow, "@spawn rock")
        )
        self.assertIn(
            "Command '@copy rock' is not available.", self.telnet(self.marrow, "@copy rock")
        )

    def test_a_home_needs_standing(self) -> None:
        told = self.telnet(self.marrow, "@sethome Ysmay = here")
        self.assertIn("Ysmay's home was not changed: ", told)
        self.assertFalse(
            LocationTenancy.objects.filter(
                tenant_persona=self.ysmay.sheet_data.primary_persona
            ).exists()
        )
        LocationTenancyFactory(
            room_profile=self.profile,
            tenant_persona=self.ysmay.sheet_data.primary_persona,
            kind=LocationRole.TENANT,
        )
        self.assertIn(
            "Ysmay's home is now The Lantern, as Ysmay.",
            self.telnet(self.marrow, "@sethome Ysmay = here"),
        )
        self.ysmay.sheet_data.refresh_from_db()
        self.assertEqual(self.ysmay.home, self.lantern)
        self.assertEqual(self.ysmay.sheet_data.current_residence, self.profile)
        self.assertTrue(
            LocationTenancy.objects.get(
                tenant_persona=self.ysmay.sheet_data.primary_persona
            ).is_primary_home
        )
        self.telnet(self.marrow, "@sethome rock = here")
        self.assertEqual(self.rock.home, self.lantern)


class OpeningAPortal(JourneyCase):
    """Ysmay furnishes the Lantern with portal anchors; only its owner may clear them."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.persona = self.ysmay.sheet_data.primary_persona
        LocationTenancyFactory(
            room_profile=self.profile, tenant_persona=self.persona, kind=LocationRole.TENANT
        )
        self.purse = get_or_create_purse(self.ysmay.sheet_data)
        self.purse.balance = 10_000
        self.purse.save()
        self.mirror = PortalAnchorKindFactory(name="Mirror")
        self.well = PortalAnchorKindFactory(name="Well")
        self.door = PortalAnchorKindFactory(name="Door")

    def anchors(self) -> list[PortalAnchor]:
        return list(PortalAnchor.objects.active().filter(room_profile=self.profile).order_by("pk"))

    def test_anchors_are_installed_and_dissolved(self) -> None:
        usage = self.telnet(self.ysmay, "portal")
        self.assertIn("portal install <kind>=<name>", usage)
        self.assertIn("portal dissolve <anchor>", usage)
        self.assertIn(
            "portal install <kind>=<name>", self.telnet(self.ysmay, "portal/install Mirror")
        )
        self.assertIn(
            "'Looking-glass' not found.",
            self.telnet(self.ysmay, "portal/install Looking-glass=a glass"),
        )
        self.assertIn(
            "You don't have standing to install a portal anchor here.",
            self.telnet(self.hobb, "portal/install Mirror=a tall silvered mirror"),
        )
        self.assertEqual(self.anchors(), [])

        self.assertIn(
            "You install a tall silvered mirror here.",
            self.telnet(self.ysmay, "portal/install Mirror=a tall silvered mirror"),
        )
        (mirror,) = self.anchors()
        self.assertEqual(
            (mirror.kind_id, mirror.installed_by_id), (self.mirror.pk, self.persona.pk)
        )
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.balance, 5_000)
        self.assertIn(
            "An anchor of that kind is already installed here.",
            self.telnet(self.ysmay, "portal/install mirror=another mirror"),
        )
        self.assertIn(
            "You install a stone well here.",
            self.telnet(self.ysmay, "portal/install Well=a stone well"),
        )
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.balance, 0)
        self.assertIn(
            "You cannot afford to install a portal anchor here.",
            self.telnet(self.ysmay, "portal/install Door=a third"),
        )

        # Clearing an anchor is the owner's; a tenant furnished it and may not.
        self.assertIn(
            "You don't have standing to dissolve this anchor.",
            self.telnet(self.ysmay, "portal/dissolve Mirror"),
        )
        LocationOwnershipFactory(
            on_room=True, room_profile=self.profile, holder_persona=self.persona
        )
        self.assertIn("Choose a target first.", self.telnet(self.ysmay, "portal/dissolve"))
        self.assertIn(
            "a tall silvered mirror dissolves.", self.telnet(self.ysmay, "portal/dissolve Mirror")
        )
        self.assertIn("'Mirror' not found.", self.telnet(self.ysmay, "portal/dissolve Mirror"))
        self.assertIn("a stone well dissolves.", self.telnet(self.ysmay, "portal/dissolve"))
        self.assertEqual(self.anchors(), [])
        self.assertIn("That cannot be done now.", self.telnet(self.ysmay, "portal/dissolve"))

        # The dispatch names the kind by id (``kind_id``) or by name and an anchor by id
        # (``anchor_id``); the owner installs as the tenant did. Nothing in the browser sends
        # either yet.
        self.purse.balance = 10_000
        self.purse.save()

        def install(character, **kwargs):
            return self.web(character, "portal_anchor_install", **kwargs).detail.message

        def dissolve(character, **kwargs):
            return self.web(character, "portal_anchor_dissolve", **kwargs).detail.message

        self.assertEqual(install(self.ysmay, kind=None, name=""), "Choose a target first.")
        self.assertEqual(
            install(self.ysmay, kind_id=999999, name="a mirror"), "'999999' not found."
        )
        self.assertEqual(
            install(self.hobb, kind_id=self.mirror.pk, name="a mirror"),
            "You don't have standing to install a portal anchor here.",
        )
        self.assertEqual(
            install(self.ysmay, kind_id=self.mirror.pk, name="a tall silvered mirror"),
            "You install a tall silvered mirror here.",
        )
        self.assertEqual(
            install(self.ysmay, kind="well", name="a stone well"), "You install a stone well here."
        )
        mirror, well = self.anchors()
        self.assertEqual((mirror.kind_id, well.kind_id), (self.mirror.pk, self.well.pk))
        self.assertEqual(dissolve(self.ysmay, anchor_id=999999), "'999999' not found.")
        self.assertEqual(len(self.anchors()), 2)
        self.assertEqual(
            dissolve(self.ysmay, anchor_id=mirror.pk), "a tall silvered mirror dissolves."
        )
        self.assertEqual(self.anchors(), [well])
        # A stale id does not fall through to the one anchor left.
        self.assertEqual(dissolve(self.ysmay, anchor_id=mirror.pk), f"'{mirror.pk}' not found.")
        self.assertEqual(self.anchors(), [well])
        self.assertEqual(
            dissolve(self.hobb, anchor_id=well.pk),
            "You don't have standing to dissolve this anchor.",
        )
        self.assertEqual(dissolve(self.ysmay), "a stone well dissolves.")
        self.assertEqual(self.anchors(), [])

    def test_a_traveler_is_shown_only_the_anchors_open_to_them(self) -> None:
        """The travel list (#2222): the kinds the character's techniques reach, never the room
        they stand in, and a locked anchor only for whoever has standing at its room."""
        url = "/api/locations/portal-destinations/"
        hill = RoomProfileFactory(objectdb=self.make_room("Beacon Hill"))
        court = RoomProfileFactory(objectdb=self.make_room("Ash Court"))
        PortalAnchorFactory(
            room_profile=hill, kind=self.mirror, name="a cracked mirror", is_network_open=False
        )
        open_mirror = PortalAnchorFactory(
            room_profile=court, kind=self.mirror, name="a bronze mirror"
        )
        PortalAnchorFactory(room_profile=court, kind=self.well)
        PortalAnchorFactory(room_profile=self.profile, kind=self.mirror)

        def shown(character) -> list[dict]:
            answer = self.api(self.account_of(character)).get(url)
            self.assertEqual(answer.status_code, 200)
            return answer.data["results"]

        self.assertEqual(shown(self.ysmay), [], "she knows no way to step through")
        step_through = TechniqueFactory(travel_anchor_kind=self.mirror)
        for traveler in (self.ysmay, self.hobb):
            CharacterTechniqueFactory(character=traveler.sheet_data, technique=step_through)
        ash_court = {
            "anchor_id": open_mirror.pk,
            "room_id": court.pk,
            "room_name": "Ash Court",
            "kind_name": "Mirror",
            "anchor_name": "a bronze mirror",
        }
        self.assertEqual(shown(self.ysmay), [ash_court])

        LocationTenancyFactory(
            room_profile=hill, tenant_persona=self.persona, kind=LocationRole.TENANT
        )
        self.assertEqual(
            [row["room_name"] for row in shown(self.ysmay)], ["Ash Court", "Beacon Hill"]
        )
        self.assertEqual(shown(self.hobb), [ash_court])
        LocationOwnershipFactory(
            on_room=True, room_profile=hill, holder_persona=self.hobb.sheet_data.primary_persona
        )
        self.assertEqual(
            [row["room_name"] for row in shown(self.hobb)], ["Ash Court", "Beacon Hill"]
        )


class KeepingAFunctionary(JourneyCase):
    """Marrow, staff, places a barkeep in the Lantern; everyone sees her there."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.marrow = self.make_player("Marrow", room=self.lantern)
        staff(self, self.marrow)
        self.barkeep = NPCRoleFactory(name="Barkeep")

    def test_a_functionary_is_placed_and_removed(self) -> None:
        self.assertIn("No functionaries are here.", self.telnet(self.ysmay, "functionary"))
        self.assertIn(
            "You are not able to do that.",
            self.telnet(self.ysmay, "functionary place Barkeep=Old Marta"),
        )
        self.assertFalse(Functionary.objects.filter(role=self.barkeep).exists())
        self.assertIn(
            "Placed Old Marta (Barkeep) here.",
            self.telnet(self.marrow, "functionary place Barkeep=Old Marta"),
        )
        placed = Functionary.objects.get(role=self.barkeep, room=self.profile)
        self.assertEqual(placed.name_override, "Old Marta")
        self.assertIn(
            "Functionaries here: Old Marta", strip_ansi(self.telnet(self.ysmay, "functionary"))
        )
        self.assertIn("Old Marta", self.telnet(self.ysmay, "look"))

        self.assertIn("'Nobody' not found.", self.telnet(self.marrow, "functionary place Nobody"))
        self.assertIn(
            "functionary place <role>=<name>", self.telnet(self.marrow, "functionary place")
        )
        self.assertIn(
            "Removed the Barkeep functionary here.",
            self.telnet(self.marrow, f"functionary remove {self.barkeep.pk}"),
        )
        self.assertFalse(functionaries_in_room(self.profile).exists())
        self.assertIn("No functionaries are here.", self.telnet(self.ysmay, "functionary list"))
        self.assertIn(
            "That cannot be done now. No Barkeep functionary is here.",
            self.telnet(self.marrow, "functionary remove Barkeep"),
        )
        self.assertIn(
            "You are not able to do that.", self.telnet(self.ysmay, "functionary remove Barkeep")
        )
        self.assertIn("functionary remove <role>", self.telnet(self.marrow, "functionary remove"))
        self.assertIn(
            "functionary place <role>", self.telnet(self.marrow, "functionary frobnicate")
        )


class StaffAuthorTheDefaultDurability(_TheLanternsGate):
    """Staff set how tough an ordinary thing is in the admin, and the gate can then be broken.

    The gate here holds no durable property, so it is tough by the "Unreinforced Thing" row,
    which production can only get from staff.
    """

    def setUp(self) -> None:
        super().setUp()
        ObjectProperty.objects.filter(object=self.gate).delete()
        default = PropertyDurability.objects.get(property__name=DEFAULT_DURABILITY_PROPERTY_NAME)
        self.default_property = default.property
        default.delete()
        self.sign_in_staff()

    @tag("regression")
    def test_staff_create_the_row_in_the_admin_and_a_locked_gate_breaks(self) -> None:
        """Regression for #5570. The durability rows had no admin page, so staff could not
        make the "Unreinforced Thing" row and every break raised a configuration error."""
        add_url = reverse("admin:arxii_propertydurability_add")
        self.assertEqual(self.client.get(add_url).status_code, 200)

        saved = self.client.post(
            add_url,
            {
                "property": self.default_property.pk,
                "resistance_profile": "",
                "default_level": "1",
                "repair_threshold": "500",
                "repair_days": "14",
            },
        )

        self.assertEqual(saved.status_code, 302, saved.content[:2000])
        self.assertEqual(
            PropertyDurability.objects.get(property=self.default_property).default_level, 1
        )
        self.telnet(self.hobb, "lock gate")
        self.assertGreater(self.break_through(), 0)
        self.assertFalse(is_locked(self.gate))
