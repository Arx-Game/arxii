"""Tests for dreamside perception while unconscious (#2287)."""

from django.test import TestCase

from actions.definitions.perception import LookAction
from flows.service_functions.communication import _dreamside_occupants
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import remove_condition
from world.mechanics.factories import OpensDreamsidePropertyFactory
from world.vitals.constants import (
    DREAM_ROOM_KEY,
    OPENS_DREAMSIDE_PROPERTY_NAME,
    SLEEPING_CONDITION_NAME,
    CharacterLifeState,
)
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.seeds import ensure_dream_room
from world.vitals.services import get_dream_room, perceives_dreamside


class PerceivesDreamsideTests(TestCase):
    """Unconscious relocates perception; death always wins (ghosts watch)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.vitals = CharacterVitalsFactory(character_sheet=cls.sheet)
        cls.unconscious = ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)

    def test_conscious_character_is_not_dreamside(self) -> None:
        self.assertFalse(perceives_dreamside(self.sheet))

    def test_unconscious_character_is_dreamside(self) -> None:
        ConditionInstanceFactory(target=self.sheet.character, condition=self.unconscious)
        self.assertTrue(perceives_dreamside(self.sheet))

    def test_dead_character_is_never_dreamside(self) -> None:
        ConditionInstanceFactory(target=self.sheet.character, condition=self.unconscious)
        self.vitals.life_state = CharacterLifeState.DEAD
        self.vitals.save(update_fields=["life_state"])
        self.assertFalse(perceives_dreamside(self.sheet))

    def test_none_sheet_is_not_dreamside(self) -> None:
        self.assertFalse(perceives_dreamside(None))


class SleeperNeedsAnOpeningTests(TestCase):
    """A sleeper perceives the dream side only while a condition opens it (#5381).

    The owner's rules: "A sleeper enters the dream world only with a gift for it or a
    magical condition that lets them in" (ruling 58), and "A sleeping character perceives
    the dream side only while they hold a condition marked as opening it. A gift or a
    magical effect gives that condition. An unconscious character is unchanged" (call 100).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.vitals = CharacterVitalsFactory(character_sheet=cls.sheet)
        cls.character = cls.sheet.character
        cls.sleeping = ConditionTemplateFactory(name=SLEEPING_CONDITION_NAME)
        cls.unconscious = ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)
        cls.opens = OpensDreamsidePropertyFactory()
        cls.dream_gift = ConditionTemplateFactory(name="Dreamside Test Gift")
        cls.dream_gift.properties.add(cls.opens)
        cls.plain = ConditionTemplateFactory(name="Dreamside Test Plain Condition")

    def test_the_factory_names_the_property_the_code_reads(self) -> None:
        self.assertEqual(self.opens.name, OPENS_DREAMSIDE_PROPERTY_NAME)

    def test_plain_sleep_is_not_dreamside(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)
        ConditionInstanceFactory(target=self.character, condition=self.plain)
        self.assertFalse(perceives_dreamside(self.sheet))

    def test_a_sleeper_holding_a_marked_condition_is_dreamside(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)
        ConditionInstanceFactory(target=self.character, condition=self.dream_gift)
        self.assertTrue(perceives_dreamside(self.sheet))

    def test_a_marked_condition_without_sleep_is_not_dreamside(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.dream_gift)
        self.assertFalse(perceives_dreamside(self.sheet))

    def test_the_dream_side_closes_when_the_marked_condition_ends(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)
        ConditionInstanceFactory(target=self.character, condition=self.dream_gift)
        remove_condition(self.character, self.dream_gift)
        self.assertFalse(perceives_dreamside(self.sheet))

    def test_a_suppressed_marked_condition_opens_nothing(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)
        ConditionInstanceFactory(
            target=self.character, condition=self.dream_gift, is_suppressed=True
        )
        self.assertFalse(perceives_dreamside(self.sheet))

    def test_a_mark_on_the_stage_the_condition_is_at_opens_it(self) -> None:
        staged = ConditionTemplateFactory(name="Dreamside Test Staged", has_progression=True)
        shallow = ConditionStageFactory(condition=staged, stage_order=1)
        deep = ConditionStageFactory(condition=staged, stage_order=2)
        deep.properties.add(self.opens)
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)
        instance = ConditionInstanceFactory(
            target=self.character, condition=staged, current_stage=shallow
        )
        self.assertFalse(perceives_dreamside(self.sheet))

        instance.current_stage = deep
        instance.save(update_fields=["current_stage"])
        self.assertTrue(perceives_dreamside(self.sheet))

    def test_an_unconscious_character_needs_no_marked_condition(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.unconscious)
        self.assertTrue(perceives_dreamside(self.sheet))

    def test_a_dead_sleeper_is_never_dreamside(self) -> None:
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)
        ConditionInstanceFactory(target=self.character, condition=self.dream_gift)
        self.vitals.life_state = CharacterLifeState.DEAD
        self.vitals.save(update_fields=["life_state"])
        try:
            self.assertFalse(perceives_dreamside(self.sheet))
        finally:
            # The vitals row is shared by the class and identity-mapped.
            self.vitals.life_state = CharacterLifeState.ALIVE
            self.vitals.save(update_fields=["life_state"])

    def test_a_plain_sleeper_still_hears_the_room_and_a_dreaming_one_does_not(self) -> None:
        from evennia.utils import create as evennia_create

        room = evennia_create.create_object(
            typeclass="typeclasses.rooms.Room", key="Dormitory", nohome=True
        )
        self.character.location = room
        ConditionInstanceFactory(target=self.character, condition=self.sleeping)

        self.assertEqual(_dreamside_occupants(room), [])

        ConditionInstanceFactory(target=self.character, condition=self.dream_gift)
        self.assertEqual([obj.pk for obj in _dreamside_occupants(room)], [self.character.pk])


