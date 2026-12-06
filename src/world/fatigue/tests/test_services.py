"""Tests for fatigue service functions."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.test_helpers import SeededLevelLadderMixin
from world.combat.factories import StrainConfigFactory
from world.fatigue.constants import (
    MIN_FATIGUE_COST,
    ActionCategory,
    EffortLevel,
    FatigueZone,
)
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.services import (
    apply_fatigue,
    apply_technique_fatigue,
    attempt_endurance_check,
    attempt_power_through,
    get_fatigue_capacity,
    get_fatigue_penalty,
    get_fatigue_percentage,
    get_fatigue_zone,
    get_full_status,
    get_or_create_fatigue_pool,
    rest,
    should_check_collapse,
    wipe_fatigue,
)
from world.fatigue.tests import setup_stat as _setup_stat
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.traits.models import TraitCategory


class GetOrCreateFatiguePoolTests(TestCase):
    """Tests for get_or_create_fatigue_pool."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_creates_pool_if_none_exists(self):
        """Should create a new pool with defaults."""
        pool = get_or_create_fatigue_pool(self.sheet)
        assert pool.physical_current == 0
        assert pool.social_current == 0
        assert pool.mental_current == 0
        assert pool.last_sleep_wipe_ic_date is None

    def test_returns_existing_pool(self):
        """Should return existing pool without creating a new one."""
        existing = FatiguePool.objects.create(character_sheet=self.sheet, physical_current=5)
        pool = get_or_create_fatigue_pool(self.sheet)
        assert pool.pk == existing.pk
        assert pool.physical_current == 5


class GetFatigueCapacityTests(TestCase):
    """Tests for get_fatigue_capacity."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_capacity_from_stats(self):
        """Capacity = endurance * 10 + willpower * 3 (display values)."""
        char = self.sheet.character
        # stamina display 3 (internal 30), willpower display 2 (internal 20)
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)

        capacity = get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL)
        expected = 3 * 10 + 2 * 3
        assert capacity == expected

    def test_capacity_social_uses_composure(self):
        """Social fatigue capacity uses composure as the endurance stat."""
        char = self.sheet.character
        _setup_stat(char, "composure", 40, TraitCategory.SOCIAL)
        _setup_stat(char, "willpower", 10, TraitCategory.META)

        capacity = get_fatigue_capacity(self.sheet, ActionCategory.SOCIAL)
        expected = 4 * 10 + 1 * 3
        assert capacity == expected

    def test_capacity_mental_uses_stability(self):
        """Mental fatigue capacity uses stability as the endurance stat."""
        char = self.sheet.character
        _setup_stat(char, "stability", 50, TraitCategory.MENTAL)
        _setup_stat(char, "willpower", 30, TraitCategory.META)

        capacity = get_fatigue_capacity(self.sheet, ActionCategory.MENTAL)
        expected = 5 * 10 + 3 * 3
        assert capacity == expected

    def test_resting_leaves_capacity_as_it_is(self):
        """Rest "no longer gives a larger capacity the next day" (#5381 ruling 60)."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        ActionPointPool.objects.create(character=self.sheet, current=200, maximum=200)

        assert rest(self.sheet).success is True

        capacity = get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL)
        assert capacity == 3 * 10 + 2 * 3

    def test_reading_capacity_makes_no_fatigue_row(self):
        """Capacity comes from stats and the settings row alone, so a read creates nothing."""
        get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL)

        assert not FatiguePool.objects.filter(character_sheet=self.sheet).exists()

    def test_zero_stats_gives_zero_capacity(self):
        """Characters with no stats have 0 capacity."""
        capacity = get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL)
        assert capacity == 0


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

    def test_shipped_row_matches_the_old_constants(self):
        """The singleton's defaults are the old 10 and 3 per stat point; the regain is 30
        percent of capacity and a Rest costs 25 action points (#5381 rulings 56 and 60)."""
        config = FatigueConfig.get_singleton()
        assert (config.stat_multiplier, config.willpower_multiplier) == (10, 3)
        assert (config.regain_percent, config.rest_ap_cost) == (30, 25)

    def test_row_multipliers_tune_capacity(self):
        """Staff retune the stat terms in the one row."""
        config = FatigueConfig.get_singleton()
        config.stat_multiplier = 20
        config.willpower_multiplier = 5
        config.save()
        assert get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL) == 70

    def test_level_bonus_row_adds_to_capacity(self):
        """The level's FATIGUE_LEVEL_BONUS baseline adds to the stat terms, like health."""
        ModifierLevelBaseline.objects.create(
            lane=ModifierLane.FATIGUE_LEVEL_BONUS, level=1, baseline=7
        )
        assert get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL) == 43

    def test_seeded_lanes_leave_capacity_unchanged(self):
        """The fatigue lane is not seeded: capacity is what it was before a level term."""
        seed_pool_and_cap_lanes()
        assert get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL) == 36


