"""Fuzz: a typed bonus is worth the same share of a rank at every level (ADR-6099).

David, 2026-12-30: "We probably shouldn't have 'small fixed bonuses' at all, either things that
are aggregated into a total as the base, or mods which are level-based percentage of a rank
increases". So the number typed on a condition or a room is tenths of a rank: 4 is 40% of
whatever a rank costs at the level of the character who rolls.

The ladder's steps double, so a bonus read at the wrong level, or as plain points, shows.
Every expected number comes from the ladder and the typed number, never from the game's sums.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.services import collect_check_modifiers
from world.checks.test_helpers import seed_doubling_ladder
from world.classes.factories import CharacterClassLevelFactory
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneCheckModifier
from world.traits.factories import CheckSystemSetupFactory

FEWER = settings(max_examples=25, deadline=None)

# What a rank costs from each level of the doubling ladder: 20 points at level 1, 40 at 2.
# Level 10 is the top of the ladder, so a rank there costs what the last step cost.
RANK_COST = {level: 10 * 2**level for level in range(1, 10)} | {10: 10 * 2**9}

levels = st.integers(1, 10)
typed = st.integers(-20, 20)


def share(tenths: int, level: int) -> int:
    """``tenths`` of a rank at ``level``, to the nearest point."""
    points = Decimal(tenths) * RANK_COST[level] / 10
    size = abs(points).to_integral_value(rounding=ROUND_HALF_UP)
    return int(size if points >= 0 else -size)


class ATypedBonusIsAShareOfARank(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        CheckSystemSetupFactory.create()
        seed_doubling_ladder()

    def _sheet(self, level: int) -> CharacterSheet:
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        return sheet

    @FEWER
    @given(level=levels, tenths=typed)
    @example(level=1, tenths=4)
    @example(level=3, tenths=4)
    @example(level=6, tenths=4)
    @example(level=10, tenths=4)
    def test_a_condition_and_a_room(self, level: int, tenths: int) -> None:
        flush_cache()
        sheet, check = self._sheet(level), CheckTypeFactory()
        condition = ConditionTemplateFactory()
        ConditionCheckModifierFactory(condition=condition, check_type=check, modifier_value=tenths)
        ConditionInstanceFactory(target=sheet.character, condition=condition)

        self.assertEqual(collect_check_modifiers(sheet, check).total, share(tenths, level))

        room_check, scene = CheckTypeFactory(), SceneFactory()
        SceneCheckModifier.objects.create(scene=scene, check_type=room_check, modifier_value=tenths)
        self.assertEqual(
            collect_check_modifiers(sheet, room_check, scene=scene).total, share(tenths, level)
        )
