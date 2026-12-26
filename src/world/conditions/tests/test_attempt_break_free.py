"""Tests for attempt_break_free service (#2706)."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from world.checks.factories import CheckTypeFactory
from world.conditions.constants import BreakFreeMode
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.services import attempt_break_free


def _mock_check_result(success_level: int):
    """Build a mock CheckResult whose success_level property returns the given integer."""
    result = MagicMock()
    result.success_level = success_level
    # No chart outcome: the Break Free row is the default for the success level (#5353).
    result.outcome = None
    return result


class AttemptBreakFreeTest(TestCase):
    def setUp(self):
        self.check_type = CheckTypeFactory()
        self.template = ConditionTemplateFactory(
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.check_type,
            break_free_difficulty_tenths=20,
        )
        self.instance = ConditionInstanceFactory(
            condition=self.template,
            severity=5,
            is_aware=True,
        )

    @patch("world.checks.services.perform_check")
    def test_level_override_forwarded(self, mock_check):
        """level_override is forwarded to perform_check."""
        mock_check.return_value = _mock_check_result(success_level=0)
        attempt_break_free(self.instance, level_override=20)
        _, kwargs = mock_check.call_args
        self.assertEqual(kwargs.get("level_override"), 20)
