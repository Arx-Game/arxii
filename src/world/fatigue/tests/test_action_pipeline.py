"""Tests for action fatigue cost pipeline."""

from django.test import TestCase
import pytest

from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.action_pipeline import execute_action_with_fatigue
from world.fatigue.constants import ActionCategory, EffortLevel


class ExecuteActionBasicTests(TestCase):
    def test_invalid_effort_level_raises_value_error(self):
        """Invalid effort_level string raises ValueError."""
        with pytest.raises(ValueError):
            execute_action_with_fatigue(
                CharacterSheetFactory(), ActionCategory.PHYSICAL, 5, "invalid_effort"
            )

    def test_action_without_check_fn(self):
        """Action without check_fn still applies fatigue and returns None check_result."""
        result = execute_action_with_fatigue(
            CharacterSheetFactory(), ActionCategory.PHYSICAL, 5, EffortLevel.MEDIUM
        )
        assert result.check_result is None
        assert result.fatigue_applied == 5
