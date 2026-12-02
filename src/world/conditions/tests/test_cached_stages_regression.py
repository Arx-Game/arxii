"""A condition's cached stage list follows writes to its stages."""

from __future__ import annotations

from django.test import TestCase, tag

from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory


@tag("regression")
class CachedStagesFollowStageWrites(TestCase):
    def test_a_stage_added_or_removed_after_a_read_is_seen(self) -> None:
        """Regression for #5373. The cached stage list was never cleared by a stage write."""
        template = ConditionTemplateFactory(has_progression=True)
        first = ConditionStageFactory(condition=template, stage_order=1)
        self.assertEqual(template.cached_stages, [first])

        second = ConditionStageFactory(condition=template, stage_order=2)
        self.assertEqual(template.cached_stages, [first, second])

        second.delete()
        self.assertEqual(template.cached_stages, [first])
