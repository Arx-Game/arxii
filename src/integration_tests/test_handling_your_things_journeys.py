"""Journeys through the things a character carries (#3657, tranche 8).

Ysmay picks things up and drops them, wears and packs them, uses what she
carries, and hands things over; a GM grants her a keepsake. Each journey types
what a player types through the command handler, or sends the typed dispatch
the web menu sends, and asserts what the player was told, what the room heard,
and what the rows hold.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar
from unittest.mock import patch

from django.test import tag
from django.urls import reverse
from evennia.commands.cmdset import CmdSet
from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import TargetKind
from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.inputs.binding import offered_rows
from actions.inputs.kinds import InputKind, Target
from actions.inputs.requirements import HasCapability, HasProperty, Requirement
from actions.inputs.shapes import PersonSeen, Present, label_of
from actions.registry import ACTIONS_BY_KEY
from actions.types import ActionContext, ActionResult, TargetType
from commands.command import ArxCommand
from commands.syntax.forms import Form
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_coins_and_trades_journeys import give_coppers, purse_balance
from world.action_points.models import ActionPointPool
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, has_condition, register_detection
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    ItemInstanceFactory,
    ItemTemplateFactory,
    OutfitFactory,
    TemplateSlotFactory,
)
from world.items.models import EquippedItem, ItemInstance, Outfit, OutfitSlot
from world.magic.constants import GiftKind, TargetKind as ThreadTargetKind
from world.magic.factories import (
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    UltimateTechniqueFactory,
)
from world.magic.models import CharacterGift, CharacterTechnique, TechniqueGrant, Thread
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory
from world.progression.models import TechniqueKnownRequirement

NOT_FOUND = "'{}' not found."


def sheet_of(character: ObjectDB):
    return character.sheet_data


def held_item(character: ObjectDB, name: str, **fields) -> ItemInstance:
    """An item in *character*'s hands: a game object in their inventory and a row they hold."""
    instance_fields = {key: fields.pop(key) for key in ("charges", "is_open") if key in fields}
    obj = ObjectDBFactory(db_key=name, location=character)
    character.carried_items.invalidate()
    return ItemInstanceFactory(
        template=ItemTemplateFactory(name=name, **fields),
        game_object=obj,
        holder_character_sheet=sheet_of(character),
        **instance_fields,
    )


def floor_item(room: ObjectDB, name: str, **fields) -> ItemInstance:
    """An item lying in *room* that nobody owns."""
    obj = ObjectDBFactory(db_key=name, location=room)
    return ItemInstanceFactory(template=ItemTemplateFactory(name=name, **fields), game_object=obj)


def wearable(character: ObjectDB, name: str) -> ItemInstance:
    """A held item whose template has a torso slot, authored before the item exists, the
    way an authored template is: the template caches its slots on first read."""
    template = ItemTemplateFactory(name=name)
    TemplateSlotFactory(
        template=template, body_region=BodyRegion.TORSO, equipment_layer=EquipmentLayer.BASE
    )
    template.__dict__.pop("cached_slots", None)
    obj = ObjectDBFactory(db_key=name, location=character)
    character.carried_items.invalidate()
    return ItemInstanceFactory(
        template=template, game_object=obj, holder_character_sheet=sheet_of(character)
    )


def holder_of(item: ItemInstance) -> int | None:
    return ItemInstance.objects.filter(pk=item.pk).values_list("holder_character_sheet_id").get()[0]


def inside(item: ItemInstance) -> int | None:
    return ItemInstance.objects.filter(pk=item.pk).values_list("contained_in_id").get()[0]


def charges_of(item: ItemInstance) -> int:
    return ItemInstance.objects.filter(pk=item.pk).values_list("charges", flat=True).get()


def where(item: ItemInstance) -> ObjectDB | None:
    return ObjectDB.objects.get(pk=item.game_object_id).location


def worn_by(character: ObjectDB, item: ItemInstance) -> bool:
    return EquippedItem.objects.filter(character=sheet_of(character), item_instance=item).exists()


def effect_pool(condition_name: str, *, on: str = "self"):
    """A one-consequence pool whose effect applies the named condition."""
    pool = ConsequencePoolFactory()
    consequence = ConsequenceFactory(label=f"{condition_name} effect")
    ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type="apply_condition",
        target=on,
        condition_template=ConditionTemplateFactory(name=condition_name),
    )
    return pool


def items_wire(item: ItemInstance) -> dict:
    return {"kind": "items", "target_id": item.pk}


