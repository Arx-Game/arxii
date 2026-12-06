"""Tests for anima cost calculation and deduction services."""

from decimal import Decimal

from django.test import TestCase, tag

from world.conditions.factories import SoulfrayTemplateFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    SoulfrayConfigFactory,
    TechniqueFactory,
    ensure_soulfray_config,
)
from world.magic.models.anima import AnimaCostMultiplier
from world.magic.services import (
    calculate_effective_anima_cost,
    calculate_soulfray_severity,
    deduct_anima,
    get_runtime_technique_stats,
    get_soulfray_warning,
    select_mishap_pool,
)
from world.magic.types import RuntimeTechniqueStats


class RuntimeStatsTests(TestCase):
    """Tests for get_runtime_technique_stats — MVP returns base values."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.technique = TechniqueFactory(intensity=10, control=7)

    def test_returns_base_values(self) -> None:
        stats = get_runtime_technique_stats(self.technique, character=None)
        assert isinstance(stats, RuntimeTechniqueStats)
        assert stats.intensity == 10
        assert stats.control == 7


class AnimaCostTests(TestCase):
    """Tests for calculate_effective_anima_cost: the base cost times the multiplier at the gap."""

    @classmethod
    def setUpTestData(cls) -> None:
        # The spec's placeholder table: gap of intensity over control level, then multiplier.
        for gap, multiplier in (
            (-4, "0"),
            (-3, "0.25"),
            (-2, "0.5"),
            (-1, "0.75"),
            (0, "1"),
            (1, "1.5"),
            (2, "2.25"),
            (3, "3.5"),
            (4, "5"),
        ):
            AnimaCostMultiplier.objects.create(gap=gap, multiplier=Decimal(multiplier))

    def test_balanced_intensity_control(self) -> None:
        """Equal intensity and control = base cost unchanged."""
        result = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=10,
            control_level=10,
            current_anima=20,
        )
        assert result.effective_cost == 10
        assert result.deficit == 0

    def test_high_control_reduces_cost(self) -> None:
        """One level of control over intensity cuts the cost to three quarters, rounded up."""
        result = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=10,
            control_level=11,
            current_anima=20,
        )
        assert result.effective_cost == 8
        assert result.control_delta == 1
        assert result.deficit == 0

    def test_very_high_control_is_free(self) -> None:
        """Control past the table's last row reads that row, and the row multiplies by 0."""
        result = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=10,
            control_level=25,
            current_anima=20,
        )
        assert result.effective_cost == 0
        assert result.deficit == 0

    def test_high_intensity_increases_cost(self) -> None:
        """Two levels of intensity over control multiply the cost by 2.25, rounded up."""
        result = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=12,
            control_level=10,
            current_anima=30,
        )
        assert result.effective_cost == 23
        assert result.deficit == 0

    def test_overburn_calculates_deficit(self) -> None:
        """A gap past the top row reads the top row (x5); cost past the pool is a deficit."""
        result = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=25,
            control_level=10,
            current_anima=8,
        )
        assert result.effective_cost == 50
        assert result.deficit == 42
        assert result.is_overburn is True

    def test_exact_anima_no_overburn(self) -> None:
        """Cost exactly equal to current anima has no deficit."""
        result = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=10,
            control_level=10,
            current_anima=10,
        )
        assert result.deficit == 0
        assert result.is_overburn is False


class DeductAnimaTests(TestCase):
    """Tests for deduct_anima with select_for_update."""

    def test_deduct_within_pool(self) -> None:
        """Deduction within available anima reduces current."""
        anima = CharacterAnimaFactory(current=10, maximum=10)
        deficit = deduct_anima(anima.character, effective_cost=7)
        anima.refresh_from_db()
        assert anima.current == 3
        assert deficit == 0

    def test_deduct_with_overburn(self) -> None:
        """Deduction exceeding pool sets current to 0, returns deficit."""
        anima = CharacterAnimaFactory(current=8, maximum=10)
        deficit = deduct_anima(anima.character, effective_cost=15)
        anima.refresh_from_db()
        assert anima.current == 0
        assert deficit == 7

    def test_deduct_zero_cost(self) -> None:
        """Zero cost deducts nothing."""
        anima = CharacterAnimaFactory(current=10, maximum=10)
        deficit = deduct_anima(anima.character, effective_cost=0)
        anima.refresh_from_db()
        assert anima.current == 10
        assert deficit == 0


