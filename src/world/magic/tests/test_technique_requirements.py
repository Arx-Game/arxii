"""Tests for TechniqueCapabilityRequirement model and technique_performable service."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition
from world.magic.factories import (
    TechniqueCapabilityRequirementFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import TechniqueCapabilityRequirement
from world.magic.services.capability_requirements import (
    performable_techniques,
    technique_performable,
)


class TechniqueCapabilityRequirementModelTests(TestCase):
    def test_default_minimum_value_is_one(self) -> None:
        tech = TechniqueFactory()
        cap = CapabilityTypeFactory(name="awareness")
        req = TechniqueCapabilityRequirement.objects.create(technique=tech, capability=cap)
        self.assertEqual(req.minimum_value, 1)


class TechniquePerformableTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        cls.character = CharacterSheetFactory().character
        CharacterSheetFactory(character=cls.character)
        cls.awareness = CapabilityTypeFactory(name="awareness", innate_level_tenths=10)
        cls.movement = CapabilityTypeFactory(name="movement", innate_level_tenths=10)
        cls.spell = TechniqueFactory(name="Mind Spike")
        TechniqueCapabilityRequirementFactory(technique=cls.spell, capability=cls.awareness)
        cls.charge = TechniqueFactory(name="Charge")
        TechniqueCapabilityRequirementFactory(technique=cls.charge, capability=cls.movement)

    def test_unimpaired_can_perform(self) -> None:
        self.assertTrue(technique_performable(self.character.sheet_data, self.spell))
        self.assertTrue(technique_performable(self.character.sheet_data, self.charge))

    def test_immobilized_keeps_consciousness_technique(self) -> None:
        immob = ConditionTemplateFactory(name="Immobilized")
        ConditionCapabilityEffectFactory(
            condition=immob, capability=self.movement, level_tenths=-100
        )
        apply_condition(self.character, immob)
        self.assertTrue(technique_performable(self.character.sheet_data, self.spell))
        self.assertFalse(technique_performable(self.character.sheet_data, self.charge))

    def test_single_and_batched_rule_agree(self) -> None:
        """``technique_performable`` and ``performable_techniques`` answer as one rule."""
        immob = ConditionTemplateFactory(name="Immobilized")
        ConditionCapabilityEffectFactory(
            condition=immob, capability=self.movement, level_tenths=-100
        )
        apply_condition(self.character, immob)
        sheet = self.character.sheet_data
        batched = performable_techniques(sheet, [self.spell, self.charge])
        self.assertEqual(batched, [self.spell])
        for technique in (self.spell, self.charge):
            self.assertEqual(technique_performable(sheet, technique), technique in batched)

    def test_no_sheet_is_not_performable(self) -> None:
        self.assertFalse(technique_performable(None, self.spell))
        self.assertEqual(performable_techniques(None, [self.spell]), [])

    def test_unconscious_blocks_awareness_technique(self) -> None:
        ko = ConditionTemplateFactory(name="Unconscious")
        ConditionCapabilityEffectFactory(condition=ko, capability=self.awareness, level_tenths=-100)
        apply_condition(self.character, ko)
        self.assertFalse(technique_performable(self.character.sheet_data, self.spell))