class PickingUpAndPuttingDown(JourneyCase):
    """Ysmay picks a lantern off the floor of the Lantern and sets it down again."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.lantern = floor_item(self.room, "Brass Lantern")
        self.watch(self.hobb)

    def test_a_typed_word_that_starts_any_word_of_a_name_finds_the_thing(self) -> None:
        """Owner ruling 2026-12-16: ``get coin`` finds "Brass Coin" (the start of any word)."""
        coin = floor_item(self.room, "Brass Coin")
        self.assertIn("You pick up Brass Coin.", self.telnet(self.ysmay, "get coin"))
        self.assertEqual(holder_of(coin), sheet_of(self.ysmay).pk)
        self.assertEqual(where(self.lantern), self.room)
        self.assertIn(NOT_FOUND.format("oin"), self.telnet(self.ysmay, "get oin"))

    def test_she_picks_it_up_carries_it_and_drops_it(self) -> None:
        self.assertIn("You are not carrying anything.", self.telnet(self.ysmay, "inventory"))
        self.assertIn("You pick up Brass Lantern.", self.telnet(self.ysmay, "get Brass Lantern"))
        self.assertTold(self.hobb, "Ysmay picks up Brass Lantern.")
        self.assertEqual(where(self.lantern), self.ysmay)
        self.assertEqual(holder_of(self.lantern), sheet_of(self.ysmay).pk)
        self.assertIn("You are carrying: Brass Lantern", self.telnet(self.ysmay, "i"))

        self.assertIn("You drop Brass Lantern.", self.telnet(self.ysmay, "drop Brass Lantern"))
        self.assertTold(self.hobb, "Ysmay drops Brass Lantern.")
        self.assertEqual(where(self.lantern), self.room)
        # Setting a thing down does not disown it.
        self.assertEqual(holder_of(self.lantern), sheet_of(self.ysmay).pk)

        self.assertIn("You pick up Brass Lantern.", self.telnet(self.ysmay, "take Brass Lantern"))
        self.assertEqual(where(self.lantern), self.ysmay)

    def test_what_is_not_hers_and_what_is_not_there(self) -> None:
        purse = held_item(self.hobb, "Leather Purse")
        self.assertIn("You drop Leather Purse.", self.telnet(self.hobb, "drop Leather Purse"))
        self.assertIn("That belongs to someone else.", self.telnet(self.ysmay, "get Leather Purse"))
        self.assertEqual(where(purse), self.room)
        self.assertIn("You pick up Leather Purse.", self.telnet(self.hobb, "get Leather Purse"))

        self.assertEqual(
            "get <target>\nget <target> from <container>", self.telnet(self.ysmay, "get").strip()
        )
        self.assertEqual("drop <target>", self.telnet(self.ysmay, "drop").strip())
        # An absent name is answered once (Evennia's own search used to say it too).
        told = self.telnet(self.ysmay, "get Nothing")
        self.assertEqual(told.count(NOT_FOUND.format("Nothing")), 1, told)
        self.assertIn(NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "drop Nothing"))
        # Two of a name: Evennia's numbered list, and nothing is picked up.
        floor_item(self.room, "Brass Lantern")
        told = self.telnet(self.ysmay, "get Brass Lantern")
        self.assertIn(
            ("More than one match for 'Brass Lantern' (name the target more exactly):"), told
        )
        self.assertNotIn("not found", told)
        self.assertEqual(where(self.lantern), self.room)
        # A thing on the floor is not hers to drop, and a plain object is not an item.
        self.assertIn(
            NOT_FOUND.format("Brass Lantern"), self.telnet(self.ysmay, "drop Brass Lantern")
        )
        ObjectDBFactory(db_key="Loose Stone", location=self.room)
        self.assertIn("That is not a valid target.", self.telnet(self.ysmay, "get Loose Stone"))

    def test_the_web_names_the_thing_by_its_row(self) -> None:
        picked = self.web(self.ysmay, "get", menu_target=items_wire(self.lantern))
        self.assertTrue(picked.detail.success, picked.detail.message)
        self.assertEqual(where(self.lantern), self.ysmay)
        dropped = self.web(self.ysmay, "drop", menu_target=items_wire(self.lantern))
        self.assertTrue(dropped.detail.success, dropped.detail.message)
        self.assertEqual(where(self.lantern), self.room)

        purse = held_item(self.hobb, "Leather Purse")
        self.telnet(self.hobb, "drop Leather Purse")
        refused = self.web(self.ysmay, "get", menu_target=items_wire(purse))
        self.assertFalse(refused.detail.success)
        self.assertIn("That belongs to someone else.", refused.detail.message)
        nothing = self.web(self.ysmay, "get", menu_target={"kind": "items", "target_id": 999999999})
        self.assertFalse(nothing.detail.success)
        self.assertIn("not found.", nothing.detail.message)

    @tag("regression")
    def test_the_web_picks_her_own_thing_back_up(self) -> None:
        """Regression for #6110. Setting a thing down does not disown it, so she can take it."""
        cloak = held_item(self.ysmay, "Grey Cloak")
        self.telnet(self.ysmay, "drop Grey Cloak")
        picked = self.web(self.ysmay, "get", menu_target=items_wire(cloak))
        self.assertTrue(picked.detail.success, picked.detail.message)
        self.assertEqual(where(cloak), self.ysmay)


