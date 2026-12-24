"""Two promises of the conditions services that no journey reaches.

The rest of what landing, holding and ending a condition does is in
``integration_tests/fuzz/test_holding_conditions_properties.py`` and its neighbours.
"""

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import (
    bulk_apply_conditions,
    get_all_capability_values,
)
from world.conditions.types import BulkConditionApplication


class GetAllCapabilityValuesTest(TestCase):
    """Tests for get_all_capability_values bulk function."""

    @classmethod
    def setUpTestData(cls):
        cls.target = ObjectDBFactory(db_key="TestTarget")

        seed_doubling_ladder()
        CharacterSheetFactory(character=cls.target)
        cls.movement = CapabilityTypeFactory(name="movement")
        cls.flight = CapabilityTypeFactory(name="flight")

        cls.hasted = ConditionTemplateFactory(name="hasted")
        cls.winged = ConditionTemplateFactory(name="winged")
        cls.slowed = ConditionTemplateFactory(name="slowed")

        ConditionCapabilityEffectFactory(
            condition=cls.hasted,
            capability=cls.movement,
            level_tenths=10,
        )
        ConditionCapabilityEffectFactory(
            condition=cls.winged,
            capability=cls.flight,
            level_tenths=20,
        )
        ConditionCapabilityEffectFactory(
            condition=cls.slowed,
            capability=cls.movement,
            level_tenths=-3,
        )

    def test_technique_grant_not_folded_in(self):
        """(f, #2504 CI fix) Technique grants deliberately do NOT surface here.

        ``get_all_capability_values`` is the availability oracle's bulk
        condition/baseline aggregation (consumed by
        ``world.mechanics.services._get_condition_sources``). Technique grants
        already enter the availability oracle via their own dedicated channel
        (``_get_technique_sources``, one attributed TECHNIQUE-type
        CapabilitySource per grant). Folding them in here too double-counted
        them as a second, unattributed CONDITION-type source and duplicated
        actions in ``get_available_actions`` — regression caught by
        ``test_pipeline_integration.ChallengePathTests`` in CI. The agency
        oracle (``get_effective_capability_value``) is where technique grants
        fold in for single-capability gate/requirement checks.
        """
        from world.magic.factories import (
            CharacterTechniqueFactory,
            TechniqueCapabilityGrantFactory,
            TechniqueFactory,
        )

        # Case 1: technique-only capability with zero active conditions.
        technique_only_cap = CapabilityTypeFactory(name="technique_only")
        technique = TechniqueFactory(intensity=1)
        TechniqueCapabilityGrantFactory(
            technique=technique,
            capability=technique_only_cap,
            base_value=5,
            intensity_multiplier=0,
        )
        CharacterTechniqueFactory(character=self.target.sheet_data, technique=technique)

        result = get_all_capability_values(self.target.sheet_data)
        assert technique_only_cap.id not in result

        # Case 2: technique grant alongside an existing condition total for the
        # same capability — the condition total must stand alone, unmodified.
        ConditionInstanceFactory(target=self.target, condition=self.hasted)

        weaker_technique = TechniqueFactory(intensity=1)
        TechniqueCapabilityGrantFactory(
            technique=weaker_technique,
            capability=self.movement,
            base_value=3,
            intensity_multiplier=0,
        )
        CharacterTechniqueFactory(character=self.target.sheet_data, technique=weaker_technique)

        result = get_all_capability_values(self.target.sheet_data)
        assert result == {self.movement.id: 10}


class BulkApplyConditionsTest(TestCase):
    """Tests for bulk_apply_conditions service function."""

    def test_bulk_apply_stamps_soulfray_consent(self) -> None:
        target = CharacterSheetFactory().character
        template = ConditionTemplateFactory()
        results = bulk_apply_conditions(
            [BulkConditionApplication(target=target, template=template)],
            source_character=target,
            soulfray_consented=True,
        )
        self.assertTrue(results[0].instance.soulfray_consented)