class GetFatigueZoneTests(TestCase):
    """Tests for get_fatigue_zone."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def _set_fatigue_and_capacity(self, current, stamina_internal=30, willpower_internal=20):
        """Helper to set up fatigue level with known capacity."""
        char = self.sheet.character
        _setup_stat(char, "stamina", stamina_internal, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", willpower_internal, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", current)
        pool.save()

    def test_fresh_zone(self):
        """0-40% fatigue is FRESH."""
        # Capacity = 3*10 + 2*3 = 36. 0% fatigue.
        self._set_fatigue_and_capacity(0)
        assert get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL) == FatigueZone.FRESH

    def test_strained_zone(self):
        """41-60% fatigue is STRAINED."""
        # Capacity = 36. 50% = 18
        self._set_fatigue_and_capacity(18)
        zone = get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL)
        assert zone == FatigueZone.STRAINED

    def test_tired_zone(self):
        """61-80% fatigue is TIRED."""
        # Capacity = 36. ~72% = 26
        self._set_fatigue_and_capacity(26)
        zone = get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL)
        assert zone == FatigueZone.TIRED

    def test_overexerted_zone(self):
        """81-99% fatigue is OVEREXERTED."""
        # Capacity = 36. ~92% = 33
        self._set_fatigue_and_capacity(33)
        zone = get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL)
        assert zone == FatigueZone.OVEREXERTED

    def test_exhausted_zone(self):
        """100%+ fatigue is EXHAUSTED."""
        # Capacity = 36. Over 100% = 40
        self._set_fatigue_and_capacity(40)
        zone = get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL)
        assert zone == FatigueZone.EXHAUSTED


class GetFatiguePenaltyTests(TestCase):
    """Tests for get_fatigue_penalty."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_fresh_no_penalty(self):
        """FRESH zone has 0 penalty."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)

        assert get_fatigue_penalty(self.sheet, ActionCategory.PHYSICAL) == 0

    def test_strained_penalty(self):
        """STRAINED zone has -1 penalty."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 18)  # ~50% of 36 capacity
        pool.save()

        assert get_fatigue_penalty(self.sheet, ActionCategory.PHYSICAL) == -1

    def test_exhausted_penalty(self):
        """EXHAUSTED zone has -4 penalty."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 40)  # >100% of 36 capacity
        pool.save()

        assert get_fatigue_penalty(self.sheet, ActionCategory.PHYSICAL) == -4


class ApplyFatigueTests(TestCase):
    """Tests for apply_fatigue."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_medium_effort_full_cost(self):
        """Medium effort applies base cost * 1.0."""
        cost = apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.MEDIUM)
        assert cost == 10

        pool = get_or_create_fatigue_pool(self.sheet)
        assert pool.get_current("physical") == 10

    def test_very_low_effort_reduced_cost(self):
        """Very low effort applies base cost * 0.1 but at least MIN_FATIGUE_COST."""
        cost = apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.VERY_LOW)
        # int(10 * 0.1) = 1, which equals MIN_FATIGUE_COST
        assert cost == MIN_FATIGUE_COST

    def test_low_effort_half_cost(self):
        """Low effort applies base cost * 0.5."""
        cost = apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.LOW)
        assert cost == 5

    def test_high_effort_double_cost(self):
        """High effort applies base cost * 2.0."""
        cost = apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.HIGH)
        assert cost == 20

    def test_extreme_effort_triple_plus_cost(self):
        """Extreme effort applies base cost * 3.5."""
        cost = apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.EXTREME)
        assert cost == 35

    def test_min_fatigue_cost_enforced(self):
        """Even very low effort on a tiny base cost returns at least MIN_FATIGUE_COST."""
        cost = apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 1, EffortLevel.VERY_LOW)
        # int(1 * 0.1) = 0, but MIN_FATIGUE_COST = 1
        assert cost == MIN_FATIGUE_COST

    def test_fatigue_accumulates(self):
        """Multiple applications stack."""
        apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 10, EffortLevel.MEDIUM)
        apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 5, EffortLevel.MEDIUM)

        pool = get_or_create_fatigue_pool(self.sheet)
        assert pool.get_current("physical") == 15

    def test_fatigue_can_exceed_capacity(self):
        """Fatigue is not capped at capacity."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 10, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 10, TraitCategory.META)
        # Capacity = 1*10 + 1*3 = 13

        apply_fatigue(self.sheet, ActionCategory.PHYSICAL, 20, EffortLevel.MEDIUM)
        pool = get_or_create_fatigue_pool(self.sheet)
        assert pool.get_current("physical") == 20  # Exceeds capacity of 13


class ShouldCheckCollapseTests(TestCase):
    """Tests for should_check_collapse."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def _setup_overexerted(self):
        """Put the character into the overexerted zone."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 33)  # ~92% of 36
        pool.save()

    def test_very_low_always_safe(self):
        """Very low effort never triggers collapse check."""
        self._setup_overexerted()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.VERY_LOW)
        assert result is False

    def test_low_always_safe(self):
        """Low effort never triggers collapse check."""
        self._setup_overexerted()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.LOW)
        assert result is False

    def test_medium_safe_when_overexerted(self):
        """Medium effort does NOT trigger collapse when overexerted."""
        self._setup_overexerted()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.MEDIUM)
        assert result is False

    def test_medium_collapses_when_exhausted(self):
        """Medium effort DOES trigger collapse when exhausted (100%+)."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        # stamina display 3, willpower display 2: capacity = 3*10 + 2*3 = 36
        pool.set_current("physical", 40)  # 111% of 36 → exhausted
        pool.save()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.MEDIUM)
        assert result is True

    def test_high_when_overexerted(self):
        """High effort triggers collapse when overexerted."""
        self._setup_overexerted()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.HIGH)
        assert result is True

    def test_extreme_when_overexerted(self):
        """Extreme effort triggers collapse when overexerted."""
        self._setup_overexerted()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.EXTREME)
        assert result is True

    def test_high_when_fresh(self):
        """High effort does not trigger collapse when fresh."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.HIGH)
        assert result is False

    def test_high_when_strained(self):
        """High effort does not trigger collapse when strained."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 18)  # ~50%
        pool.save()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.HIGH)
        assert result is False

    def test_high_when_tired(self):
        """High effort does not trigger collapse when tired."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 26)  # ~72%
        pool.save()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.HIGH)
        assert result is False

    def test_extreme_when_exhausted(self):
        """Extreme effort triggers collapse when exhausted."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 40)  # >100%
        pool.save()
        result = should_check_collapse(self.sheet, ActionCategory.PHYSICAL, EffortLevel.EXTREME)
        assert result is True


