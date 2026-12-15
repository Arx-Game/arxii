"""Fuzz: a capability is a level on the check curve (#5350).

The owner's rules, in the maintainer's words (2026-12-15): "Capability points sit on the check
level curve. A one-level penalty is one step down that curve." A capability decides whether a
character can attempt something, so a value above 0 still means "can attempt".

The CHECK lane is seeded in ``setUpTestData`` with the doubling ladder (10, 30, 70, 150, ...
10230): level 1 is 10 points and each step is twice the one before, so a one-level penalty from
level 3 lands on 30 points (70 down to 30) and not on 60 (the points of a level 3 character with
a flat 10 taken off). Every expected number below is worked by hand from those rows.

The core assertions live in ``CapabilityLevelAssertions`` and run twice: as a fast-tier
``TestCase`` here, and as a ``JourneyCase`` (Postgres tier, through the same rows).
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import DOUBLING_LADDER, seed_doubling_ladder
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import (
    apply_condition,
    get_effective_capability_level,
    get_effective_capability_value,
)
from world.magic.models import CapabilityPowerConfig
from world.magic.services.capability_curve import (
    capability_levels_from_power,
    grant_points_from_power,
)


class CapabilityLevelAssertions:
    """The hand-worked cases, mixed into a fast-tier and a journey test case."""

    sheet_pk: int

    @classmethod
    def build_ladder(cls) -> None:
        seed_doubling_ladder()
        cls.sheet_pk = CharacterSheetFactory().pk

    def sheet(self):
        from world.character_sheets.models import CharacterSheet

        return CharacterSheet.objects.get(pk=self.sheet_pk)

    def capability(self, *, innate_tenths: int, effect_tenths: int | None = None):
        capability = CapabilityTypeFactory(innate_level_tenths=innate_tenths)
        if effect_tenths is not None:
            template = ConditionTemplateFactory()
            ConditionCapabilityEffectFactory(
                condition=template, capability=capability, level_tenths=effect_tenths
            )
            apply_condition(self.sheet().character, template)
        return capability

    def assert_level_and_value(self, capability, level: str, value: int) -> None:
        sheet = self.sheet()
        self.assertEqual(get_effective_capability_level(sheet, capability), Decimal(level))
        self.assertEqual(get_effective_capability_value(sheet, capability), value)

    def check_unimpaired_mortal_is_level_one(self) -> None:
        self.assert_level_and_value(self.capability(innate_tenths=10), "1", 10)

    def check_a_whole_level_penalty_blocks_level_one(self) -> None:
        self.assert_level_and_value(self.capability(innate_tenths=10, effect_tenths=-10), "0", 0)

    def check_half_a_level_penalty_is_half_the_first_step(self) -> None:
        self.assert_level_and_value(self.capability(innate_tenths=10, effect_tenths=-5), "0.5", 5)

    def check_a_one_level_penalty_is_one_step_down_the_curve(self) -> None:
        # Level 3 is 70 points and level 2 is 30: one step down is 30, not 70 less a flat 10.
        self.assert_level_and_value(self.capability(innate_tenths=30, effect_tenths=-10), "2", 30)

    def check_no_innate_level_and_no_sources_is_zero(self) -> None:
        self.assert_level_and_value(self.capability(innate_tenths=0), "0", 0)

    def check_a_penalty_past_zero_floors_at_zero(self) -> None:
        self.assert_level_and_value(self.capability(innate_tenths=10, effect_tenths=-200), "0", 0)

    def check_a_boost_is_levels_up_the_curve(self) -> None:
        # 1 level innate and +1.5 levels: level 2.5 reads halfway from 30 to 70.
        self.assert_level_and_value(self.capability(innate_tenths=10, effect_tenths=15), "2.5", 50)


class CapabilityLevelCases(CapabilityLevelAssertions, HypothesisTestCase):
    """The hand-worked cases and the properties, on the fast tier."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.build_ladder()

    def test_unimpaired_mortal_is_level_one(self) -> None:
        self.check_unimpaired_mortal_is_level_one()

    def test_a_whole_level_penalty_blocks_level_one(self) -> None:
        self.check_a_whole_level_penalty_blocks_level_one()

    def test_half_a_level_penalty_is_half_the_first_step(self) -> None:
        self.check_half_a_level_penalty_is_half_the_first_step()

    def test_a_one_level_penalty_is_one_step_down_the_curve(self) -> None:
        self.check_a_one_level_penalty_is_one_step_down_the_curve()

    def test_no_innate_level_and_no_sources_is_zero(self) -> None:
        self.check_no_innate_level_and_no_sources_is_zero()

    def test_a_penalty_past_zero_floors_at_zero(self) -> None:
        self.check_a_penalty_past_zero_floors_at_zero()

    def test_a_boost_is_levels_up_the_curve(self) -> None:
        self.check_a_boost_is_levels_up_the_curve()

    @settings(max_examples=25, deadline=None)
    @given(innate=st.integers(min_value=1, max_value=8), data=st.data())
    def test_a_k_level_penalty_reads_the_baseline_at_level_n_minus_k(self, innate, data) -> None:
        """Maintainer: a one-level penalty is one step down the check curve.

        For innate level n and a penalty of k whole levels (0 to n), the value is the
        fixture's baseline at level n - k, and 0 at level 0.
        """
        penalty = data.draw(st.integers(min_value=0, max_value=innate))
        capability = self.capability(innate_tenths=innate * 10, effect_tenths=-penalty * 10 or None)
        expected = DOUBLING_LADDER[innate - penalty - 1] if innate > penalty else 0
        self.assertEqual(get_effective_capability_value(self.sheet(), capability), expected)


