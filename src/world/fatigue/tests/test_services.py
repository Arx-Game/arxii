"""Tests for fatigue service functions."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import SeededLevelLadderMixin
from world.fatigue.constants import (
    ActionCategory,
)
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.services import (
    attempt_endurance_check,
    attempt_power_through,
    get_fatigue_capacity,
    get_or_create_fatigue_pool,
)
from world.fatigue.tests import setup_stat as _setup_stat
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.traits.models import TraitCategory


class FatigueCapacityConfigTests(TestCase):
    """The capacity terms come from the FatigueConfig row and the level bonus lane (#5093)."""

    def setUp(self):
        FatiguePool.flush_instance_cache()
        FatigueConfig.flush_instance_cache()
        self.addCleanup(FatigueConfig.flush_instance_cache)

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        char = cls.sheet.character
        # stamina 3 and willpower 2 in stat points: 3 * 10 + 2 * 3 = 36 at the shipped terms.
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)

    def test_seeded_lanes_leave_capacity_unchanged(self):
        """The fatigue lane is not seeded: capacity is what it was before a level term."""
        seed_pool_and_cap_lanes()
        assert get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL) == 36


class AttemptEnduranceCheckTests(SeededLevelLadderMixin, TestCase):
    """Tests for attempt_endurance_check using the unified check system."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sheet = CharacterSheetFactory()

    def _setup_character(self, stamina_internal: int, willpower_internal: int, fatigue: int):
        """Set up character stats and fatigue for endurance tests."""
        char = self.sheet.character
        _setup_stat(char, "stamina", stamina_internal, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", willpower_internal, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", fatigue)
        pool.save()

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_endurance_difficulty_scales_with_fatigue(self, mock_perform_check):
        """Target difficulty should scale with fatigue percentage."""
        # Capacity = 1*10 + 1*3 = 13. fatigue=26 -> 200%
        # Normal at level 1 is 0 points. 119 percent past 81, 4 tenths of an 8-point level
        # each = 380.8, so 381.
        self._setup_character(stamina_internal=10, willpower_internal=10, fatigue=26)
        mock_perform_check.return_value = MagicMock(success_level=1)
        attempt_endurance_check(self.sheet, ActionCategory.PHYSICAL)
        call_kwargs = mock_perform_check.call_args[1]
        assert call_kwargs["target_difficulty"] == 381


class AttemptPowerThroughTests(TestCase):
    """Tests for attempt_power_through using the unified check system."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def _setup_character(self, stamina_internal: int, willpower_internal: int, fatigue: int):
        """Set up character stats and fatigue for power-through tests."""
        char = self.sheet.character
        _setup_stat(char, "stamina", stamina_internal, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", willpower_internal, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", fatigue)
        pool.save()

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_power_through_pass_when_check_succeeds(self, mock_perform_check):
        """Power through succeeds when perform_check returns positive success_level."""
        # Capacity = 3*10 + 5*3 = 45. fatigue=46 -> over_ratio = 1/45 = 0.022
        # strain_damage = max(1, int(0.022*10)) = max(1, 0) = 1
        self._setup_character(stamina_internal=30, willpower_internal=50, fatigue=46)
        mock_perform_check.return_value = MagicMock(success_level=1)
        succeeded, strain_damage = attempt_power_through(self.sheet, ActionCategory.PHYSICAL)
        assert succeeded is True
        assert strain_damage == 1

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_power_through_strain_scales_with_over_capacity(self, mock_perform_check):
        """Strain damage increases as fatigue exceeds capacity."""
        # Capacity = 1*10 + 1*3 = 13. fatigue=26 -> over_ratio = 13/13 = 1.0
        # strain_damage = max(1, int(1.0 * 10)) = 10
        self._setup_character(stamina_internal=10, willpower_internal=10, fatigue=26)
        mock_perform_check.return_value = MagicMock(success_level=1)
        _succeeded, strain_damage = attempt_power_through(self.sheet, ActionCategory.PHYSICAL)
        assert strain_damage == 10