class DressingAndPacking(JourneyCase):
    """Ysmay wears a shirt, packs a bag, and finds out what will not go where."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.shirt = wearable(self.ysmay, "Linen Shirt")
        self.bag = held_item(
            self.ysmay,
            "Canvas Bag",
            is_container=True,
            container_capacity=2,
            container_max_item_size=5,
            supports_open_close=True,
            is_open=True,
        )
        self.coin = held_item(self.ysmay, "Brass Coin", size=1)
        self.watch(self.hobb)

    def test_she_wears_the_shirt_and_takes_it_off(self) -> None:
        self.assertIn("You equip Linen Shirt.", self.telnet(self.ysmay, "wear Linen Shirt"))
        self.assertTold(self.hobb, "Ysmay equips Linen Shirt.")
        self.assertTrue(worn_by(self.ysmay, self.shirt))

        self.assertIn("You remove Linen Shirt.", self.telnet(self.ysmay, "remove Linen Shirt"))
        self.assertTold(self.hobb, "Ysmay removes Linen Shirt.")
        self.assertFalse(worn_by(self.ysmay, self.shirt))
        self.assertIn("You are not wearing that.", self.telnet(self.ysmay, "remove Linen Shirt"))

        self.assertEqual(
            "wear outfit <outfit>\nwear <target>", self.telnet(self.ysmay, "wear").strip()
        )
        self.assertEqual("remove <target>", self.telnet(self.ysmay, "remove").strip())
        self.assertIn(NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "wear Nothing"))
        ObjectDBFactory(db_key="Pebble", location=self.ysmay)
        self.assertIn("That is not a valid target.", self.telnet(self.ysmay, "wear Pebble"))
        self.assertIn("That is not a valid target.", self.telnet(self.ysmay, "remove Pebble"))

        # Dropped while worn, the shirt comes off and lands on the floor.
        self.telnet(self.ysmay, "wear Linen Shirt")
        self.assertIn("You drop Linen Shirt.", self.telnet(self.ysmay, "drop Linen Shirt"))
        self.assertEqual(where(self.shirt), self.room)
        self.assertFalse(worn_by(self.ysmay, self.shirt))

    @tag("regression")
    def test_what_fits_nowhere_on_the_body_is_refused(self) -> None:
        """Regression for #6110. It said "You equip Brass Coin." and nothing was worn."""
        told = self.telnet(self.ysmay, "wear Brass Coin")
        self.assertIn("That is nothing you can wear or wield.", told)
        self.assertNotIn("You equip", told)

    def test_a_saved_outfit_is_worn_by_name(self) -> None:
        wardrobe = held_item(self.ysmay, "Cedar Wardrobe", is_wardrobe=True, is_container=True)
        OutfitFactory(character_sheet=sheet_of(self.ysmay), wardrobe=wardrobe, name="Court Attire")
        self.assertIn(
            "You change into Court Attire.", self.telnet(self.ysmay, "wear outfit Court Attire")
        )
        self.assertTold(self.hobb, "Ysmay changes into Court Attire.")
        self.assertIn(
            "You change into Court Attire.", self.telnet(self.ysmay, "wear OUTFIT court attire")
        )
        self.assertIn(
            NOT_FOUND.format("outfit Nothing"), self.telnet(self.ysmay, "wear outfit Nothing")
        )

    def test_undress_takes_everything_off(self) -> None:
        self.telnet(self.ysmay, "wear Linen Shirt")
        self.assertTrue(worn_by(self.ysmay, self.shirt))
        self.telnet(self.ysmay, "undress")
        self.assertFalse(worn_by(self.ysmay, self.shirt))
        self.assertEqual(where(self.shirt), self.ysmay)

    def test_she_packs_the_bag_and_unpacks_it(self) -> None:
        told = self.telnet(self.ysmay, "put Brass Coin in Canvas Bag")
        self.assertIn("You put Brass Coin into Canvas Bag.", told)
        self.assertTold(self.hobb, "Ysmay puts Brass Coin into Canvas Bag.")
        self.assertEqual(inside(self.coin), self.bag.pk)
        self.assertEqual(where(self.coin), self.bag.game_object)
        self.assertNotIn("Brass Coin", self.telnet(self.ysmay, "inventory"))

        told = self.telnet(self.ysmay, "withdraw Brass Coin from Canvas Bag")
        self.assertIn("You take Brass Coin out.", told)
        self.assertTold(self.hobb, "Ysmay takes Brass Coin out.")
        self.assertIsNone(inside(self.coin))
        self.assertEqual(where(self.coin), self.ysmay)

        self.telnet(self.ysmay, "put Brass Coin in Canvas Bag")
        self.assertIn(
            "You take Brass Coin out.", self.telnet(self.ysmay, "get Brass Coin from Canvas Bag")
        )
        self.assertIsNone(inside(self.coin))

    def test_what_will_not_go_in(self) -> None:
        self.assertIn(
            NOT_FOUND.format("Linen Shirt"),
            self.telnet(self.ysmay, "put Brass Coin in Linen Shirt"),
        )
        ObjectDBFactory(db_key="Pebble", location=self.ysmay)
        self.assertIn(
            NOT_FOUND.format("Pebble"), self.telnet(self.ysmay, "put Brass Coin in Pebble")
        )
        self.bag.is_open = False
        self.bag.save(update_fields=["is_open"])
        self.assertIn(
            "That container is closed.", self.telnet(self.ysmay, "put Brass Coin in Canvas Bag")
        )
        self.bag.is_open = True
        self.bag.save(update_fields=["is_open"])
        anvil = held_item(self.ysmay, "Iron Anvil", size=9)
        self.assertIn(
            "That item is too large to fit in there.",
            self.telnet(self.ysmay, "put Iron Anvil in Canvas Bag"),
        )
        self.assertIsNone(inside(anvil))
        held_item(self.ysmay, "Copper Coin", size=1)
        held_item(self.ysmay, "Tin Coin", size=1)
        self.telnet(self.ysmay, "put Brass Coin in Canvas Bag")
        self.telnet(self.ysmay, "put Copper Coin in Canvas Bag")
        self.assertIn(
            "That container is already full.", self.telnet(self.ysmay, "put Tin Coin in Canvas Bag")
        )

        self.assertEqual("put <target> in <container>", self.telnet(self.ysmay, "put").strip())
        self.assertEqual(
            "put <target> in <container>", self.telnet(self.ysmay, "put Brass Coin").strip()
        )
        self.assertEqual(
            "withdraw coins <amount>\nwithdraw <target> from <container>",
            self.telnet(self.ysmay, "withdraw").strip(),
        )
        self.assertIn(
            NOT_FOUND.format("Tin Coin"),
            self.telnet(self.ysmay, "withdraw Tin Coin from Canvas Bag"),
        )
        self.assertIn(
            NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "put Tin Coin in Nothing")
        )
        # Hobb cannot reach into a bag she carries.
        self.assertIn(
            NOT_FOUND.format("Canvas Bag"), self.telnet(self.hobb, "get Brass Coin from Canvas Bag")
        )

    def test_the_web_wears_and_packs_by_row(self) -> None:
        worn = self.web(self.ysmay, "equip", menu_target=items_wire(self.shirt))
        self.assertTrue(worn.detail.success, worn.detail.message)
        self.assertTrue(worn_by(self.ysmay, self.shirt))
        removed = self.web(self.ysmay, "unequip", menu_target=items_wire(self.shirt))
        self.assertTrue(removed.detail.success, removed.detail.message)
        self.assertFalse(worn_by(self.ysmay, self.shirt))
        again = self.web(self.ysmay, "unequip", menu_target=items_wire(self.shirt))
        self.assertFalse(again.detail.success)
        self.assertIn("That isn't available.", again.detail.message)

        packed = self.web(
            self.ysmay, "put_in", menu_target=items_wire(self.coin), container_item_id=self.bag.pk
        )
        self.assertTrue(packed.detail.success, packed.detail.message)
        self.assertEqual(inside(self.coin), self.bag.pk)
        # A packed thing is named with the bag it sits in; bare, it is out of scope.
        bare = self.web(self.ysmay, "take_out", menu_target=items_wire(self.coin))
        self.assertFalse(bare.detail.success)
        self.assertIn("not found.", bare.detail.message)
        unpacked = self.web(
            self.ysmay,
            "take_out",
            menu_target={**items_wire(self.coin), "container_item_id": self.bag.pk},
        )
        self.assertTrue(unpacked.detail.success, unpacked.detail.message)
        self.assertIsNone(inside(self.coin))
        not_a_bag = self.web(
            self.ysmay, "put_in", menu_target=items_wire(self.coin), container_item_id=self.shirt.pk
        )
        self.assertFalse(not_a_bag.detail.success)
        self.assertIn("not found.", not_a_bag.detail.message)


