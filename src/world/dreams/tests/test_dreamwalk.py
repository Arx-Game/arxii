"""Tests for DreamwalkAction and the escape lever (#2290)."""

from django.test import TestCase, override_settings

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.services import create_character_with_sheet
from world.conditions.models import ConditionTemplate
from world.conditions.services import apply_condition
from world.relationships.models import CharacterRelationship
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.factories import grant_dreamside_opening
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class DreamwalkActionTests(TestCase):
    """Tests for DreamwalkAction and the escape lever.

    ``ensure_sleeping_condition``/``ensure_foundational_capabilities`` gate their
    ConditionTemplate/CapabilityType creation behind SEED_SAMPLE_CONTENT (#2698) —
    this test drives the real Sleeping condition through the dreamwalk service.
    """

    def setUp(self):
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()

        self.char_room = ObjectDBFactory(db_key="Char Room")
        self.target_room = ObjectDBFactory(db_key="Target Room")
        self.char, self.sheet, _ = create_character_with_sheet(
            character_key="Dreamwalker",
            primary_persona_name="Dreamwalker",
        )
        self.target_char, self.target_sheet, _ = create_character_with_sheet(
            character_key="Target",
            primary_persona_name="Target",
        )
        # Place them in different rooms
        self.char.location = self.char_room
        self.char.save()
        self.target_char.location = self.target_room
        self.target_char.save()
        self.template = ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        apply_condition(target=self.char, condition=self.template)
        apply_condition(target=self.target_char, condition=self.template)
        # Both are dreaming: a sleeper needs a condition that opens the dream side (#5381).
        grant_dreamside_opening(self.char)
        grant_dreamside_opening(self.target_char)

    def test_dreamwalk_rejects_no_thread(self):
        from actions.definitions.dreams import DreamwalkAction

        result = DreamwalkAction().run(self.char, target=self.target_char)
        assert not result.success
        assert "bond" in result.message.lower()

    def test_dreamwalk_rejects_when_not_dreaming(self):
        from actions.definitions.dreams import DreamwalkAction
        from world.conditions.services import remove_condition

        remove_condition(self.char, self.template)
        result = DreamwalkAction().run(self.char, target=self.target_char)
        assert not result.success
        assert "dream" in result.message.lower()

    def test_dreamwalk_rejects_a_sleeper_whose_opening_has_ended(self):
        """Asleep, but no longer holding a condition that opens the dream side (#5381)."""
        from actions.definitions.dreams import DreamwalkAction
        from world.conditions.models import ConditionTemplate
        from world.conditions.services import remove_condition
        from world.vitals.factories import DREAMSIDE_OPENING_TEST_CONDITION_NAME

        opening = ConditionTemplate.objects.get(name=DREAMSIDE_OPENING_TEST_CONDITION_NAME)
        remove_condition(self.target_char, opening)
        result = DreamwalkAction().run(self.char, target=self.target_char)
        assert not result.success
        assert "not dreaming" in result.message.lower()

    def test_dreamwalk_rejects_target_not_dreaming(self):
        from actions.definitions.dreams import DreamwalkAction
        from world.conditions.services import remove_condition

        remove_condition(self.target_char, self.template)
        result = DreamwalkAction().run(self.char, target=self.target_char)
        assert not result.success
        assert "not dreaming" in result.message.lower() or "dream" in result.message.lower()

    def test_dreamwalk_resolves_plain_int_target(self):
        """The web dispatcher sends ``target`` as a bare pk int, never an
        ObjectDB (#3003 finding 1) — ``_resolve_registry_kwargs`` only
        resolves ``<field>_id``-named kwargs, so ``execute()`` must resolve
        a plain int itself. This is the regression test
        ``src/actions/CLAUDE.md`` requires: call ``.run()`` with a plain int,
        not a mock, not a pre-resolved object.
        """
        from actions.definitions.dreams import DreamwalkAction

        CharacterRelationship.objects.create(
            source=self.sheet,
            target=self.target_sheet,
            is_soul_tether=True,
        )

        result = DreamwalkAction().run(self.char, target=self.target_char.pk)
        assert result.success, result.message

    def test_dreamwalk_plain_int_target_not_found(self):
        """An int that resolves to no object collapses to the same
        not-found message as an unresolvable sheet — no new failure mode."""
        from actions.definitions.dreams import DreamwalkAction

        result = DreamwalkAction().run(self.char, target=999999999)
        assert not result.success
        assert result.message == "You cannot find that person in the dream."
