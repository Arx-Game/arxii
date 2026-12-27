"""The SET_RELATIONSHIP_CONDITION effect: who becomes attracted to whom (#1697)."""

from datetime import timedelta
from types import SimpleNamespace

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget
from world.checks.types import ResolutionContext
from world.mechanics.effect_handlers import _set_relationship_condition
from world.relationships.factories import (
    RelationshipConditionFactory,
)
from world.relationships.models import (
    CharacterRelationship,
    TemporaryRelationshipCondition,
)


class SetRelationshipConditionEffectTests(TestCase):
    """The handler makes the effect's TARGET attracted to the actor (source=target→actor)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.actor_sheet = CharacterSheetFactory()  # the attractive one (context.character)
        cls.target_sheet = CharacterSheetFactory()  # becomes attracted (context.target)
        cls.condition = RelationshipConditionFactory(name="Attracted To")

    def _effect(self, duration=None):
        return SimpleNamespace(
            target=EffectTarget.TARGET,
            relationship_condition=self.condition,
            relationship_condition_duration=duration,
        )

    def _context(self):
        return ResolutionContext(
            character=self.actor_sheet.character, target=self.target_sheet.character
        )

    def test_handler_makes_target_attracted_to_actor(self) -> None:
        result = _set_relationship_condition(self._effect(), self._context())
        self.assertTrue(result.applied)
        # Directed: source=target (the smitten one), target=actor (the attractive one).
        rel = CharacterRelationship.objects.get(source=self.target_sheet, target=self.actor_sheet)
        self.assertIn(self.condition, list(rel.conditions.all()))

    def test_handler_temporary_duration_creates_temp_row(self) -> None:
        result = _set_relationship_condition(self._effect(timedelta(hours=3)), self._context())
        self.assertTrue(result.applied)
        self.assertTrue(
            TemporaryRelationshipCondition.objects.filter(condition=self.condition).exists()
        )

    def test_handler_skips_self_target(self) -> None:
        ctx = ResolutionContext(
            character=self.actor_sheet.character, target=self.actor_sheet.character
        )
        result = _set_relationship_condition(self._effect(), ctx)
        self.assertFalse(result.applied)
        self.assertEqual(result.skip_reason, "self_target")
