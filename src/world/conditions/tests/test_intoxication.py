"""The seeded intoxication content and the restoration effects (#2852).

Drinking itself is played in ``integration_tests/test_drink_and_poison_journeys.py``.
"""

from unittest.mock import MagicMock

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.intoxication_content import (
    ensure_intoxication_content,
)
from world.fatigue.services import get_or_create_fatigue_pool, recover_fatigue


class RecoverFatigueTest(TestCase):
    def test_recovers_partially_and_floors_at_zero(self):
        sheet = CharacterSheetFactory()
        pool = get_or_create_fatigue_pool(sheet)
        pool.set_current("physical", 5)
        pool.save()
        self.assertEqual(recover_fatigue(sheet, "physical", 3), 3)
        self.assertEqual(get_or_create_fatigue_pool(sheet).get_current("physical"), 2)
        self.assertEqual(recover_fatigue(sheet, "physical", 10), 2)
        self.assertEqual(get_or_create_fatigue_pool(sheet).get_current("physical"), 0)
        self.assertEqual(recover_fatigue(sheet, "physical", 10), 0)


class IntoxicationContentTest(TestCase):
    def test_seed_creates_staged_intoxicated_and_hungover(self):
        from world.conditions.models import ConditionTemplate

        ensure_intoxication_content()
        intoxicated = ConditionTemplate.objects.get(name="Intoxicated")
        self.assertEqual(intoxicated.stages.count(), 4)
        hungover = ConditionTemplate.objects.get(name="Hungover")
        self.assertFalse(hungover.stages.exists())

    def test_hungover_carries_the_willpower_penalty(self):
        """The #2845 moon impairment predicate reads exactly this row."""
        from world.conditions.models import ConditionModifierEffect, ConditionTemplate
        from world.traits.factories import TraitFactory
        from world.traits.models import TraitType

        TraitFactory(name="willpower", trait_type=TraitType.STAT)
        ensure_intoxication_content()
        hungover = ConditionTemplate.objects.get(name="Hungover")
        effect = ConditionModifierEffect.objects.get(condition=hungover)
        self.assertLess(effect.value, 0)
        self.assertEqual(effect.modifier_target.name, "willpower")


class RestorationEffectHandlerTest(TestCase):
    def _effect(self, **kwargs):
        effect = MagicMock()
        for key, value in kwargs.items():
            setattr(effect, key, value)
        effect.target = "self"
        return effect

    def _context(self, character):
        context = MagicMock()
        context.character = character
        context.target = None
        return context

    def test_restore_fatigue_effect_recovers(self):
        from world.mechanics.effect_handlers import _restore_fatigue

        sheet = CharacterSheetFactory()
        pool = get_or_create_fatigue_pool(sheet)
        pool.set_current("physical", 4)
        pool.save()
        effect = self._effect(fatigue_amount=3, fatigue_category="physical")
        applied = _restore_fatigue(effect, self._context(sheet.character))
        self.assertTrue(applied.applied)
        self.assertEqual(get_or_create_fatigue_pool(sheet).get_current("physical"), 1)

    def test_restore_anima_clamps_to_maximum(self):
        from world.magic.models.anima import CharacterAnima
        from world.mechanics.effect_handlers import _restore_anima

        sheet = CharacterSheetFactory()
        CharacterAnima.objects.update_or_create(
            character=sheet, defaults={"current": 8, "maximum": 10}
        )
        effect = self._effect(anima_amount=5)
        applied = _restore_anima(effect, self._context(sheet.character))
        self.assertTrue(applied.applied)
        self.assertEqual(CharacterAnima.objects.get(character=sheet).current, 10)


class SubstanceLaddersTest(TestCase):
    """Dusted/Hazed (#2862): the intoxicant override + pass-out ladder gate."""

    @classmethod
    def setUpTestData(cls):
        ensure_intoxication_content()

    def setUp(self):
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character

    def test_seed_creates_the_drug_ladders(self):
        from world.conditions.models import ConditionTemplate

        dusted = ConditionTemplate.objects.get(name="Dusted")
        hazed = ConditionTemplate.objects.get(name="Hazed")
        self.assertEqual(dusted.stages.count(), 4)
        self.assertEqual(hazed.stages.count(), 2)
