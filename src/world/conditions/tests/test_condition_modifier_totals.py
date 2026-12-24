"""condition_modifier_totals_by_sheet parity with get_condition_modifier_total (#4090)."""

from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import (
    condition_modifier_totals_by_sheet,
)
from world.mechanics.factories import ModifierTargetFactory


class ConditionModifierTotalsBySheetTests(TestCase):
    def setUp(self) -> None:
        self.target = ModifierTargetFactory(name="TotalsTestTarget")
        self.sheet_a = CharacterSheetFactory()
        self.sheet_b = CharacterSheetFactory()
        self.template = ConditionTemplateFactory(name="TotalsTestCondition")
        ConditionModifierEffectFactory(
            condition=self.template,
            modifier_target=self.target,
            value=20,
            scales_with_severity=True,
        )

    def test_suppressed_and_expired_instances_do_not_count(self) -> None:
        ConditionInstanceFactory(
            target=self.sheet_a.character, condition=self.template, is_suppressed=True
        )
        timed = ConditionTemplateFactory(
            name="TotalsTimedCondition", default_duration_type=DurationType.INGAME_TIME
        )
        ConditionModifierEffectFactory(condition=timed, modifier_target=self.target, value=30)
        ConditionInstanceFactory(
            target=self.sheet_b.character,
            condition=timed,
            expires_at=timezone.now() - timedelta(minutes=5),
        )
        totals = condition_modifier_totals_by_sheet([self.sheet_a.pk, self.sheet_b.pk], self.target)
        self.assertEqual(totals, {})

    def test_query_count_is_fixed(self) -> None:
        for _ in range(3):
            sheet = CharacterSheetFactory()
            ConditionInstanceFactory(target=sheet.character, condition=self.template)
        ids = list(CharacterSheet.objects.values_list("pk", flat=True))
        with self.assertNumQueries(2):
            condition_modifier_totals_by_sheet(ids, self.target)

    def test_empty_input_runs_no_query(self) -> None:
        with self.assertNumQueries(0):
            self.assertEqual(condition_modifier_totals_by_sheet([], self.target), {})

    def test_read_does_not_sweep_expired_ingame_time_instance(self) -> None:
        """A pure read must never tear down an expired row (F2) — that's a writer's job."""
        timed = ConditionTemplateFactory(
            name="TotalsExpirySweepCondition", default_duration_type=DurationType.INGAME_TIME
        )
        ConditionModifierEffectFactory(condition=timed, modifier_target=self.target, value=30)
        expired = ConditionInstanceFactory(
            target=self.sheet_b.character,
            condition=timed,
            expires_at=timezone.now() - timedelta(minutes=5),
        )
        condition_modifier_totals_by_sheet([self.sheet_b.pk], self.target)
        self.assertTrue(ConditionInstance.objects.filter(pk=expired.pk).exists())