class UsingWhatSheCarries(JourneyCase):
    """Ysmay drinks a draught, salves a friend, and studies a grimoire."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.warmed = ConditionTemplateFactory(name="Warmed")
        self.soothed = ConditionTemplateFactory(name="Soothed")
        self.draught = held_item(
            self.ysmay,
            "Warming Draught",
            is_consumable=True,
            max_charges=2,
            on_use_pool=effect_pool("Warmed"),
            on_use_check_type=None,
            charges=2,
        )
        self.salve = held_item(
            self.ysmay,
            "Soothing Salve",
            is_consumable=True,
            max_charges=2,
            on_use_pool=effect_pool("Soothed", on="target"),
            on_use_check_type=None,
            on_use_target_kind=TargetKind.CHARACTER,
            charges=2,
        )
        self.rock = held_item(self.ysmay, "Plain Rock")
        self.watch(self.hobb)

    def test_a_draught_is_drunk_until_it_runs_out(self) -> None:
        self.assertIn("You use Warming Draught.", self.telnet(self.ysmay, "use Warming Draught"))
        self.assertTold(self.hobb, "Ysmay uses Warming Draught.")
        self.assertTrue(has_condition(self.ysmay, self.warmed))
        self.assertEqual(charges_of(self.draught), 1)
        self.assertIn("You use Warming Draught.", self.telnet(self.ysmay, "use Warming Draught"))
        # The last swallow destroys the draught; there is nothing left to use.
        self.assertFalse(ItemInstance.objects.in_play().filter(pk=self.draught.pk).exists())
        self.assertIn(
            NOT_FOUND.format("Warming Draught"), self.telnet(self.ysmay, "use Warming Draught")
        )

    def test_what_cannot_be_used_or_is_not_in_hand(self) -> None:
        self.assertIn("That item can't be used.", self.telnet(self.ysmay, "use Plain Rock"))
        held_item(
            self.ysmay,
            "Empty Vial",
            is_consumable=True,
            max_charges=1,
            on_use_pool=effect_pool("Nothing much"),
            on_use_check_type=None,
            charges=0,
        )
        self.assertIn("That item has no uses left.", self.telnet(self.ysmay, "use Empty Vial"))
        self.assertEqual("use <item> [on <target>]", self.telnet(self.ysmay, "use").strip())
        self.assertIn(NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "use Nothing"))
        self.telnet(self.ysmay, "drop Warming Draught")
        self.assertIn("You aren't holding that.", self.telnet(self.ysmay, "use Warming Draught"))
        self.assertIn("You aren't holding that.", self.telnet(self.hobb, "use Warming Draught"))
        self.assertEqual(charges_of(self.draught), 2)

    def test_a_salve_is_for_someone_else(self) -> None:
        self.assertIn("Use it on what?", self.telnet(self.ysmay, "use Soothing Salve"))
        self.assertIn(
            "That can't be used on others.", self.telnet(self.ysmay, "use Warming Draught on Hobb")
        )
        self.assertIn(
            "That can only be used on a character.",
            self.telnet(self.ysmay, "use Soothing Salve on Plain Rock"),
        )
        self.assertIn(
            "You use Soothing Salve.", self.telnet(self.ysmay, "use Soothing Salve on Hobb")
        )
        self.assertTold(self.hobb, "Ysmay uses Soothing Salve.")
        self.assertTrue(has_condition(self.hobb, self.soothed))
        self.assertFalse(has_condition(self.ysmay, self.soothed))
        self.assertEqual(charges_of(self.salve), 1)

        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.hobb, condition=hidden)
        # A hidden Hobb is answered as an absent one (#5350).
        self.assertIn(
            NOT_FOUND.format("Hobb"), self.telnet(self.ysmay, "use Soothing Salve on Hobb")
        )
        self.assertEqual(charges_of(self.salve), 1)

        elsewhere = self.make_room("The Yard")
        self.hobb.location = elsewhere
        self.hobb.save()
        self.assertIn(
            NOT_FOUND.format("Hobb"), self.telnet(self.ysmay, "use Soothing Salve on Hobb")
        )

    def test_a_whetstone_is_for_a_blade(self) -> None:
        keen = ConditionTemplateFactory(name="Keen")
        held_item(
            self.ysmay,
            "Whetstone",
            on_use_pool=effect_pool("Keen", on="target"),
            on_use_check_type=None,
            on_use_target_kind=TargetKind.ITEM,
        )
        dagger = held_item(self.ysmay, "Dagger")
        self.assertIn(
            "You can't use that on that.", self.telnet(self.ysmay, "use Whetstone on Hobb")
        )
        self.assertIn("You use Whetstone.", self.telnet(self.ysmay, "use Whetstone on Dagger"))
        self.assertTrue(has_condition(dagger.game_object, keen))
        # A whetstone is not spent; it is used again and again.
        self.assertIn("You use Whetstone.", self.telnet(self.ysmay, "use Whetstone on Dagger"))

    def test_a_grimoire_teaches_only_what_she_is_ready_for(self) -> None:
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 200
        pool.save()
        gift = GiftFactory(name="Emberwork", kind=GiftKind.MINOR)
        resonance = ResonanceFactory()
        gift.resonances.add(resonance)
        CharacterGift.objects.create(character=sheet_of(self.ysmay), gift=gift)
        Thread.objects.create(
            owner=sheet_of(self.ysmay),
            resonance=resonance,
            target_kind=ThreadTargetKind.GIFT,
            target_gift=gift,
            level=0,
        )
        lance = TechniqueFactory(gift=gift, name="Ember Lance")
        advanced = TechniqueFactory(gift=gift, name="Ember Storm")
        TechniqueKnownRequirement.objects.create(
            technique=advanced,
            required_technique=TechniqueFactory(name="Cinder Step"),
            is_active=True,
        )
        sunfall = UltimateTechniqueFactory(gift=gift, name="Sunfall")

        def grimoire(name: str, technique) -> ItemInstance:
            item = held_item(
                self.ysmay,
                name,
                is_consumable=True,
                max_charges=1,
                on_use_pool=effect_pool(f"{name} glow"),
                on_use_check_type=None,
                charges=1,
            )
            TechniqueGrant.objects.create(
                technique=technique, item_template=item.template, verb="study"
            )
            return item

        primer = grimoire("Ember Primer", lance)
        sealed = grimoire("Sealed Grimoire", advanced)
        forbidden = grimoire("Sunfall Codex", sunfall)

        self.assertIn("You use Ember Primer.", self.telnet(self.ysmay, "use Ember Primer"))
        self.assertTrue(
            CharacterTechnique.objects.filter(
                character=sheet_of(self.ysmay), technique=lance
            ).exists()
        )
        self.assertFalse(ItemInstance.objects.in_play().filter(pk=primer.pk).exists())

        self.assertIn(
            "You have not yet met what this technique requires: Need to know Cinder Step",
            self.telnet(self.ysmay, "use Sealed Grimoire"),
        )
        self.assertEqual(charges_of(sealed), 1)
        self.assertFalse(
            CharacterTechnique.objects.filter(
                character=sheet_of(self.ysmay), technique=advanced
            ).exists()
        )

        self.assertIn(
            "That technique can only be used in Audere.",
            self.telnet(self.ysmay, "use Sunfall Codex"),
        )
        self.assertEqual(charges_of(forbidden), 1)
        self.assertFalse(
            CharacterTechnique.objects.filter(
                character=sheet_of(self.ysmay), technique=sunfall
            ).exists()
        )

    def test_the_web_uses_by_row_and_names_the_target_by_object(self) -> None:
        drunk = self.web(self.ysmay, "use_item", menu_target=items_wire(self.draught))
        self.assertTrue(drunk.detail.success, drunk.detail.message)
        self.assertEqual(drunk.detail.data["charges_remaining"], 1)
        self.assertTrue(has_condition(self.ysmay, self.warmed))

        salved = self.web(
            self.ysmay,
            "use_item",
            menu_target=items_wire(self.salve),
            use_target={"kind": "objects", "target_id": self.hobb.pk},
        )
        self.assertTrue(salved.detail.success, salved.detail.message)
        self.assertTrue(has_condition(self.hobb, self.soothed))

        rock = self.web(self.ysmay, "use_item", menu_target=items_wire(self.rock))
        self.assertFalse(rock.detail.success)
        self.assertIn("That item can't be used.", rock.detail.message)


class HandingThingsOver(JourneyCase):
    """Ysmay gives Hobb a coin; Ravenna, a Junior GM, grants her a keepsake."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.ravenna = self.make_player("Ravenna", room=self.room)
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.JUNIOR)
        self.coin = held_item(self.ysmay, "Brass Coin")
        self.watch(self.hobb)

    def test_a_coin_changes_hands_in_the_room(self) -> None:
        self.assertIn(
            "You give Brass Coin to Hobb.", self.telnet(self.ysmay, "give Brass Coin to Hobb")
        )
        self.assertTold(self.hobb, "Ysmay gives Brass Coin to")
        self.assertEqual(holder_of(self.coin), sheet_of(self.hobb).pk)
        self.assertEqual(where(self.coin), self.hobb)
        self.assertIn("You are carrying: Brass Coin", self.telnet(self.hobb, "inventory"))

        # A line no form reads is answered with the generated usage lines.
        usage = "give <amount> to <recipient>\ngive <item> to <recipient>"
        self.assertIn(usage, self.telnet(self.ysmay, "give"))
        self.assertIn(usage, self.telnet(self.ysmay, "give Brass Coin"))
        self.assertIn(NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "give Nothing to Hobb"))
        self.assertIn(
            NOT_FOUND.format("Brass Coin"), self.telnet(self.ysmay, "give Brass Coin to Hobb")
        )
        self.assertIn(
            NOT_FOUND.format("Nobody"), self.telnet(self.hobb, "give Brass Coin to Nobody")
        )

        # A worn shirt comes off as it is handed over.
        shirt = wearable(self.ysmay, "Linen Shirt")
        self.telnet(self.ysmay, "wear Linen Shirt")
        self.assertIn(
            "You give Linen Shirt to Hobb.", self.telnet(self.ysmay, "give Linen Shirt to Hobb")
        )
        self.assertFalse(worn_by(self.ysmay, shirt))
        self.assertEqual(where(shirt), self.hobb)

    def test_the_web_names_the_recipient_by_face(self) -> None:
        given = self.web(
            self.ysmay,
            "give",
            menu_target=items_wire(self.coin),
            recipient_persona_id=sheet_of(self.hobb).primary_persona.pk,
        )
        self.assertTrue(given.detail.success, given.detail.message)
        self.assertEqual(holder_of(self.coin), sheet_of(self.hobb).pk)
        to_herself = self.web(
            self.hobb,
            "give",
            menu_target=items_wire(self.coin),
            recipient_persona_id=sheet_of(self.hobb).primary_persona.pk,
        )
        self.assertFalse(to_herself.detail.success)
        self.assertEqual("That is not a valid target.", to_herself.detail.message)

    def test_a_gm_grants_a_keepsake(self) -> None:
        locket = ItemTemplateFactory(name="Silver Locket")
        told = self.telnet(self.ravenna, "gm grant item Ysmay=Silver Locket")
        self.assertIn("Granted 'Silver Locket' to Ysmay.", told)
        self.assertTrue(
            ItemInstance.objects.filter(
                template=locket, holder_character_sheet=sheet_of(self.ysmay)
            ).exists()
        )
        usage = "gm grant item <target>=<template>"
        self.assertEqual(usage, self.telnet(self.ravenna, "gm grant item").strip())
        self.assertEqual(usage, self.telnet(self.ravenna, "gm grant item Ysmay").strip())
        self.assertIn(
            NOT_FOUND.format("Nothing"), self.telnet(self.ravenna, "gm grant item Ysmay=Nothing")
        )
        # Once, and typed: the action's own line, not Evennia's bare one (tranche 10). The
        # frames are what the web composer receives for the typed line.
        box = self.mailbox(self.ravenna)
        first_frame = len(box.calls)
        self.assertEqual(
            NOT_FOUND.format("Nobody"),
            self.telnet(self.ravenna, "gm grant item Nobody=Silver Locket").strip(),
        )
        self.assertEqual(
            box.calls[first_frame:],
            [
                (((NOT_FOUND.format("Nobody"), {"type": "error"}),), {}),
                (
                    (None,),
                    {
                        "command_error": {
                            "error": NOT_FOUND.format("Nobody"),
                            "command": "gm grant item Nobody=Silver Locket",
                        }
                    },
                ),
            ],
        )
        # Two of a name: one typed line asking her to narrow it, and nothing granted.
        self.make_player("Twin", room=self.room)
        self.make_player("Twin", room=self.room)
        first_frame = len(box.calls)
        narrow = "More than one match for 'Twin' (name the target more exactly):\n 1-Twin\n 2-Twin"
        self.assertEqual(
            narrow, self.telnet(self.ravenna, "gm grant item Twin=Silver Locket").strip()
        )
        self.assertEqual(
            box.calls[first_frame:],
            [
                (((narrow, {"type": "error"}),), {}),
                (
                    (None,),
                    {
                        "command_error": {
                            "error": narrow,
                            "command": "gm grant item Twin=Silver Locket",
                        }
                    },
                ),
            ],
        )
        self.assertEqual(ItemInstance.objects.filter(template=locket).count(), 1)
        ObjectDBFactory(db_key="Pebble", location=self.room)
        self.assertIn(
            NOT_FOUND.format("Pebble"),
            self.telnet(self.ravenna, "gm grant item Pebble=Silver Locket"),
        )

        self.assertIn(
            "GM trust required.", self.telnet(self.hobb, "gm grant item Ysmay=Silver Locket")
        )
        GMProfileFactory(account=self.account_of(self.hobb), level=GMLevel.STARTING)
        self.assertIn(
            "Requires Junior GM or higher.",
            self.telnet(self.hobb, "gm grant item Ysmay=Silver Locket"),
        )
        self.assertEqual(ItemInstance.objects.filter(template=locket).count(), 1)

        dagny = self.make_player("Dagny", room=self.room)
        account = self.account_of(dagny)
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        self.assertIn(
            "Granted 'Silver Locket' to Hobb.",
            self.telnet(dagny, "gm grant item Hobb=Silver Locket"),
        )


