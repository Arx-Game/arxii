"""Severity-scaled damage resistance at the combat damage seams (#4728)."""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CombatParticipantFactory
from world.combat.services import apply_damage_to_participant
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import (
    ConditionResistanceModifierFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.conditions.views import _aggregate_resistance_modifiers, _build_effect_lookups
from world.vitals.factories import CharacterVitalsFactory


def _apply_flat(target, amount, *, damage_type):
    """A flat blow, which toughness mitigates the way every flat amount is (#5424)."""
    return apply_damage_to_participant(target, amount, damage_type=damage_type, flat=True)


def _pc_target():
    target = CombatParticipantFactory()
    CharacterVitalsFactory(
        character_sheet=target.character_sheet,
        health=500,
        max_health=500,
        base_max_health=500,
    )
    return target, target.character_sheet.character, _apply_flat


class SeverityScaledResistanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_damage_levels()

    # An opponent's conditions are part of its toughness since #5424, and resistance counts as
    # extra levels of toughness for a player character too, so a flat blow loses a share of
    # its amount to the mitigation those levels set. The rule under test is how many points of
    # resistance a row gives (its value times the severity when it scales), and that more points
    # mean more taken off, never all of it.
    def test_scaling_row_resists_by_severity_on_the_player_character_seam(self):
        physical = DamageTypeFactory()
        smoke = ConditionTemplateFactory()
        ConditionResistanceModifierFactory(
            condition=smoke, damage_type=physical, modifier_value=10, scales_with_severity=True
        )
        dealt_by_severity = []
        for severity in (1, 3, 5):
            with self.subTest(severity=severity):
                target, character, apply = _pc_target()
                apply_condition(character, smoke, severity=severity)

                self.assertEqual(character.conditions.resistance_modifier(physical), 10 * severity)
                dealt_by_severity.append(apply(target, 50, damage_type=physical).damage_dealt)

        self.assertGreater(dealt_by_severity[0], dealt_by_severity[1])
        self.assertGreater(dealt_by_severity[1], dealt_by_severity[2])
        self.assertGreaterEqual(dealt_by_severity[2], 1)

    def test_overwhelming_damage_still_gets_through_scaled_resistance(self):
        physical = DamageTypeFactory()
        smoke = ConditionTemplateFactory()
        ConditionResistanceModifierFactory(
            condition=smoke, damage_type=physical, modifier_value=10, scales_with_severity=True
        )
        target, character, apply = _pc_target()
        apply_condition(character, smoke, severity=4)
        other, other_character, _ = _pc_target()
        apply_condition(other_character, smoke, severity=4)

        overwhelming = apply(target, 100, damage_type=physical).damage_dealt
        modest = apply(other, 50, damage_type=physical).damage_dealt

        self.assertGreater(overwhelming, modest)
        self.assertGreaterEqual(modest, 1)

    def test_flat_row_ignores_severity(self):
        physical = DamageTypeFactory()
        ward = ConditionTemplateFactory()
        ConditionResistanceModifierFactory(condition=ward, damage_type=physical, modifier_value=10)
        smoke = ConditionTemplateFactory()
        ConditionResistanceModifierFactory(
            condition=smoke, damage_type=physical, modifier_value=10, scales_with_severity=True
        )
        warded, warded_character, apply = _pc_target()
        apply_condition(warded_character, ward, severity=4)
        smoked, smoked_character, _ = _pc_target()
        apply_condition(smoked_character, smoke, severity=1)

        # A flat row of 10 gives 10 points at severity 4, the points a scaled row of 10 gives at
        # severity 1, so the same blow loses the same amount to each.
        self.assertEqual(warded_character.conditions.resistance_modifier(physical), 10)
        self.assertEqual(
            apply(warded, 50, damage_type=physical).damage_dealt,
            apply(smoked, 50, damage_type=physical).damage_dealt,
        )

    @tag("postgres")
    def test_stage_rows_scale_by_effective_severity_or_stay_flat(self):
        """PG-only: applying a staged condition uses DISTINCT ON in _build_bulk_context."""
        physical = DamageTypeFactory()
        stage = ConditionStageFactory(stage_order=1, severity_multiplier=2)
        ConditionResistanceModifierFactory(
            condition=None,
            stage=stage,
            damage_type=physical,
            modifier_value=5,
            scales_with_severity=True,
        )
        ConditionResistanceModifierFactory(
            condition=None, stage=stage, damage_type=None, modifier_value=3
        )
        target, character, apply = _pc_target()
        apply_condition(character, stage.condition, severity=2)
        instance = ConditionInstance.objects.get(target=character, condition=stage.condition)
        instance.current_stage = stage
        instance.save(update_fields=["current_stage"])
        character.conditions.invalidate()

        # Effective severity is 2 x stage multiplier 2 = 4: 5 x 4 scaled + 3 flat = 23.
        self.assertEqual(character.conditions.resistance_modifier(physical), 23)
        bare, _, _ = _pc_target()
        resisted = apply(target, 50, damage_type=physical).damage_dealt
        self.assertLess(resisted, apply(bare, 50, damage_type=physical).damage_dealt)
        self.assertGreaterEqual(resisted, 1)


class ResistanceSummaryMatchesDamageSeamTests(TestCase):
    """The conditions summary a player reads shows the resistance the damage seam applies.

    Compared oracle-to-oracle (summary vs handler), as the capability cross-reader
    tests in world/conditions/tests/test_effective_capability_value.py do.
    """

    def _summary_and_seam(self, instance, character, damage_type):
        lookups = _build_effect_lookups([instance])
        summary = _aggregate_resistance_modifiers(lookups)
        return summary.get(damage_type.name, 0), character.conditions.resistance_modifier(
            damage_type
        )

    def test_scaled_row_summary_matches_seam(self):
        physical = DamageTypeFactory()
        smoke = ConditionTemplateFactory()
        ConditionResistanceModifierFactory(
            condition=smoke, damage_type=physical, modifier_value=10, scales_with_severity=True
        )
        character = CharacterSheetFactory().character
        result = apply_condition(character, smoke, severity=4)

        summary, seam = self._summary_and_seam(result.instance, character, physical)

        self.assertEqual(seam, 40)
        self.assertEqual(summary, seam)

    @tag("postgres")
    def test_flat_stage_row_summary_matches_seam(self):
        """PG-only: applying a staged condition uses DISTINCT ON in _build_bulk_context."""
        radiant = DamageTypeFactory()
        stage = ConditionStageFactory(stage_order=1, severity_multiplier=2)
        ConditionResistanceModifierFactory(
            condition=None, stage=stage, damage_type=radiant, modifier_value=-30
        )
        character = CharacterSheetFactory().character
        apply_condition(character, stage.condition)
        instance = ConditionInstance.objects.get(target=character, condition=stage.condition)
        instance.current_stage = stage
        instance.save(update_fields=["current_stage"])
        character.conditions.invalidate()

        summary, seam = self._summary_and_seam(instance, character, radiant)

        self.assertEqual(seam, -30)
        self.assertEqual(summary, seam)