@tag("regression")
class CalculateSoulfraySeverityTests(TestCase):
    """Regression for #5397. Soulfray starts below 0 anima and depends only on the deficit."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        from world.checks.factories import CheckTypeFactory

        cls.check_type = CheckTypeFactory()
        cls.config = SoulfrayConfigFactory(
            deficit_scale=5,
            resilience_check_type=cls.check_type,
            base_check_difficulty_level=1,
        )

    def test_no_deficit_adds_no_severity(self) -> None:
        """A cast that takes her below no anima adds no Soulfray, however low her pool is."""
        assert calculate_soulfray_severity(deficit=0, config=self.config) == 0

    def test_each_point_below_zero_adds_deficit_scale(self) -> None:
        assert calculate_soulfray_severity(deficit=2, config=self.config) == 10


@tag("regression")
class CastFromALowPoolTakesNoSoulfrayTests(TestCase):
    """Regression for #5397. A new character at 10 of 100 anima casts for free and takes none."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.soulfray_template = SoulfrayTemplateFactory(has_progression=True)
        cls.config = SoulfrayConfigFactory(condition=cls.soulfray_template)
        # Control well above intensity, so the cast costs 0 anima.
        cls.technique = TechniqueFactory(intensity=1, control=10, anima_cost=0)

    def test_a_cast_that_costs_nothing_adds_no_soulfray(self) -> None:
        from world.conditions.models import ConditionInstance
        from world.magic.services import use_technique

        anima = CharacterAnimaFactory(current=10, maximum=100)
        character = anima.character.character

        result = use_technique(
            character=character,
            technique=self.technique,
            resolve_fn=lambda *, power, ledger, extra_modifiers=0: "resolved",  # noqa: ARG005
        )

        assert result.anima_cost.effective_cost == 0
        assert result.anima_cost.deficit == 0
        assert result.soulfray_result is None
        assert not ConditionInstance.objects.filter(
            target=character, condition=self.soulfray_template
        ).exists()


class NonLethalCastCountsItsShortfallTests(TestCase):
    """A cast in a non-lethal fight never goes below 0, but the anima it lacked counts (#5397)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.config = SoulfrayConfigFactory(condition=SoulfrayTemplateFactory(has_progression=True))
        # One table row, so every gap reads it: the base cost of 20 is multiplied by 1.5 to 30.
        AnimaCostMultiplier.objects.create(gap=0, multiplier=Decimal("1.5"))
        cls.technique = TechniqueFactory(intensity=5, control=2, anima_cost=20)

    def test_the_shortfall_reaches_soulfray_and_the_pool_stops_at_zero(self) -> None:
        from unittest.mock import patch

        from world.magic.services import use_technique
        from world.mechanics.factories import CharacterEngagementFactory

        anima = CharacterAnimaFactory(current=3, maximum=10)
        character = anima.character.character
        CharacterEngagementFactory(character=anima.character)

        with patch("world.magic.services.techniques.accumulate_soulfray") as accrue:
            use_technique(
                character=character,
                technique=self.technique,
                resolve_fn=lambda *, power, ledger, extra_modifiers=0: "resolved",  # noqa: ARG005
                lethal=False,
                confirm_soulfray_risk=True,
            )

        anima.refresh_from_db()
        assert anima.current == 0
        assert accrue.call_args.kwargs["deficit"] == 27
        assert accrue.call_args.kwargs["lethal"] is False


class GetSoulfrayWarningTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        from evennia_extensions.factories import CharacterFactory
        from world.conditions.factories import (
            ConditionStageFactory,
        )

        cls.character = CharacterFactory()
        cls.soulfray_template = SoulfrayTemplateFactory(
            has_progression=True,
            is_stackable=False,
        )
        ensure_soulfray_config()
        cls.stage1 = ConditionStageFactory(
            condition=cls.soulfray_template,
            stage_order=1,
            name="Strain",
            severity_threshold=1,
            consequence_pool=None,
        )

    def test_no_soulfray_returns_none(self) -> None:
        assert get_soulfray_warning(self.character) is None

    @tag("postgres")
    def test_soulfray_present_returns_warning(self) -> None:
        from world.conditions.services import apply_condition

        result = apply_condition(self.character, self.soulfray_template)
        result.instance.current_stage = self.stage1
        result.instance.save(update_fields=["current_stage"])
        warning = get_soulfray_warning(self.character)
        assert warning is not None
        assert warning.stage_name == "Strain"
        assert not warning.has_death_risk


class SelectMishapPoolTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        from actions.factories import ConsequencePoolFactory
        from world.magic.factories import MishapPoolTierFactory

        cls.minor_pool = ConsequencePoolFactory(name="Minor Mishaps")
        cls.severe_pool = ConsequencePoolFactory(name="Severe Mishaps")
        MishapPoolTierFactory(min_deficit=1, max_deficit=5, consequence_pool=cls.minor_pool)
        MishapPoolTierFactory(min_deficit=6, max_deficit=None, consequence_pool=cls.severe_pool)

    def test_no_match_returns_none(self) -> None:
        assert select_mishap_pool(0) is None

    def test_low_deficit_returns_minor(self) -> None:
        assert select_mishap_pool(3) == self.minor_pool

    def test_high_deficit_returns_severe(self) -> None:
        assert select_mishap_pool(10) == self.severe_pool

    def test_boundary_returns_correct_tier(self) -> None:
        assert select_mishap_pool(5) == self.minor_pool
        assert select_mishap_pool(6) == self.severe_pool