class WipeFatigueTests(TestCase):
    """Tests for wipe_fatigue, what Sleep and Rest do (#5381; was the dawn reset)."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_wipes_all_pools_to_zero(self):
        """All three fatigue pools should be set to 0, and what each got back returned."""
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.social_current = 15
        pool.mental_current = 10
        pool.save()

        wiped = wipe_fatigue(self.sheet)

        pool.refresh_from_db()
        assert pool.physical_current == 0
        assert pool.social_current == 0
        assert pool.mental_current == 0
        assert wiped == {"physical": 20, "social": 15, "mental": 10}

    def test_a_wipe_leaves_the_sleep_date_alone(self):
        """Only the Sleep wipe stores the date; a Rest does not use up the day's Sleep."""
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.save()

        wipe_fatigue(self.sheet)

        pool.refresh_from_db()
        assert pool.last_sleep_wipe_ic_date is None


class RestTests(TestCase):
    """Tests for rest service function."""

    def setUp(self):
        FatiguePool.flush_instance_cache()
        ActionPointPool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_rest_wipes_fatigue(self):
        """Rest "wipes all fatigue" (#5381 ruling 60)."""
        ActionPointPool.objects.create(
            character=self.sheet,
            current=200,
            maximum=200,
        )
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.social_current = 15
        pool.mental_current = 10
        pool.save()

        result = rest(self.sheet)

        assert result.success is True
        assert result.message == "You rest and feel refreshed."
        pool.refresh_from_db()
        assert (pool.physical_current, pool.social_current, pool.mental_current) == (0, 0, 0)

    def test_rest_spends_ap(self):
        """Resting costs the configured AP amount."""
        ap_pool = ActionPointPool.objects.create(
            character=self.sheet,
            current=200,
            maximum=200,
        )

        rest(self.sheet)

        ap_pool.refresh_from_db()
        assert ap_pool.current == 200 - 25

    def test_rest_cost_is_the_settings_row(self):
        """Staff retune what a Rest costs in the one row."""
        FatigueConfig.flush_instance_cache()
        self.addCleanup(FatigueConfig.flush_instance_cache)
        FatigueConfig.objects.create(pk=1, rest_ap_cost=40)
        ap_pool = ActionPointPool.objects.create(character=self.sheet, current=200, maximum=200)

        rest(self.sheet)

        ap_pool.refresh_from_db()
        assert ap_pool.current == 160

    def test_rest_has_no_daily_limit(self):
        """Rest "has no daily limit" (#5381 ruling 60): twice is two wipes and 50 points."""
        ap_pool = ActionPointPool.objects.create(character=self.sheet, current=200, maximum=200)
        pool = get_or_create_fatigue_pool(self.sheet)

        for _ in range(2):
            pool.physical_current = 20
            pool.save()
            result = rest(self.sheet)
            assert result.success is True
            pool.refresh_from_db()
            assert pool.physical_current == 0

        ap_pool.refresh_from_db()
        assert ap_pool.current == 150

    def test_rest_fails_if_insufficient_ap(self):
        """Cannot rest without enough AP, and nothing is wiped."""
        ActionPointPool.objects.create(
            character=self.sheet,
            current=24,
            maximum=200,
        )
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.save()

        result = rest(self.sheet)
        assert result.success is False
        assert result.message == "Not enough action points. Resting costs 25 AP."
        pool.refresh_from_db()
        assert pool.physical_current == 20


