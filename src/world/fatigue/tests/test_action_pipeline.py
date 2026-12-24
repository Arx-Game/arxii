"""Tests for action fatigue cost pipeline."""

from unittest.mock import patch

from django.test import TestCase
import pytest

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import make_check_result
from world.fatigue.action_pipeline import execute_action_with_fatigue
from world.fatigue.constants import (
    EFFORT_COST_MULTIPLIER,
    ActionCategory,
    EffortLevel,
    FatigueZone,
)
from world.fatigue.models import FatiguePool
from world.fatigue.services import get_or_create_fatigue_pool
from world.fatigue.tests import setup_stat as _setup_stat
from world.traits.models import TraitCategory


class ExecuteActionBasicTests(TestCase):
    """Tests for basic fatigue application through the action pipeline."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        char = cls.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)

    def test_action_applies_fatigue_cost(self):
        """Medium effort applies full fatigue cost."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.MEDIUM
        )
        assert result.fatigue_applied == 10

        pool = get_or_create_fatigue_pool(self.sheet)
        assert pool.get_current("physical") == 10

    def test_very_low_applies_reduced_cost(self):
        """Very low effort applies 10% fatigue cost (min 1)."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.VERY_LOW
        )
        expected = max(1, int(10 * EFFORT_COST_MULTIPLIER[EffortLevel.VERY_LOW]))
        assert result.fatigue_applied == expected

    def test_low_applies_half_cost(self):
        """Low effort applies 50% fatigue cost."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.LOW
        )
        assert result.fatigue_applied == 5

    def test_high_applies_double_cost(self):
        """High effort applies 200% fatigue cost."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.HIGH
        )
        assert result.fatigue_applied == 20

    def test_extreme_applies_triple_plus_cost(self):
        """Extreme effort applies 350% fatigue cost."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.EXTREME
        )
        assert result.fatigue_applied == 35

    def test_action_without_check_fn(self):
        """Action without check_fn still applies fatigue and returns None check_result."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.MEDIUM
        )
        assert result.check_result is None
        assert result.fatigue_applied == 5

    def test_action_with_check_fn(self):
        """Action with check_fn passes effort modifier and fatigue penalty."""
        captured_args = {}
        fixed = make_check_result(0)

        def mock_check(effort_mod, fatigue_pen):
            captured_args["effort_mod"] = effort_mod
            captured_args["fatigue_pen"] = fatigue_pen
            return fixed

        result = execute_action_with_fatigue(
            self.sheet,
            ActionCategory.PHYSICAL,
            5,
            EffortLevel.EXTREME,
            check_fn=mock_check,
        )
        assert result.check_result is fixed
        assert captured_args["effort_mod"] == 4  # EXTREME modifier
        assert captured_args["fatigue_pen"] == 0  # FRESH zone, no penalty

    def test_pipeline_does_not_award_development(self):
        """#3039: the pipeline no longer calls award_check_development itself —

        that now happens inside perform_check. A check_fn's return value is
        never inspected for a check_type, so level_ups is always empty here,
        even with a real check_fn and EFFORT levels that would earn dp.
        """
        fixed = make_check_result(0)

        result = execute_action_with_fatigue(
            self.sheet,
            ActionCategory.PHYSICAL,
            5,
            EffortLevel.EXTREME,
            check_fn=lambda *_args: fixed,
        )
        assert result.level_ups == []

    def test_result_contains_effort_level(self):
        """ActionResult includes the effort level used."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.VERY_LOW
        )
        assert result.effort_level == EffortLevel.VERY_LOW

    def test_result_contains_fatigue_zone(self):
        """ActionResult includes fatigue zone after cost applied."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.MEDIUM
        )
        assert result.fatigue_zone == FatigueZone.FRESH

    def test_invalid_effort_level_raises_value_error(self):
        """Invalid effort_level string raises ValueError."""
        with pytest.raises(ValueError):
            execute_action_with_fatigue(self.sheet, ActionCategory.PHYSICAL, 5, "invalid_effort")


class ExecuteActionCollapseTests(TestCase):
    """Tests for collapse risk through the action pipeline."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        char = cls.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)

    def _set_near_overexerted(self):
        """Put character near overexerted threshold. Capacity = 36, 81% = ~29."""
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 28)
        pool.save()

    def test_collapse_triggers_at_overexerted_with_high(self):
        """High effort triggers collapse when action pushes into overexerted zone."""
        self._set_near_overexerted()
        # Adding 10 (5 * 2.0) -> 38, which is >100% of 36 capacity = exhausted
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.HIGH
        )
        assert result.collapse_triggered is True

    def test_medium_no_collapse_when_overexerted(self):
        """Medium effort does not trigger collapse when only overexerted (< 100%)."""
        self._set_near_overexerted()
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.MEDIUM
        )
        assert result.collapse_triggered is False
        assert result.collapsed is False

    def test_medium_triggers_collapse_when_exhausted(self):
        """Medium effort DOES trigger collapse when action pushes into EXHAUSTED zone (100%+)."""
        # Capacity = 3*10 + 2*3 = 36. Set fatigue to 35 so adding 5 -> 40 (111% = EXHAUSTED)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 35)
        pool.save()

        with patch("world.fatigue.services.attempt_endurance_check", return_value=True):
            result = execute_action_with_fatigue(
                self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.MEDIUM
            )
        assert result.collapse_triggered is True
        assert result.fatigue_zone == FatigueZone.EXHAUSTED

    def test_very_low_never_triggers_collapse(self):
        """Very low effort never triggers collapse even when overexerted."""
        self._set_near_overexerted()
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.VERY_LOW
        )
        assert result.collapse_triggered is False
        assert result.collapsed is False

    def test_low_never_triggers_collapse(self):
        """Low effort never triggers collapse even when overexerted."""
        self._set_near_overexerted()
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.LOW
        )
        assert result.collapse_triggered is False
        assert result.collapsed is False

    def test_passes_endurance_no_collapse(self):
        """Passing endurance check means no collapse."""
        self._set_near_overexerted()
        with patch("world.fatigue.services.attempt_endurance_check", return_value=True):
            result = execute_action_with_fatigue(
                self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.HIGH
            )
        assert result.collapse_triggered is True
        assert result.collapsed is False
        assert result.powered_through is False

    def test_fails_endurance_powers_through(self):
        """Failing endurance but passing power through: powered_through=True with strain."""
        self._set_near_overexerted()
        with (
            patch("world.fatigue.services.attempt_endurance_check", return_value=False),
            patch("world.fatigue.services.attempt_power_through", return_value=(True, 3)),
        ):
            result = execute_action_with_fatigue(
                self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.HIGH
            )
        assert result.collapse_triggered is True
        assert result.collapsed is False
        assert result.powered_through is True
        assert result.strain_damage == 3

    def test_fails_both_collapses(self):
        """Failing both endurance and power through: collapsed=True."""
        self._set_near_overexerted()
        with (
            patch("world.fatigue.services.attempt_endurance_check", return_value=False),
            patch("world.fatigue.services.attempt_power_through", return_value=(False, 2)),
        ):
            result = execute_action_with_fatigue(
                self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.HIGH
            )
        assert result.collapse_triggered is True
        assert result.collapsed is True
        assert result.powered_through is False
        assert result.strain_damage == 2

    def test_fresh_zone_no_collapse(self):
        """Actions in fresh zone do not trigger collapse even with extreme effort."""
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.EXTREME
        )
        assert result.collapse_triggered is False
        assert result.collapsed is False
