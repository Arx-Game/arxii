"""Tests for action fatigue cost pipeline."""

from django.test import TestCase
import pytest

from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.action_pipeline import execute_action_with_fatigue
from world.fatigue.constants import (
    ActionCategory,
)


class ExecuteActionBasicTests(TestCase):
    def test_invalid_effort_level_raises_value_error(self):
        """Invalid effort_level string raises ValueError."""
        with pytest.raises(ValueError):
            execute_action_with_fatigue(
                CharacterSheetFactory(), ActionCategory.PHYSICAL, 5, "invalid_effort"
            )
