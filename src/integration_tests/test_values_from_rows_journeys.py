"""The values that used to be constants are read from rows, and staff retune them (#5350).

A tier's toughness offset, the check modifier an effort level adds, the range a location
stat is held to, and the vow size step are all numbers staff tune (the owner ruled every one a
placeholder). This module varies one row at a time and watches the game follow it:

- the boss tier row's ``toughness_levels`` moves an opponent's toughness;
- an effort level's ``EffortCheckModifier`` moves a check made at that effort, and a level with
  no row raises instead of rolling as zero;
- a stat's ``LocationStatBound`` moves what a room reads;
- a vow's size step walks the authored baseline rows, so a doubling ladder moves it by more
  than the width at the start level would.

The assertions live in one mixin. ``ValuesFromRowsTests`` runs them on the fast tier (SQLite)
and ``BossTierRowJourney`` runs the first one against the boss fight scenario's own boss
(PostgreSQL, ``JourneyCase``).
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSize
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory, CheckTypeTraitFactory
from world.checks.modifier_values import BaselineTable, ValueTable
from world.checks.services import perform_check
from world.checks.test_helpers import seed_doubling_ladder
from world.combat.constants import OpponentTier
from world.combat.factories import CombatOpponentFactory, OpponentTierTemplateFactory
from world.combat.models import CombatOpponent, OpponentTierTemplate
from world.combat.services.damage_level import tier_toughness_levels, toughness_level
from world.fatigue.constants import EffortLevel
from world.fatigue.models import EffortCheckModifier
from world.fatigue.services import effort_check_modifier
from world.locations.constants import LocationParentType, StatKey
from world.locations.models import LocationStatBound, LocationValueOverride
from world.locations.services import effective_value, stat_bounds
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import (
    CharacterTraitValue,
    PointConversionRange,
    Trait,
    TraitCategory,
    TraitType,
)

#: A boss tier's offset under the rows the old constants held, used as the starting row.
OLD_BOSS_OFFSET = Decimal(2)
OLD_EXTREME_EFFORT = 4
OLD_LIGHTING_BOUNDS = (-2, 2)


def seed_value_rows() -> None:
    """The three row sets as the old constants held them, so a test varies one of them."""
    for tier, offset in (
        (OpponentTier.MOOK, 0),
        (OpponentTier.ELITE, 1),
        (OpponentTier.BOSS, 2),
        (OpponentTier.HERO_KILLER, 3),
    ):
        OpponentTierTemplate.objects.update_or_create(
            tier=tier, defaults={"base_health": 30, "toughness_levels": Decimal(offset)}
        )
    for effort_level, value in (
        (EffortLevel.VERY_LOW, -3),
        (EffortLevel.LOW, -1),
        (EffortLevel.MEDIUM, 0),
        (EffortLevel.HIGH, 2),
        (EffortLevel.EXTREME, OLD_EXTREME_EFFORT),
    ):
        EffortCheckModifier.objects.update_or_create(
            effort_level=effort_level, defaults={"modifier_value": value}
        )
    for stat_key in StatKey:
        low, high = OLD_LIGHTING_BOUNDS if stat_key == StatKey.LIGHTING else (0, 100)
        LocationStatBound.objects.update_or_create(
            stat_key=stat_key, defaults={"minimum": low, "maximum": high}
        )


def set_boss_offset(levels: Decimal) -> None:
    """Retune the boss tier's row, the way staff do in the admin."""
    row = OpponentTierTemplate.objects.get(tier=OpponentTier.BOSS)
    row.toughness_levels = levels
    row.save()


class BossToughnessAssertions:
    """The boss tier row moves an opponent's toughness; used on any boss opponent."""

    def assert_boss_toughness_follows_row(self, boss: CombatOpponent) -> None:
        set_boss_offset(OLD_BOSS_OFFSET)
        before = toughness_level(boss, damage_type=None)
        self.assertEqual(tier_toughness_levels(OpponentTier.BOSS), OLD_BOSS_OFFSET)  # type: ignore[attr-defined]

        set_boss_offset(Decimal(4))

        after = toughness_level(boss, damage_type=None)
        self.assertEqual(tier_toughness_levels(OpponentTier.BOSS), Decimal(4))  # type: ignore[attr-defined]
        self.assertEqual(after - before, Decimal(2))  # type: ignore[attr-defined]  # 4 now, 2 before

    def assert_missing_tier_row_raises(self, boss: CombatOpponent) -> None:
        OpponentTierTemplate.objects.get(tier=OpponentTier.BOSS).delete()

        with self.assertRaises(ModifierConfigError):  # type: ignore[attr-defined]
            toughness_level(boss, damage_type=None)


