"""Tests for exhaustion strain -> health damage wiring (#520 Phase 5)."""

from __future__ import annotations

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.models import DamageType
from world.fatigue.constants import EXHAUSTION_DAMAGE_TYPE_NAME
from world.fatigue.services import (
    apply_exhaustion_damage,
    tick_fatigue_collapse_for_targets,
)
from world.vitals.factories import CharacterVitalsFactory


class ApplyExhaustionDamageTests(TestCase):
    """apply_exhaustion_damage decrements health and routes through the damage pipeline."""

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.vitals = CharacterVitalsFactory(
            character_sheet=cls.sheet, health=100, max_health=100, base_max_health=100
        )

    def test_authors_exhaustion_damage_type(self):
        """The 'exhaustion' DamageType is created on demand (get_or_create)."""
        self.assertFalse(DamageType.objects.filter(name=EXHAUSTION_DAMAGE_TYPE_NAME).exists())
        apply_exhaustion_damage(self.sheet, 3)
        self.assertTrue(DamageType.objects.filter(name=EXHAUSTION_DAMAGE_TYPE_NAME).exists())

    def test_zero_or_negative_amount_is_noop(self):
        """Non-positive strain leaves health untouched."""
        apply_exhaustion_damage(self.sheet, 0)
        apply_exhaustion_damage(self.sheet, -5)
        self.vitals.refresh_from_db()
        self.assertEqual(self.vitals.health, 100)


class ApplyExhaustionDamageNoVitalsTests(TestCase):
    """A sheet without vitals is skipped gracefully (mirrors _deal_damage)."""

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_missing_vitals_is_noop(self):
        """No CharacterVitals row -> no crash, no damage."""
        apply_exhaustion_damage(self.sheet, 5)  # must not raise


class RoundResolutionCollapseTriggerTests(TestCase):
    """Non-cast over-capacity collapse skips what is not tracked for fatigue."""

    def test_empty_targets_is_noop(self):
        """No participants -> no collapse evaluation (AFK-safety primitive)."""
        tick_fatigue_collapse_for_targets([])  # must not raise

    def test_non_character_target_is_skipped(self):
        """A round target with no traits handler (NPC/object) is skipped, not crashed."""

        bare = ObjectDBFactory(db_key="NPC-prop")
        CharacterVitalsFactory(
            character_sheet=CharacterSheetFactory(character=bare),
            health=100,
            max_health=100,
            base_max_health=100,
        )
        tick_fatigue_collapse_for_targets([bare])  # must not raise