class LookingAtThings(JourneyCase):
    """Ysmay looks at what Hobb wears and what sits in a bag; what she cannot see, she is
    told is not there, in the same words whether it is hidden or absent."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.shirt = wearable(self.hobb, "Linen Shirt")
        self.telnet(self.hobb, "wear Linen Shirt")
        self.bag = held_item(
            self.ysmay, "Canvas Bag", is_container=True, supports_open_close=True, is_open=True
        )
        self.coin = held_item(self.ysmay, "Brass Coin", size=1)
        self.telnet(self.ysmay, "put Brass Coin in Canvas Bag")

    def test_she_looks_at_what_he_wears_and_what_her_bag_holds(self) -> None:
        self.assertIn(
            "Linen Shirt\nA Linen Shirt.", self.telnet(self.ysmay, "look Hobb's Linen Shirt")
        )
        self.assertIn(
            "Linen Shirt\nA Linen Shirt.", self.telnet(self.ysmay, "look Linen Shirt on Hobb")
        )
        self.assertIn(NOT_FOUND.format("Crown"), self.telnet(self.ysmay, "look Hobb's Crown"))
        self.assertIn(
            "Brass Coin\nA Brass Coin.", self.telnet(self.ysmay, "look Brass Coin in Canvas Bag")
        )
        self.assertIn(
            NOT_FOUND.format("Ruby"),
            self.telnet(self.ysmay, "look Ruby in Canvas Bag"),
        )
        self.bag.is_open = False
        self.bag.save(update_fields=["is_open"])
        # A closed container is named as closed whatever it holds, so what is inside is never
        # told: the same line for a thing that is there and one that is not.
        for thing in ("Brass Coin", "Ruby"):
            self.assertIn(
                "That cannot be done now. Canvas Bag is closed.",
                self.telnet(self.ysmay, f"look {thing} in Canvas Bag"),
            )
        ObjectDBFactory(db_key="Pebble", location=self.ysmay)
        self.assertIn(
            NOT_FOUND.format("Brass Coin in Pebble"),
            self.telnet(self.ysmay, "look Brass Coin in Pebble"),
        )
        # A plain look at a thing in the room, and at a thing that is not there.
        floor_item(self.room, "Brass Lantern")
        self.assertIn("Brass Lantern", self.telnet(self.ysmay, "look Brass Lantern"))
        # Once, not twice: the plain look had let Evennia's search say it first, as a
        # bare untyped line the web composer could not place, before the command's
        # own typed error. The frames are what a typed line sends the session, on
        # telnet and on the web alike: the one text line typed ``error`` and the
        # structured ``command_error`` frame a CommandError always carries, no bare line.
        box = self.mailbox(self.ysmay)
        first_frame = len(box.calls)
        self.assertEqual(
            NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "look Nothing").strip()
        )
        self.assertEqual(
            box.calls[first_frame:],
            [
                (((NOT_FOUND.format("Nothing"), {"type": "error"}),), {}),
                (
                    (None,),
                    {
                        "command_error": {
                            "error": NOT_FOUND.format("Nothing"),
                            "command": "look Nothing",
                        }
                    },
                ),
            ],
        )
        self.assertEqual(
            NOT_FOUND.format("Nobody's hat"), self.telnet(self.ysmay, "look Nobody's hat").strip()
        )

    def test_a_thing_named_like_a_drilled_form_is_still_found(self) -> None:
        floor_item(self.room, "Bob's Hat")
        floor_item(self.room, "Bob in Armor")
        self.assertIn("Bob's Hat", self.telnet(self.ysmay, "look Bob's Hat"))
        self.assertIn("Bob in Armor", self.telnet(self.ysmay, "look Bob in Armor"))

    def test_a_hidden_hobb_is_not_there_until_she_sees_him(self) -> None:
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.hobb, condition=hidden)
        self.assertIn(
            NOT_FOUND.format("Hobb's Linen Shirt"),
            self.telnet(self.ysmay, "look Hobb's Linen Shirt"),
        )
        self.assertIn(
            NOT_FOUND.format("Linen Shirt on Hobb"),
            self.telnet(self.ysmay, "look Linen Shirt on Hobb"),
        )
        # A prefix of his name, in lower case, is answered in the words an absent name gets.
        self.assertEqual(
            self.telnet(self.ysmay, "look hob").strip(),
            self.telnet(self.ysmay, "look nob").strip().replace("nob", "hob"),
        )
        self.assertEqual(NOT_FOUND.format("hob"), self.telnet(self.ysmay, "look hob").strip())
        register_detection(sheet_of(self.ysmay), self.hobb)
        self.assertIn(
            "Linen Shirt\nA Linen Shirt.", self.telnet(self.ysmay, "look Hobb's Linen Shirt")
        )

    @tag("regression")
    def test_a_typed_name_finds_only_who_she_can_see(self) -> None:
        """Regression for #5350. A typed name never matches someone hidden from her.

        Charlotte is hidden and Charlie is not, and "char" names them both. The look
        finds Charlie alone, with no list naming Charlotte. Charlotte alone is answered
        in the words a name that matches nobody gets, by any verb, here a study.
        """
        charlotte = self.make_player("Charlotte", room=self.room)
        self.make_player("Charlie", room=self.room)
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=charlotte, condition=hidden)

        looked = self.telnet(self.ysmay, "look char")
        self.assertIn("Charlie", looked)
        self.assertNotIn("More than one match", looked)
        self.assertNotIn("Charlotte", looked)
        self.assertEqual(
            NOT_FOUND.format("Charlotte"), self.telnet(self.ysmay, "study Charlotte").strip()
        )
        self.assertEqual(
            NOT_FOUND.format("Nobody"), self.telnet(self.ysmay, "study Nobody").strip()
        )

    @tag("regression")
    def test_she_looks_at_what_a_name_with_an_apostrophe_wears(self) -> None:
        """Regression for #5350. The possessive is read at the "'s", not the first apostrophe."""
        aurelia = self.make_player("L'Aurelia", room=self.room)
        wearable(aurelia, "Velvet Cape")
        self.telnet(aurelia, "wear Velvet Cape")
        self.assertIn(
            "Velvet Cape\nA Velvet Cape.", self.telnet(self.ysmay, "look L'Aurelia's Velvet Cape")
        )

    def test_a_hidden_bag_is_not_there_either(self) -> None:
        self.telnet(self.ysmay, "drop Canvas Bag")
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.bag.game_object, condition=hidden)
        self.assertIn(
            NOT_FOUND.format("Brass Coin in Canvas Bag"),
            self.telnet(self.hobb, "look Brass Coin in Canvas Bag"),
        )