class GetFatiguePercentageTests(TestCase):
    """Tests for get_fatigue_percentage."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_zero_fatigue_is_zero_percent(self):
        """No fatigue accumulated returns 0%."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)

        pct = get_fatigue_percentage(self.sheet, ActionCategory.PHYSICAL)
        assert pct == 0.0

    def test_half_capacity(self):
        """50% of capacity returns 50%."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        # Capacity = 36
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 18)
        pool.save()

        pct = get_fatigue_percentage(self.sheet, ActionCategory.PHYSICAL)
        assert pct == 50.0

    def test_over_capacity(self):
        """Fatigue over capacity returns >100%."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(char, "willpower", 20, TraitCategory.META)
        # Capacity = 36
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 72)
        pool.save()

        pct = get_fatigue_percentage(self.sheet, ActionCategory.PHYSICAL)
        assert pct == 200.0

    def test_zero_capacity_no_fatigue_returns_zero(self):
        """Zero capacity with no fatigue returns 0%."""
        pct = get_fatigue_percentage(self.sheet, ActionCategory.PHYSICAL)
        assert pct == 0.0

    def test_zero_capacity_with_fatigue_returns_hundred(self):
        """Zero capacity with accumulated fatigue returns 100%."""
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current("physical", 5)
        pool.save()

        pct = get_fatigue_percentage(self.sheet, ActionCategory.PHYSICAL)
        assert pct == 100.0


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
    def test_endurance_pass_when_check_succeeds(self, mock_perform_check):
        """Endurance check passes when perform_check returns positive success_level."""
        self._setup_character(stamina_internal=30, willpower_internal=20, fatigue=29)
        mock_perform_check.return_value = MagicMock(success_level=1)
        result = attempt_endurance_check(self.sheet, ActionCategory.PHYSICAL)
        assert result is True
        mock_perform_check.assert_called_once()

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_endurance_fail_when_check_fails(self, mock_perform_check):
        """Endurance check fails when perform_check returns zero success_level."""
        self._setup_character(stamina_internal=10, willpower_internal=10, fatigue=11)
        mock_perform_check.return_value = MagicMock(success_level=0)
        result = attempt_endurance_check(self.sheet, ActionCategory.PHYSICAL)
        assert result is False

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_endurance_fail_when_negative_success(self, mock_perform_check):
        """Endurance check fails when perform_check returns negative success_level."""
        self._setup_character(stamina_internal=50, willpower_internal=50, fatigue=0)
        mock_perform_check.return_value = MagicMock(success_level=-1)
        result = attempt_endurance_check(self.sheet, ActionCategory.PHYSICAL)
        assert result is False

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
    def test_power_through_fail_when_check_fails(self, mock_perform_check):
        """Power through fails when perform_check returns zero success_level."""
        self._setup_character(stamina_internal=50, willpower_internal=50, fatigue=70)
        mock_perform_check.return_value = MagicMock(success_level=0)
        succeeded, _strain_damage = attempt_power_through(self.sheet, ActionCategory.PHYSICAL)
        assert succeeded is False

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_power_through_pass_when_high_success(self, mock_perform_check):
        """Power through succeeds with high success_level."""
        self._setup_character(stamina_internal=10, willpower_internal=10, fatigue=50)
        mock_perform_check.return_value = MagicMock(success_level=3)
        succeeded, _strain_damage = attempt_power_through(self.sheet, ActionCategory.PHYSICAL)
        assert succeeded is True

    @patch("world.fatigue.services.perform_check_with_modifiers")
    def test_power_through_strain_scales_with_over_capacity(self, mock_perform_check):
        """Strain damage increases as fatigue exceeds capacity."""
        # Capacity = 1*10 + 1*3 = 13. fatigue=26 -> over_ratio = 13/13 = 1.0
        # strain_damage = max(1, int(1.0 * 10)) = 10
        self._setup_character(stamina_internal=10, willpower_internal=10, fatigue=26)
        mock_perform_check.return_value = MagicMock(success_level=1)
        _succeeded, strain_damage = attempt_power_through(self.sheet, ActionCategory.PHYSICAL)
        assert strain_damage == 10


