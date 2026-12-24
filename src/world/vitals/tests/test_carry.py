"""Carrying + robbing unconscious bodies (#2852). SQLite tier — consciousness
is patched at the ``can_act`` seam rather than applying PG-only conditions."""

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.vitals.carry_services import (
    CarryError,
    pick_up_body,
)


def _conscious_only(*sheets):
    """Patch can_act to be True only for the given sheets."""
    pks = {s.pk for s in sheets}
    return patch(
        "world.vitals.services.can_act",
        side_effect=lambda sheet: sheet is not None and sheet.pk in pks,
    )


class PickUpBodyTest(TestCase):
    def setUp(self):
        self.room = RoomProfileFactory().objectdb
        self.carrier_sheet = CharacterSheetFactory()
        self.carrier = self.carrier_sheet.character
        self.carrier.location = self.room
        self.target_sheet = CharacterSheetFactory()
        self.target = self.target_sheet.character
        self.target.location = self.room

    def test_one_body_per_carrier(self):
        third_sheet = CharacterSheetFactory()
        third_sheet.character.location = self.room
        with (
            _conscious_only(self.carrier_sheet),
            patch(
                "world.vitals.carry_services._consent_blocks_body_handling",
                return_value=False,
            ),
        ):
            pick_up_body(self.carrier, self.target)
            with self.assertRaises(CarryError):
                pick_up_body(self.carrier, third_sheet.character)


class RobUnconsciousTest(TestCase):
    def test_unconscious_holder_items_become_steal_reachable(self):
        from flows.service_functions.inventory import _unconscious_holder_reachable
        from world.items.factories import ItemInstanceFactory

        room = RoomProfileFactory().objectdb
        thief_sheet = CharacterSheetFactory()
        thief = thief_sheet.character
        thief.location = room
        victim_sheet = CharacterSheetFactory()
        victim = victim_sheet.character
        victim.location = room
        from evennia import create_object

        obj = create_object("typeclasses.objects.Object", key="coin pouch", nohome=True)
        obj.location = victim
        instance = ItemInstanceFactory(holder_character_sheet=victim_sheet, game_object=obj)

        class _State:
            obj = thief

        class _ItemState:
            pass

        item_state = _ItemState()
        item_state.instance = instance
        with _conscious_only(thief_sheet):
            self.assertTrue(_unconscious_holder_reachable(_State(), item_state))
        with _conscious_only(thief_sheet, victim_sheet):
            self.assertFalse(_unconscious_holder_reachable(_State(), item_state))

    def test_worn_gear_stays_unreachable(self):
        from flows.service_functions.inventory import _unconscious_holder_reachable
        from world.items.factories import ItemInstanceFactory
        from world.items.models import EquippedItem

        room = RoomProfileFactory().objectdb
        thief_sheet = CharacterSheetFactory()
        thief = thief_sheet.character
        thief.location = room
        victim_sheet = CharacterSheetFactory()
        victim = victim_sheet.character
        victim.location = room
        from evennia import create_object

        obj = create_object("typeclasses.objects.Object", key="worn cloak", nohome=True)
        obj.location = victim
        instance = ItemInstanceFactory(holder_character_sheet=victim_sheet, game_object=obj)
        EquippedItem.objects.create(
            character=victim_sheet,
            item_instance=instance,
            body_region="torso",
            equipment_layer="base",
        )

        class _State:
            obj = thief

        class _ItemState:
            pass

        item_state = _ItemState()
        item_state.instance = instance
        with _conscious_only(thief_sheet):
            self.assertFalse(_unconscious_holder_reachable(_State(), item_state))
