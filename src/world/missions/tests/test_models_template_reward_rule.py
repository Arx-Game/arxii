"""Tests for ``MissionTemplate.reward_group_rule`` (Phase 4, Task 4.0).

The field is the multi-participant payout-split *authoring knob* only;
the actual reward distribution-by-rule is Phase 5. Here we only assert the
field defaults to ALL_EQUAL.
"""

from django.test import TestCase

from world.missions.constants import RewardGroupRule
from world.missions.factories import MissionTemplateFactory


class RewardGroupRuleFieldTests(TestCase):
    """Field default."""

    def test_default_is_all_equal(self) -> None:
        template = MissionTemplateFactory(name="rgr-default")
        template.refresh_from_db()
        self.assertEqual(template.reward_group_rule, RewardGroupRule.ALL_EQUAL)
