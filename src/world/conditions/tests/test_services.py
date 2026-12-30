"""Two promises of the conditions services that no journey reaches.

The rest of what landing, holding and ending a condition does is in
``integration_tests/fuzz/test_holding_conditions_properties.py`` and its neighbours.
"""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.conditions.constants import (
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
)
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCheckModifierFactory,
    ConditionConditionInteractionFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import (
    ConditionInstance,
)
from world.conditions.services import (
    bulk_apply_conditions,
    get_all_capability_values,
    get_check_modifier,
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

    @classmethod
    def setUpTestData(cls):
        cls.target1 = CharacterFactory(db_key="bulk_t1")
        cls.target2 = CharacterFactory(db_key="bulk_t2")
        cls.template1 = ConditionTemplateFactory(name="Burn")
        cls.template2 = ConditionTemplateFactory(name="Poison")

    def test_interaction_removal_visible_to_subsequent_iterations(self):
        """C1 regression: if applying A removes condition X via interaction,
        applying B in the same batch should not see X as active."""

        existing_cond = ConditionTemplateFactory(name="ExistingCond")
        ConditionInstanceFactory(target=self.target1, condition=existing_cond)

        # template1 removes existing_cond on application
        ConditionConditionInteractionFactory(
            condition=self.template1,
            other_condition=existing_cond,
            trigger=ConditionInteractionTrigger.ON_SELF_APPLIED,
            outcome=ConditionInteractionOutcome.REMOVE_OTHER,
        )

        # existing_cond would prevent template2 — but it should be gone
        ConditionConditionInteractionFactory(
            condition=existing_cond,
            other_condition=self.template2,
            trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
            outcome=ConditionInteractionOutcome.PREVENT_OTHER,
        )

        results = bulk_apply_conditions(
            [
                BulkConditionApplication(target=self.target1, template=self.template1),
                BulkConditionApplication(target=self.target1, template=self.template2),
            ],
        )
        # template1 succeeds and removes existing_cond
        assert results[0].success is True
        assert existing_cond in results[0].removed_conditions
        # template2 should NOT be prevented (existing_cond was removed)
        assert results[1].success is True

    def test_duplicate_pair_stacks_instead_of_creating_duplicate(self):
        """C2 regression: same (target, template) twice should stack/refresh,
        not create two separate instances."""

        stackable = ConditionTemplateFactory(
            name="Stackable",
            max_stacks=5,
        )
        results = bulk_apply_conditions(
            [
                BulkConditionApplication(target=self.target1, template=stackable),
                BulkConditionApplication(target=self.target1, template=stackable),
            ],
        )
        assert results[0].success is True
        assert results[1].success is True
        # Should be one instance with 2 stacks, not two instances
        assert (
            ConditionInstance.objects.filter(
                target=self.target1,
                condition=stackable,
            ).count()
            == 1
        )
        instance = ConditionInstance.objects.get(
            target=self.target1,
            condition=stackable,
        )
        assert instance.stacks == 2

    def test_suppressed_conditions_ignored_in_bulk(self):
        """C3 regression: suppressed conditions should not participate
        in prevention checks during bulk application."""

        blocker = ConditionTemplateFactory(name="SuppressedBlocker")
        ConditionInstanceFactory(
            target=self.target1,
            condition=blocker,
            is_suppressed=True,
        )
        ConditionConditionInteractionFactory(
            condition=blocker,
            other_condition=self.template1,
            trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
            outcome=ConditionInteractionOutcome.PREVENT_OTHER,
        )

        results = bulk_apply_conditions(
            [BulkConditionApplication(target=self.target1, template=self.template1)],
        )
        # Should NOT be prevented — blocker is suppressed
        assert results[0].success is True

    def test_removed_condition_not_resurrected_by_later_apply(self):
        """M1 regression: if interaction removes B, and B is also being
        applied later in the batch, it should create a fresh instance
        rather than .save() on the deleted one."""
        wet = ConditionTemplateFactory(name="Wet")
        burning = ConditionTemplateFactory(name="Burning")

        # target1 already has burning
        ConditionInstanceFactory(target=self.target1, condition=burning)

        # wet removes burning on application
        ConditionConditionInteractionFactory(
            condition=wet,
            other_condition=burning,
            trigger=ConditionInteractionTrigger.ON_SELF_APPLIED,
            outcome=ConditionInteractionOutcome.REMOVE_OTHER,
        )

        results = bulk_apply_conditions(
            [
                BulkConditionApplication(target=self.target1, template=wet),
                BulkConditionApplication(target=self.target1, template=burning),
            ],
        )
        # wet succeeds and removes existing burning
        assert results[0].success is True
        assert burning in results[0].removed_conditions
        # burning re-applied as a fresh instance (not the deleted one)
        assert results[1].success is True
        assert results[1].instance is not None
        assert (
            ConditionInstance.objects.filter(
                target=self.target1,
                condition=burning,
            ).count()
            == 1
        )

    def test_intra_batch_interaction_detected(self):
        """M2 regression: if both A and B are new in the batch, and A
        has an interaction with B, it should be detected."""
        fire = ConditionTemplateFactory(name="FireNew")
        ice = ConditionTemplateFactory(name="IceNew")

        # fire removes ice on application (self-applied trigger)
        ConditionConditionInteractionFactory(
            condition=ice,
            other_condition=fire,
            trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
            outcome=ConditionInteractionOutcome.REMOVE_SELF,
        )

        # Apply ice first, then fire — fire should trigger ice removal
        results = bulk_apply_conditions(
            [
                BulkConditionApplication(target=self.target1, template=ice),
                BulkConditionApplication(target=self.target1, template=fire),
            ],
        )
        assert results[0].success is True  # ice applied
        assert results[1].success is True  # fire applied, removes ice
        assert ice in results[1].removed_conditions
        # Only fire should remain
        remaining = ConditionInstance.objects.filter(target=self.target1)
        assert remaining.count() == 1
        assert remaining.first().condition == fire


class GetCheckModifierTest(TestCase):
    """Tests for get_check_modifier service function."""

    @classmethod
    def setUpTestData(cls):
        cls.target = ObjectDBFactory(db_key="TestTarget")

        CharacterSheetFactory(character=cls.target)
        cls.combat_attack = CheckTypeFactory(name="combat-attack")

        cls.frightened = ConditionTemplateFactory(name="frightened")
        cls.empowered = ConditionTemplateFactory(name="empowered")

        # Frightened gives -20 to combat attack
        ConditionCheckModifierFactory(
            condition=cls.frightened,
            check_type=cls.combat_attack,
            modifier_value=-20,
        )

        # Empowered gives +15 to combat attack
        ConditionCheckModifierFactory(
            condition=cls.empowered,
            check_type=cls.combat_attack,
            modifier_value=15,
        )

    def test_check_modifier_staged_and_scaling_does_not_double_apply(self):
        """Regression (#782): a staged + severity-scaled check modifier must scale
        once. effective_severity already folds in the stage multiplier, so the two
        independent `if`s double-applied it (severity_multiplier squared)."""
        staged = ConditionTemplateFactory(name="staged-scaling")
        stage = ConditionStageFactory(condition=staged, severity_multiplier=2)
        ConditionCheckModifierFactory(
            condition=staged,
            check_type=self.combat_attack,
            modifier_value=-5,
            scales_with_severity=True,
        )
        instance = ConditionInstanceFactory(
            target=self.target, condition=staged, severity=3, current_stage=stage
        )

        # effective_severity = 3 * 2 = 6; correct total = -5 * 6 = -30 tenths (not -60):
        # three ranks, 8 points each at level 1.
        assert instance.effective_severity == 6
        result = get_check_modifier(self.target.sheet_data, self.combat_attack)
        assert result.total_modifier == -24