class DreamRoomTests(TestCase):
    """Dream-room lookup and the look-substitution seam."""

    def test_unseeded_returns_none(self) -> None:
        self.assertIsNone(get_dream_room())

    def test_seeded_room_is_found(self) -> None:
        room = ensure_dream_room()
        self.assertEqual(get_dream_room().pk, room.pk)

    def test_seeded_room_description_is_the_one_look_reads(self) -> None:
        """The seed writes ObjectDisplayData, not the desc Attribute nothing renders (#4329)."""
        room = ensure_dream_room()

        self.assertIn("A shoreless gray hush", room.item_data.get_display_description())
        self.assertIsNone(room.attributes.get("desc"))

    def test_unconscious_look_shows_dream_room(self) -> None:
        from evennia.utils import create as evennia_create

        ensure_dream_room()
        sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=sheet)
        unconscious = ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)
        character = sheet.character
        waking_room = evennia_create.create_object(
            typeclass="typeclasses.rooms.Room", key="Waking Room", nohome=True
        )
        character.location = waking_room

        conscious_view = LookAction().run(actor=character, target=waking_room)
        self.assertIn("Waking Room", conscious_view.message)

        ConditionInstanceFactory(target=character, condition=unconscious)
        dream_view = LookAction().run(actor=character, target=waking_room)
        self.assertIn(DREAM_ROOM_KEY, dream_view.message)


class DreamsideMessageGateTests(TestCase):
    """Room broadcasts skip dreamside occupants; ghosts still receive."""

    def test_dreamside_occupants_excludes_only_unconscious(self) -> None:
        from evennia.utils import create as evennia_create

        room = evennia_create.create_object(
            typeclass="typeclasses.rooms.Room", key="Common Room", nohome=True
        )
        unconscious_template = ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)

        sleeper_sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=sleeper_sheet)
        sleeper = sleeper_sheet.character
        sleeper.location = room
        ConditionInstanceFactory(target=sleeper, condition=unconscious_template)

        ghost_sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=ghost_sheet, life_state=CharacterLifeState.DEAD)
        ghost = ghost_sheet.character
        ghost.location = room

        bystander_sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=bystander_sheet)
        bystander = bystander_sheet.character
        bystander.location = room

        excluded = _dreamside_occupants(room)
        self.assertEqual([obj.pk for obj in excluded], [sleeper.pk])
        self.assertNotIn(ghost.pk, [obj.pk for obj in excluded])
        self.assertNotIn(bystander.pk, [obj.pk for obj in excluded])
