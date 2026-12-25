"""Tests for settle_round_effects (#4120)."""

from django.test import TestCase
from django.utils import timezone

from world.areas.positioning.constants import PLUMMETING_SEED_TEMPLATE_NAME
from world.conditions.constants import BLEED_OUT_SEED_TEMPLATE_NAME, DurationType
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.services import (
    settle_round_effects,
)
from world.vitals.peril_designations import designate_unset_peril_conditions


class SettleRoundEffectsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.rounds_template = ConditionTemplateFactory(
            name="Settle Poison", default_duration_type=DurationType.ROUNDS
        )

    def test_resolved_rows_skipped(self):
        inst = ConditionInstanceFactory(
            condition=self.rounds_template, rounds_remaining=3, resolved_at=timezone.now()
        )
        self.assertEqual(settle_round_effects([inst.target]), [])
        inst.refresh_from_db()
        self.assertEqual(inst.rounds_remaining, 3)

    def test_acute_peril_rows_keep_their_scene_round_count(self):
        """Bleeding Out and Plummeting stay ROUNDS rows for the scene-round hand-off."""
        for name in (BLEED_OUT_SEED_TEMPLATE_NAME, PLUMMETING_SEED_TEMPLATE_NAME):
            with self.subTest(name=name):
                template = ConditionTemplateFactory(
                    name=name, default_duration_type=DurationType.ROUNDS
                )
                if name == BLEED_OUT_SEED_TEMPLATE_NAME:
                    designate_unset_peril_conditions(bleed_out=template)
                else:
                    designate_unset_peril_conditions(plummeting=template)
                peril = ConditionInstanceFactory(condition=template, rounds_remaining=2)
                ordinary = ConditionInstanceFactory(
                    condition=self.rounds_template,
                    rounds_remaining=2,
                    target=peril.target,
                )
                settled = settle_round_effects([peril.target])
                self.assertEqual(settled, [ordinary])
                peril.refresh_from_db()
                self.assertEqual(peril.rounds_remaining, 2)
                self.assertIsNone(peril.expires_at)
                ordinary.refresh_from_db()
                self.assertIsNone(ordinary.rounds_remaining)
                self.assertIsNotNone(ordinary.expires_at)