class ValuesFromRowsTests(BossToughnessAssertions, TestCase):
    """Fast-tier proof: every assertion of the journey's rules runs on SQLite."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_value_rows()
        seed_doubling_ladder()
        OpponentTierTemplateFactory(tier=OpponentTier.BOSS)
        cls.boss_pk = CombatOpponentFactory(tier=OpponentTier.BOSS).pk
        cls._build_check_character()

    @classmethod
    def _build_check_character(cls) -> None:
        Trait.flush_instance_cache()
        CheckSystemSetupFactory.create()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        sheet = CharacterSheetFactory()
        trait, _ = Trait.objects.get_or_create(
            name="rows_test_strength",
            defaults={"trait_type": TraitType.STAT, "category": TraitCategory.PHYSICAL},
        )
        check_type = CheckTypeFactory(
            name="rows_test_strike", category=CheckCategoryFactory(name="rows_test_category")
        )
        CheckTypeTraitFactory(check_type=check_type, trait=trait, weight=Decimal("1.0"))
        CharacterTraitValue.objects.create(character=sheet, trait=trait, value=30)
        cls.character_pk = sheet.character.pk
        cls.check_type_pk = check_type.pk

    def _boss(self) -> CombatOpponent:
        return CombatOpponent.objects.get(pk=self.boss_pk)

    def test_the_boss_tier_row_moves_toughness(self) -> None:
        self.assert_boss_toughness_follows_row(self._boss())

    def test_a_tier_with_no_row_raises_instead_of_reading_zero(self) -> None:
        self.assert_missing_tier_row_raises(self._boss())

    def test_the_effort_row_moves_a_check_made_at_that_effort(self) -> None:
        from evennia.objects.models import ObjectDB

        from world.checks.models import CheckType

        character = ObjectDB.objects.get(pk=self.character_pk)
        check_type = CheckType.objects.get(pk=self.check_type_pk)
        none = perform_check(character, check_type, target_difficulty=0, effort_level=None)
        before = perform_check(
            character, check_type, target_difficulty=0, effort_level=EffortLevel.EXTREME
        )
        self.assertEqual(before.total_points - none.total_points, OLD_EXTREME_EFFORT)

        row = EffortCheckModifier.objects.get(effort_level=EffortLevel.EXTREME)
        row.modifier_value = 7
        row.save()
        after = perform_check(
            character, check_type, target_difficulty=0, effort_level=EffortLevel.EXTREME
        )

        self.assertEqual(effort_check_modifier(EffortLevel.EXTREME), 7)
        self.assertEqual(after.total_points - none.total_points, 7)

    def test_an_effort_level_with_no_row_raises_instead_of_rolling_as_zero(self) -> None:
        from evennia.objects.models import ObjectDB

        from world.checks.models import CheckType

        EffortCheckModifier.objects.get(effort_level=EffortLevel.EXTREME).delete()

        with self.assertRaises(ModifierConfigError):
            perform_check(
                ObjectDB.objects.get(pk=self.character_pk),
                CheckType.objects.get(pk=self.check_type_pk),
                target_difficulty=0,
                effort_level=EffortLevel.EXTREME,
            )

    def test_the_lighting_row_moves_what_a_room_reads(self) -> None:
        profile = RoomProfileFactory()
        LocationValueOverride.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            stat_key=StatKey.LIGHTING,
            value=-3,
        )
        self.assertEqual(effective_value(profile.objectdb, stat_key=StatKey.LIGHTING), -2)

        row = LocationStatBound.objects.get(stat_key=StatKey.LIGHTING)
        row.minimum, row.maximum = -3, 3
        row.save()

        self.assertEqual(stat_bounds(StatKey.LIGHTING), (-3, 3))
        self.assertEqual(effective_value(profile.objectdb, stat_key=StatKey.LIGHTING), -3)

    def test_a_stat_with_no_bounds_row_raises_instead_of_reading_unbounded(self) -> None:
        LocationStatBound.objects.get(stat_key=StatKey.LIGHTING).delete()
        profile = RoomProfileFactory()

        with self.assertRaises(ModifierConfigError):
            effective_value(profile.objectdb, stat_key=StatKey.LIGHTING)

    def test_a_vow_step_walks_the_baseline_rows_not_the_start_levels_width(self) -> None:
        """Level 3 sits on a doubling ladder (70, 150, 310): the step from Full (1) to Great
        (1.5) crosses into level 4's wider segment, so the walk is 150 -> 230 (80 points),
        where the width at level 3 (80) times the half-level gap would say 40."""
        table = ValueTable(
            fractions={ModifierSize.FULL: Decimal(1), ModifierSize.GREAT: Decimal("1.5")},
            baselines=BaselineTable(levels=(1, 2, 3, 4, 5), baselines=(10, 30, 70, 150, 310)),
        )

        self.assertEqual(table.vow_step(4, 3, ModifierSize.FULL, 10), 80)
        self.assertEqual(table.vow_step(4, 3, ModifierSize.FULL, 5), 40)
        self.assertEqual(table.vow_step(-4, 3, ModifierSize.FULL, 10), -80)


class BossTierRowJourney(BossToughnessAssertions, BossFightScenarioCase):
    """The same rules against the boss fight scenario's own boss (PostgreSQL)."""

    def test_the_boss_tier_row_moves_the_scenario_bosss_toughness(self) -> None:
        seed_value_rows()

        self.assert_boss_toughness_follows_row(CombatOpponent.objects.get(pk=self.boss_pk))

    def test_a_tier_with_no_row_raises_on_the_scenario_boss(self) -> None:
        seed_value_rows()

        self.assert_missing_tier_row_raises(CombatOpponent.objects.get(pk=self.boss_pk))