class OneSyntaxForLookAndGive(JourneyCase):
    """One action, its inputs, one command, its forms: the line typed and the web menu read
    a thing and a person the same way, and refuse in the same words (#5350).

    Charlotte wears a cape, Bob is in the room, and a hidden Charlotte is told from a visible
    Charlie. The parse-level rules are properties in
    ``integration_tests/fuzz/test_input_shape_properties.py``; these journeys type the line.
    """

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.bob = self.make_player("Bob", room=self.room)
        self.charlotte = self.make_player("Charlotte", room=self.room)
        self.cape = wearable(self.charlotte, "Cape")
        self.telnet(self.charlotte, "wear Cape")

    def _conceal(self, character: ObjectDB) -> None:
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=character, condition=hidden)

    def _web_look_at_cape(self, **extra):
        face = sheet_of(self.charlotte).primary_persona.pk
        wire = {**items_wire(self.cape), "owner_persona_id": face}
        return self.web(self.ysmay, "look_at_item", menu_target=wire, **extra).detail

    def test_a_typed_look_and_the_web_menu_show_the_same_cape(self) -> None:
        typed = self.telnet(self.ysmay, "look Charlotte's cape")
        web = self._web_look_at_cape()
        self.assertTrue(web.success, web.message)
        self.assertIn("Cape\nA Cape.", typed)
        self.assertIn("A Cape.", web.message)

    def test_a_concealed_cape_is_refused_in_one_line_on_both(self) -> None:
        self._conceal(self.charlotte)
        typed = self.telnet(self.ysmay, "look Charlotte's cape").strip()
        web = self._web_look_at_cape(labels={"menu_target": "Charlotte's cape"})
        self.assertEqual(NOT_FOUND.format("Charlotte's cape"), typed)
        self.assertFalse(web.success)
        self.assertEqual(typed, web.message)

    def test_a_hidden_charlotte_is_not_found_and_charlie_is_the_only_match(self) -> None:
        self._conceal(self.charlotte)
        self.make_player("Charlie", room=self.room)
        looked = self.telnet(self.ysmay, "look char")
        self.assertIn("Charlie", looked)
        self.assertNotIn("More than one match", looked)
        self.assertNotIn("Charlotte", looked)

    def test_the_web_id_of_a_hidden_person_reads_like_an_id_nobody_has(self) -> None:
        self._conceal(self.charlotte)
        hidden_id = sheet_of(self.charlotte).primary_persona.pk
        hidden = self.web(
            self.ysmay, "look", target_persona_id=hidden_id, labels={"target_persona_id": "Ann"}
        ).detail
        nobody = self.web(
            self.ysmay, "look", target_persona_id=987654321, labels={"target_persona_id": "Ann"}
        ).detail
        self.assertFalse(hidden.success)
        self.assertEqual("'Ann' not found.", hidden.message)
        self.assertEqual(hidden.message, nobody.message)

    def test_an_apostrophe_in_a_name_does_not_cut_the_possessive(self) -> None:
        aurelia = self.make_player("L'Aurelia", room=self.room)
        wearable(aurelia, "Cape")
        self.telnet(aurelia, "wear Cape")
        self.assertIn("Cape\nA Cape.", self.telnet(self.ysmay, "look L'Aurelia's cape"))

    def test_a_bare_look_shows_the_room_and_a_look_at_a_name_shows_the_person(self) -> None:
        self.assertIn("The Lantern", self.telnet(self.ysmay, "look"))
        self.assertIn("Bob", self.telnet(self.ysmay, "look Bob"))
        web = self.web(self.ysmay, "look").detail
        self.assertTrue(web.success, web.message)