class CapabilityPowerProperties(HypothesisTestCase):
    """Power adds levels: ``base_level + sensitivity * power / power_per_level``."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def config(self, per_level: int = 10) -> CapabilityPowerConfig:
        return CapabilityPowerConfig.objects.create(pk=1, power_per_level=per_level)

    def test_twenty_power_at_ten_per_level_adds_two_levels(self) -> None:
        self.assertEqual(
            capability_levels_from_power(
                Decimal(1), power=20, sensitivity=Decimal(1), config=self.config()
            ),
            Decimal(3),
        )

    def test_no_config_no_sensitivity_or_no_power_adds_nothing(self) -> None:
        config = self.config()
        for kwargs in (
            {"power": 20, "sensitivity": Decimal(1), "config": None},
            {"power": 20, "sensitivity": Decimal(0), "config": config},
            {"power": 0, "sensitivity": Decimal(1), "config": config},
            {"power": -5, "sensitivity": Decimal(1), "config": config},
        ):
            self.assertEqual(capability_levels_from_power(Decimal(2), **kwargs), Decimal(2))

    def test_a_grant_of_ten_points_with_twenty_power_reads_level_three_points(self) -> None:
        # 10 points is level 1; 20 power at 10 per level adds 2; level 3 is 70 points.
        self.assertEqual(
            grant_points_from_power(10, power=20, sensitivity=Decimal(1), config=self.config()),
            70,
        )

    def test_power_never_opens_a_grant_nobody_wrote(self) -> None:
        self.assertEqual(
            grant_points_from_power(0, power=50, sensitivity=Decimal(1), config=self.config()), 0
        )

    @settings(max_examples=30, deadline=None)
    @given(
        base=st.integers(min_value=1, max_value=4),
        power=st.integers(min_value=0, max_value=60),
        per_level=st.integers(min_value=1, max_value=30),
    )
    def test_more_power_never_lowers_a_level(self, base: int, power: int, per_level: int) -> None:
        config = CapabilityPowerConfig(pk=1, power_per_level=per_level)
        levels = capability_levels_from_power(
            Decimal(base), power=power, sensitivity=Decimal(1), config=config
        )
        self.assertGreaterEqual(levels, Decimal(base))


class CapabilityLevelJourneys(CapabilityLevelAssertions, JourneyCase):
    """The same cases on the Postgres tier, through the real condition and capability rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.build_ladder()

    def test_a_character_losing_a_level_of_a_capability_loses_one_step(self) -> None:
        self.check_a_one_level_penalty_is_one_step_down_the_curve()
        self.check_a_whole_level_penalty_blocks_level_one()
