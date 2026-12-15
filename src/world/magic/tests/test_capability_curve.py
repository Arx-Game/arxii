"""Tests for the capability power curve, which adds levels (#2708, #5350).

Expected values are worked by hand on the doubling ladder (level 1 is 10 points, level 2 is
30, level 3 is 70, level 4 is 150), never from the code's own output.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from world.checks.test_helpers import seed_doubling_ladder
from world.magic.models import CapabilityPowerConfig
from world.magic.services.capability_curve import (
    capability_levels_from_power,
    grant_points_from_power,
)


class CapabilityCurveDisabledTests(TestCase):
    """With no config row the curve is inert and returns the base unchanged."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def test_no_config_row_returns_base(self) -> None:
        self.assertEqual(grant_points_from_power(10, power=50, sensitivity=Decimal("1.0")), 10)

    def test_no_config_row_ignores_sensitivity(self) -> None:
        self.assertEqual(grant_points_from_power(30, power=30, sensitivity=Decimal("2.5")), 30)


class CapabilityCurveZeroPowerPerLevelTests(TestCase):
    """A legal-but-degenerate power_per_level=0 row must degrade to disabled.

    ``PositiveIntegerField`` only rejects negatives, so a row bypassing ``full_clean()`` can
    still carry a 0. The guard is the second line of defense against ``DivisionByZero``.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=0)

    def test_zero_power_per_level_returns_base(self) -> None:
        self.assertEqual(grant_points_from_power(10, power=50, sensitivity=Decimal("1.0")), 10)
        self.assertEqual(
            capability_levels_from_power(Decimal(1), power=50, sensitivity=Decimal("1.0")),
            Decimal(1),
        )


class CapabilityPowerConfigValidationTests(TestCase):
    """full_clean() rejects power_per_level=0 before it ever reaches the curve."""

    def test_full_clean_rejects_zero_power_per_level(self) -> None:
        config = CapabilityPowerConfig(pk=1, power_per_level=0)
        with self.assertRaises(ValidationError):
            config.full_clean()


class CapabilityCurveTests(TestCase):
    """With a config row of 10 power per level, power adds levels to a grant."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=10)

    def points(self, base: int, power: int, sensitivity: str) -> int:
        return grant_points_from_power(base, power=power, sensitivity=Decimal(sensitivity))

    def test_zero_sensitivity_is_identity(self) -> None:
        self.assertEqual(self.points(10, 50, "0"), 10)

    def test_zero_power_is_identity(self) -> None:
        self.assertEqual(self.points(10, 0, "1.0"), 10)

    def test_ten_power_adds_one_level(self) -> None:
        """10 points is level 1; one more level is level 2, 30 points."""
        self.assertEqual(self.points(10, 10, "1.0"), 30)

    def test_twenty_power_adds_two_levels(self) -> None:
        self.assertEqual(self.points(10, 20, "1.0"), 70)

    def test_sensitivity_scales_the_levels(self) -> None:
        """Sensitivity 2 at power 10 adds two levels: level 3, 70 points."""
        self.assertEqual(self.points(10, 10, "2.0"), 70)

    def test_fractional_sensitivity(self) -> None:
        """0.1 of a level above level 1 is a tenth of the 10 to 30 step: 10 + 2 = 12."""
        self.assertEqual(self.points(10, 10, "0.1"), 12)

    def test_a_grant_between_levels_keeps_its_place(self) -> None:
        """20 points is half way from level 1 to level 2; one more level is half way from
        level 2 to level 3: 30 + 0.5 * 40 = 50."""
        self.assertEqual(self.points(20, 10, "1.0"), 50)

    def test_monotonic_in_power(self) -> None:
        values = [self.points(10, p, "1.0") for p in range(40)]
        self.assertEqual(values, sorted(values))

    def test_never_below_base(self) -> None:
        for power in (0, 1, 7, 33):
            self.assertGreaterEqual(self.points(10, power, "1.0"), 10)

    def test_zero_base_stays_zero(self) -> None:
        self.assertEqual(self.points(0, 50, "1.0"), 0)

    def test_negative_power_clamps_to_base(self) -> None:
        """A negative aggregate must never shrink a capability below its authored base."""
        self.assertEqual(self.points(10, -30, "1.0"), 10)