class OneSyntaxForGive(JourneyCase):
    """``give`` reads coin and things through one command with two forms, and the web picks
    its recipient from the same list the typed name is read against (#5350)."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.bob = self.make_player("Bob", room=self.room)
        self.cape = held_item(self.ysmay, "Cape")
        give_coppers(self.ysmay, 1000)

    def test_coin_moves_on_the_amount_form(self) -> None:
        told = self.telnet(self.ysmay, "give 3s to Bob")
        self.assertIn("You give Bob 3s.", told)
        self.assertEqual(purse_balance(self.ysmay), 970)
        self.assertEqual(purse_balance(self.bob), 30)

    def test_a_bare_number_is_no_coin_so_it_is_an_item_that_is_not_there(self) -> None:
        self.assertEqual(NOT_FOUND.format("3"), self.telnet(self.ysmay, "give 3 to Bob").strip())
        self.assertEqual(purse_balance(self.ysmay), 1000)
        self.assertEqual(purse_balance(self.bob), 0)

    def test_a_thing_moves_on_the_item_form(self) -> None:
        self.assertIn("You give Cape to Bob.", self.telnet(self.ysmay, "give cape to Bob"))
        self.assertEqual(holder_of(self.cape), sheet_of(self.bob).pk)

    def test_a_name_nobody_has_gets_the_shared_line(self) -> None:
        self.assertEqual(
            NOT_FOUND.format("Nobody"), self.telnet(self.ysmay, "give cape to Nobody").strip()
        )
        self.assertEqual(holder_of(self.cape), sheet_of(self.ysmay).pk)

    def test_a_bob_who_has_gone_gets_the_shared_line(self) -> None:
        self.bob.location = self.make_room("The Yard")
        self.assertEqual(
            NOT_FOUND.format("Bob"), self.telnet(self.ysmay, "give cape to Bob").strip()
        )

    def test_the_web_picks_bob_from_the_list_the_typed_name_reads(self) -> None:
        offered = PersonSeen(not_self=True).offered(self.ysmay, {})
        self.assertEqual(["Bob"], [label_of(row) for row in offered])
        bob_persona = sheet_of(self.bob).primary_persona.pk
        given = self.web(
            self.ysmay,
            "give",
            menu_target=items_wire(self.cape),
            recipient_persona_id=bob_persona,
            labels={"recipient_persona_id": "Bob"},
        ).detail
        self.assertTrue(given.success, given.message)
        self.assertEqual(holder_of(self.cape), sheet_of(self.bob).pk)

    def test_the_web_names_the_label_when_bob_has_gone(self) -> None:
        self.bob.location = self.make_room("The Yard")
        refused = self.web(
            self.ysmay,
            "give",
            menu_target=items_wire(self.cape),
            recipient_persona_id=sheet_of(self.bob).primary_persona.pk,
            labels={"recipient_persona_id": "Bob"},
        ).detail
        self.assertFalse(refused.success)
        self.assertEqual(NOT_FOUND.format("Bob"), refused.message)


class ThePickerListsComeFromTheShapes(JourneyCase):
    """The web's lists of people and containers are the lists the typed line finds from, so a
    concealed person is absent from the scene picker and a bag she does not carry is absent
    from the put-in list (#5350).

    Ysmay carries a coin and a bag, and a second bag lies on the floor. Bob stands in view and
    Charlotte is shrouded.
    """

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.bob = self.make_player("Bob", room=self.room)
        self.charlotte = self.make_player("Charlotte", room=self.room)
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.charlotte, condition=hidden)
        bag = {"is_container": True, "container_capacity": 2, "container_max_item_size": 5}
        self.bag = held_item(self.ysmay, "Canvas Bag", **bag)
        self.coin = held_item(self.ysmay, "Brass Coin", size=1)
        floor = ObjectDBFactory(db_key="Floor Bag", location=self.room)
        ItemInstanceFactory(
            template=ItemTemplateFactory(name="Floor Bag", **bag), game_object=floor
        )

    def _people_here(self) -> list[dict]:
        url = reverse("actions:people-here", args=[self.ysmay.pk])
        response = self.api(self.account_of(self.ysmay)).get(url)
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.data

    def test_the_scene_picker_lists_who_she_sees_and_never_a_concealed_person(self) -> None:
        rows = {row["name"]: row["persona_id"] for row in self._people_here()}

        self.assertEqual({"Ysmay", "Bob"}, set(rows))
        self.assertEqual(sheet_of(self.bob).primary_persona.pk, rows["Bob"])

    def test_the_put_in_list_names_only_the_bag_she_carries(self) -> None:
        url = reverse("actions:target-menu", args=[self.ysmay.pk, "items", self.coin.pk])
        response = self.api(self.account_of(self.ysmay)).get(url, {"inputs_for": "put_in"})
        self.assertEqual(response.status_code, 200, response.content[:500])
        put = next(entry for entry in response.data["entries"] if entry["key"] == "put_in")

        self.assertEqual(
            [self.bag.pk], [row["kwargs"]["container_item_id"] for row in put["candidates"]]
        )


@dataclass
class _Lift(Action):
    """A probe action: lift a movable thing, which takes force (#5350)."""

    key: str = "lift"
    name: str = "Lift"
    icon: str = "hand"
    category: str = "test"
    target_type: TargetType = TargetType.SINGLE
    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Target(Present(), needs=(HasProperty("movable", 1),))
    }
    needs: ClassVar[tuple[Requirement, ...]] = (HasCapability("force", minimum=1),)

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        del actor, context
        return ActionResult(success=True, message=f"You lift {kwargs['item'].key}.")


class _CmdLift(ArxCommand):
    key = "lift"
    locks = "cmd:all()"
    action = _Lift()
    forms = (Form("<item>", _Lift),)


class _LiftCmdSet(CmdSet):
    key = "lift_probe"

    def at_cmdset_creation(self) -> None:
        self.add(_CmdLift())


class LiftingThingsThatMustBeMovable(JourneyCase):
    """An action's inputs carry the rules both clients read: what a target must hold, and what
    the actor must be able to do, with the reason named. A probe action ``lift`` takes a
    movable thing and needs force; the rows are made here (#5350)."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        ObjectDBFactory(db_key="Wall", location=self.room)
        crate = ObjectDBFactory(db_key="Crate", location=self.room)
        ObjectPropertyFactory(object=crate, property=PropertyFactory(name="movable"))
        patcher = patch.dict(ACTIONS_BY_KEY, {"lift": _Lift()})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ysmay.cmdset.add(_LiftCmdSet)

    def _strong(self) -> None:
        force = CapabilityTypeFactory(name="force", innate_level_tenths=0)
        grip = ConditionTemplateFactory(name="<grip>")
        ConditionCapabilityEffectFactory(condition=grip, capability=force, level_tenths=3)
        apply_condition(self.ysmay, grip)

    def test_a_wall_that_is_not_movable_is_refused_with_its_reason_on_both(self) -> None:
        self._strong()
        line = "That is not a valid target. Wall is not movable."
        self.assertEqual(line, self.telnet(self.ysmay, "lift Wall").strip())
        self.assertEqual(line, self.web(self.ysmay, "lift", item="Wall").detail.message)
        self.assertEqual("You lift Crate.", self.telnet(self.ysmay, "lift Crate").strip())

    def test_without_force_the_actor_is_refused_with_the_capability_and_level(self) -> None:
        line = "You are not able to do that. Lift needs force."
        self.assertEqual(line, self.telnet(self.ysmay, "lift Crate").strip())
        self.assertEqual(line, self.web(self.ysmay, "lift", item="Crate").detail.message)

    def test_the_web_picker_greys_the_wall_with_the_same_reason(self) -> None:
        self._strong()
        rows = {row.label: row for row in offered_rows(_Lift(), self.ysmay, "item")}
        self.assertFalse(rows["Wall"].available)
        self.assertEqual(["Wall is not movable."], rows["Wall"].reasons)
        self.assertTrue(rows["Crate"].available)


class KeepingAWardrobe(JourneyCase):
    """Ysmay saves what she wears as an outfit, edits it, wears it back and lets it go."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.shirt = wearable(self.ysmay, "Linen Shirt")
        self.wardrobe = held_item(self.ysmay, "Cedar Wardrobe", is_wardrobe=True, is_container=True)
        self.watch(self.hobb)

    def slots_of(self, outfit: Outfit) -> list[tuple[int, str, str]]:
        return list(
            OutfitSlot.objects.filter(outfit=outfit).values_list(
                "item_instance_id", "body_region", "equipment_layer"
            )
        )

    def test_an_outfit_is_saved_edited_worn_and_deleted(self) -> None:
        self.assertIn("You have no saved outfits.", self.telnet(self.ysmay, "outfit"))
        usage = "outfit save <wardrobe> as <name>"
        self.assertIn(usage, self.telnet(self.ysmay, "outfit save"))
        self.assertIn(usage, self.telnet(self.ysmay, "outfit save Court Attire"))
        self.assertEqual(
            NOT_FOUND.format("Attic Chest"),
            self.telnet(self.ysmay, "outfit save Attic Chest as Court Attire").strip(),
        )

        # What she wears now is the outfit.
        self.telnet(self.ysmay, "wear Linen Shirt")
        self.assertIn(
            "Saved outfit 'Court Attire'.",
            self.telnet(self.ysmay, "outfit save Cedar Wardrobe as Court Attire"),
        )
        outfit = Outfit.objects.get(character_sheet=sheet_of(self.ysmay), name="Court Attire")
        self.assertEqual(
            self.slots_of(outfit), [(self.shirt.pk, BodyRegion.TORSO, EquipmentLayer.BASE)]
        )
        hub = self.telnet(self.ysmay, "outfit list")
        self.assertIn("Your saved outfits:", hub)
        self.assertIn(f"#{outfit.pk}", hub)
        self.assertIn("Court Attire", hub)

        # Renamed, a slot taken out and put back.
        self.assertIn(
            "Renamed to 'Gala Dress'.",
            self.telnet(self.ysmay, f"outfit rename #{outfit.pk}=Gala Dress"),
        )
        self.assertIn(
            NOT_FOUND.format("Nothing"), self.telnet(self.ysmay, "outfit rename Nothing=Frock")
        )
        self.assertIn("outfit rename", self.telnet(self.ysmay, "outfit rename Gala Dress"))
        self.assertIn(
            "Slot removed.",
            self.telnet(self.ysmay, "outfit removeslot Gala Dress region=torso layer=base"),
        )
        self.assertEqual(self.slots_of(outfit), [])
        self.assertIn(
            "'layer' must be one of:",
            self.telnet(self.ysmay, "outfit removeslot Gala Dress region=torso"),
        )
        self.assertIn(
            "Slot added.",
            self.telnet(
                self.ysmay,
                "outfit addslot Linen Shirt to Gala Dress region=torso layer=base",
            ),
        )
        self.assertEqual(
            self.slots_of(outfit), [(self.shirt.pk, BodyRegion.TORSO, EquipmentLayer.BASE)]
        )
        self.assertEqual(
            NOT_FOUND.format("Fur Coat"),
            self.telnet(
                self.ysmay,
                "outfit addslot Fur Coat to Gala Dress region=torso layer=base",
            ).strip(),
        )

        # Worn back by name, the room watching; undressed the same way.
        self.telnet(self.ysmay, "remove Linen Shirt")
        self.assertFalse(worn_by(self.ysmay, self.shirt))
        self.telnet(self.ysmay, "outfit wear Gala Dress")
        self.assertTold(self.hobb, "Ysmay changes into Gala Dress.")
        self.assertTrue(worn_by(self.ysmay, self.shirt))
        self.assertEqual(
            NOT_FOUND.format("999999"), self.telnet(self.ysmay, "outfit wear 999999").strip()
        )
        self.telnet(self.ysmay, "outfit undress")
        self.assertTold(self.hobb, "Ysmay undresses.")
        self.assertFalse(worn_by(self.ysmay, self.shirt))

        # Presenting needs an event that exists; deleting leaves the clothes alone.
        self.assertIn(
            "outfit present <outfit> at <event>", self.telnet(self.ysmay, "outfit present Gala")
        )
        self.assertEqual(
            NOT_FOUND.format("Nowhere"),
            self.telnet(self.ysmay, "outfit present Gala Dress at Nowhere").strip(),
        )
        self.assertIn("Outfit deleted.", self.telnet(self.ysmay, "outfit delete Gala Dress"))
        self.assertFalse(Outfit.objects.filter(pk=outfit.pk).exists())
        self.assertTrue(ItemInstance.objects.filter(pk=self.shirt.pk).exists())
        self.assertIn("outfit undress", self.telnet(self.ysmay, "outfit frobnicate"))
