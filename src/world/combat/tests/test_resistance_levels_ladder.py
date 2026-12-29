"""A resistance is read as levels on the check ladder, and the ladder's end is an error (#5350)."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.test_helpers import SeededLevelLadderMixin
from world.combat.constants import OpponentTier
from world.combat.factories import CombatOpponentFactory, OpponentTierTemplateFactory
from world.combat.services.damage_level import (
    TOUGHNESS_CHECK_TYPE_NAME,
    attacker_base_level,
    resistance_levels,
    toughness_level,
)
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.traits.factories import ensure_level_ladder

# The seeded ladder starts at 18 points and widens by 8 a level to level 30, so level 30 is
# 18 + 8 * 29 = 250 points. A holder at level 1 stands on 18, so the most resistance the ladder
# can place for her is 250 - 18 = 232 points.
LEVEL_ONE_HOLDER = 1
MOST_RESISTANCE_FROM_LEVEL_ONE = 232


class ResistanceLevelsLadderTests(SeededLevelLadderMixin, TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.damage_type = DamageTypeFactory(name="<Test flame>")
        cls.template = ConditionTemplateFactory(name="<Test ward>")

    def _holder_with(self, points: int):
        character = CharacterFactory()
        ConditionResistanceModifierFactory(
            condition=self.template, damage_type=self.damage_type, modifier_value=points
        )
        ConditionInstanceFactory(target=character, condition=self.template)
        character.conditions.invalidate()
        return character

    def _levels(self, character) -> Decimal:
        return resistance_levels(
            character, holder_level=LEVEL_ONE_HOLDER, damage_type=self.damage_type
        )

    def test_a_resistance_the_ladder_reaches_reads_as_levels(self) -> None:
        character = self._holder_with(MOST_RESISTANCE_FROM_LEVEL_ONE)

        # 18 + 232 is level 30's own 250 points: 29 levels above the holder's level 1.
        self.assertEqual(self._levels(character), Decimal(29))

    @tag("regression")
    def test_a_resistance_past_the_ladders_top_is_an_error_not_none(self) -> None:
        """Regression for #5350. A resistance one point past the top of the ladder read as 0
        levels, so the biggest wards counted for nothing. An undefined level is an error."""
        character = self._holder_with(MOST_RESISTANCE_FROM_LEVEL_ONE + 1)

        with self.assertRaises(ModifierConfigError):
            self._levels(character)


class AttackerBaseLevelLadderTests(TestCase):
    """The level an attack's points reach is read on the ladder, and a missing row is an error."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()

    @tag("regression")
    def test_an_attack_on_a_ladder_with_no_rows_is_an_error_not_level_0(self) -> None:
        """Regression for #5350. With no baseline rows an attack's level read as 0, so every
        attack looked like a level 0 one and nothing said why. An undefined level is an error,
        and ``Action.run`` logs it and refuses in the shared line."""
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).delete()
        with self.assertRaises(ModifierConfigError):
            attacker_base_level(self.sheet, self.check_type)

    @tag("regression")
    def test_an_attack_rated_past_the_ladders_top_is_an_error_not_level_0(self) -> None:
        """Regression for #5350. The same read swallowed a rating past the top authored row.
        Level 30 is 250 points and its five tiers 120 more."""
        ensure_level_ladder()
        with patch("world.checks.services.compute_check_rating", return_value=371):
            with self.assertRaises(ModifierConfigError):
                attacker_base_level(self.sheet, self.check_type)
        with patch("world.checks.services.compute_check_rating", return_value=370):
            self.assertEqual(attacker_base_level(self.sheet, self.check_type), Decimal(30))


class ToughnessLadderTests(TestCase):
    """The levels a target's toughness is built from are read on the ladder, never as 0."""

    @tag("regression")
    def test_a_character_on_a_ladder_with_no_rows_has_no_toughness_not_0(self) -> None:
        """Regression for #5350. With no baseline rows her own level's share of toughness read
        as 0 levels, so she was as soft as a level 0 target and nothing said why."""
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).delete()
        sheet = CharacterSheetFactory()

        with self.assertRaises(ModifierConfigError):
            toughness_level(sheet, damage_type=None)

    @tag("regression")
    def test_an_opponents_soak_past_the_ladders_top_is_an_error_not_0(self) -> None:
        """Regression for #5350. A soak the ladder could not place counted for nothing."""
        ensure_level_ladder()
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK)
        opponent = CombatOpponentFactory(tier=OpponentTier.MOOK, level=1, soak_value=233)

        with self.assertRaises(ModifierConfigError):
            toughness_level(opponent, damage_type=None)

    def test_an_opponents_soak_the_ladder_reaches_reads_as_levels(self) -> None:
        ensure_level_ladder()
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK)
        opponent = CombatOpponentFactory(tier=OpponentTier.MOOK, level=1, soak_value=232)

        # The opponent's own level 1 plus 232 points, which reach level 30 from level 1.
        self.assertEqual(toughness_level(opponent, damage_type=None), Decimal(1) + Decimal(29))

    @tag("regression")
    def test_a_condition_on_the_toughness_check_past_the_ladders_top_is_an_error_not_0(
        self,
    ) -> None:
        """Regression for #5350. A condition's points on the toughness check, past the ladder,
        read as 0 levels."""
        ensure_level_ladder()
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK)
        opponent = CombatOpponentFactory(tier=OpponentTier.MOOK, level=1)
        toughness = CheckTypeFactory(name=TOUGHNESS_CHECK_TYPE_NAME)
        template = ConditionTemplateFactory(name="<Test bulwark>")
        ConditionCheckModifierFactory(condition=template, check_type=toughness, modifier_value=233)
        ConditionInstanceFactory(target=opponent.objectdb, condition=template)
        opponent.objectdb.conditions.invalidate()

        with self.assertRaises(ModifierConfigError):
            toughness_level(opponent, damage_type=None)
