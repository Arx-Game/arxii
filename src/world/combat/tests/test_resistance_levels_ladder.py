"""A resistance is read as levels on the check ladder, and the ladder's end is an error (#5350)."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import SeededLevelLadderMixin
from world.combat.services.damage_level import attacker_base_level, resistance_levels
from world.conditions.factories import (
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
        with self.assertRaises(ModifierConfigError):
            attacker_base_level(self.sheet, self.check_type)

    @tag("regression")
    def test_an_attack_rated_past_the_ladders_top_is_an_error_not_level_0(self) -> None:
        """Regression for #5350. The same read swallowed a rating past the top authored row."""
        ensure_level_ladder()
        with patch("world.checks.services.compute_check_rating", return_value=251):
            with self.assertRaises(ModifierConfigError):
                attacker_base_level(self.sheet, self.check_type)
        with patch("world.checks.services.compute_check_rating", return_value=250):
            self.assertEqual(attacker_base_level(self.sheet, self.check_type), Decimal(30))