class ApplyTechniqueFatigueTests(TestCase):
    """Tests for apply_technique_fatigue."""

    def setUp(self):
        super().setUp()
        FatiguePool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        self.config = StrainConfigFactory()  # base=25, strain=50

    def test_zero_cost_returns_zero(self):
        """Zero effective_anima_cost skips fatigue entirely."""
        result = apply_technique_fatigue(self.sheet, ActionCategory.PHYSICAL, 0, 0)
        self.assertEqual(result, 0)
        pool = get_or_create_fatigue_pool(self.sheet)
        self.assertEqual(pool.get_current(ActionCategory.PHYSICAL), 0)

    def test_base_only_no_strain(self):
        """Base anima with no strain uses base_anima_fatigue_ratio (25%)."""
        # 8 base anima, 0 strain → (8 * 25 + 0 * 50) // 100 = 2
        result = apply_technique_fatigue(self.sheet, ActionCategory.PHYSICAL, 8, 0)
        self.assertEqual(result, 2)
        pool = get_or_create_fatigue_pool(self.sheet)
        self.assertEqual(pool.get_current(ActionCategory.PHYSICAL), 2)

    def test_strain_portion_costs_more(self):
        """Strain portion uses strain_anima_fatigue_ratio (50%), higher than base."""
        # 10 total (6 base + 4 strain) → (6*25 + 4*50) // 100 = (150+200)//100 = 3
        result = apply_technique_fatigue(self.sheet, ActionCategory.MENTAL, 10, 4)
        self.assertEqual(result, 3)
        pool = get_or_create_fatigue_pool(self.sheet)
        self.assertEqual(pool.get_current(ActionCategory.MENTAL), 3)

    def test_correct_pool_category_used(self):
        """Fatigue accrues to the correct pool category."""
        apply_technique_fatigue(self.sheet, ActionCategory.SOCIAL, 4, 0)
        pool = get_or_create_fatigue_pool(self.sheet)
        self.assertEqual(pool.get_current(ActionCategory.PHYSICAL), 0)
        self.assertEqual(pool.get_current(ActionCategory.SOCIAL), 1)  # (4*25)//100=1

    def test_strain_exceeds_effective_cost_clamps_base_to_zero(self):
        """When strain_commitment > effective_anima_cost, base_portion clamps to 0.

        Documents the intentional clamping in apply_technique_fatigue
        (#624). With effective=4 and strain=6: base_portion = max(4 - 6, 0) = 0,
        strain_portion = 6 → (0 * 25 + 6 * 50) // 100 = 3. Prevents future
        formula changes from silently breaking the invariant per #698.
        """
        result = apply_technique_fatigue(self.sheet, ActionCategory.PHYSICAL, 4, 6)
        self.assertEqual(result, 3)
        pool = get_or_create_fatigue_pool(self.sheet)
        self.assertEqual(pool.get_current(ActionCategory.PHYSICAL), 3)

    def test_no_collapse_check_below_overexerted(self):
        """Below OVEREXERTED threshold, no collapse check fires."""
        with patch("world.fatigue.services.attempt_endurance_check") as mock_check:
            apply_technique_fatigue(self.sheet, ActionCategory.PHYSICAL, 4, 0)
            mock_check.assert_not_called()

    def test_immune_skips_collapse_check(self):
        """immune_to_fatigue_collapse=True skips collapse even at EXHAUSTED zone."""
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.set_current(ActionCategory.PHYSICAL, 9999)
        pool.save()
        FatiguePool.flush_instance_cache()

        with patch("world.fatigue.services.attempt_endurance_check") as mock_check:
            apply_technique_fatigue(
                self.sheet,
                ActionCategory.PHYSICAL,
                4,
                0,
                immune_to_fatigue_collapse=True,
            )
            mock_check.assert_not_called()

    def test_collapse_check_fires_at_overexerted(self):
        """At OVEREXERTED+ zone without immunity, endurance check fires."""
        char = self.sheet.character
        _setup_stat(char, "stamina", 10, TraitCategory.PHYSICAL)  # display 1
        _setup_stat(char, "willpower", 10, TraitCategory.META)

        pool = get_or_create_fatigue_pool(self.sheet)
        capacity = 1 * 10 + 1 * 3
        # Set to 85% of capacity → OVEREXERTED zone
        pool.set_current(ActionCategory.PHYSICAL, int(capacity * 0.85))
        pool.save()
        FatiguePool.flush_instance_cache()

        with patch(
            "world.fatigue.services.attempt_endurance_check", return_value=True
        ) as mock_check:
            apply_technique_fatigue(self.sheet, ActionCategory.PHYSICAL, 4, 0)
            mock_check.assert_called_once()


class GetFullStatusPoolParamTests(TestCase):
    """get_full_status takes a caller-supplied pool and never creates rows."""

    def setUp(self):
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        _setup_stat(cls.sheet.character, "stamina", 30, TraitCategory.PHYSICAL)
        _setup_stat(cls.sheet.character, "composure", 20, TraitCategory.SOCIAL)
        _setup_stat(cls.sheet.character, "stability", 20, TraitCategory.MENTAL)
        _setup_stat(cls.sheet.character, "willpower", 20, TraitCategory.META)

    def test_none_pool_returns_empty_defaults_without_creating(self) -> None:
        status = get_full_status(self.sheet, pool=None)
        self.assertFalse(FatiguePool.objects.filter(character_sheet=self.sheet).exists())
        self.assertEqual(set(status), {category.value for category in ActionCategory})
        for category in ActionCategory:
            self.assertEqual(status[category.value]["current"], 0)
            self.assertGreater(status[category.value]["capacity"], 0)

    def test_preloaded_pool_is_used(self) -> None:
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 5
        pool.save()
        status = get_full_status(self.sheet, pool=pool)
        self.assertEqual(status["physical"]["current"], 5)
