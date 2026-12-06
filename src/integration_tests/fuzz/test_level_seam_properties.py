"""Fuzz: the level seam keeps its order over the seeded ladder (#5424).

``world.checks.levels`` moves between check points, sized modifiers and lane values on one
ladder of levels. Each property states a rule from the spec ("How damage works") and is
generated over the whole seeded ladder, so a retuned table that breaks the rule fails here:

- more points never reach a lower level;
- a modifier is worth no more to a higher-level holder than to a lower-level one;
- a higher damage level never has a lower minimum damage;
- a lane read at a whole level is that level's row.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.constants import ModifierLane, ModifierSize
from world.checks.levels import damage_range, level_share, points_to_level, value_at_level
from world.checks.modifier_values import load_baselines
from world.seeds.modifier_values import seed_modifier_value_tables

_MAX_POINTS = 400
_MAX_LEVEL = 30
_LEVEL_LANES = (
    ModifierLane.CHECK,
    ModifierLane.DAMAGE_MIN,
    ModifierLane.DAMAGE_MAX,
    ModifierLane.HEALING_MIN,
    ModifierLane.HEALING_MAX,
    ModifierLane.HEALTH,
    ModifierLane.TOUGHNESS,
    ModifierLane.BARRIER_POOL,
)
_levels = st.decimals(min_value=0, max_value=_MAX_LEVEL + 3, places=2)


class LevelSeamProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_modifier_value_tables()

    @settings(deadline=None, max_examples=60)
    @given(low=st.integers(0, _MAX_POINTS), extra=st.integers(0, _MAX_POINTS))
    def test_more_points_never_reach_a_lower_level(self, low: int, extra: int) -> None:
        self.assertLessEqual(points_to_level(low), points_to_level(low + extra))

    @settings(deadline=None, max_examples=60)
    @given(
        size=st.sampled_from(ModifierSize.values),
        modifier_level=st.integers(1, _MAX_LEVEL),
        holder_level=st.integers(1, _MAX_LEVEL),
        higher_by=st.integers(0, _MAX_LEVEL),
    )
    def test_a_modifier_is_worth_no_more_to_a_higher_level_holder(
        self, size: int, modifier_level: int, holder_level: int, higher_by: int
    ) -> None:
        higher = min(holder_level + higher_by, _MAX_LEVEL)
        self.assertLessEqual(
            level_share(size, modifier_level=modifier_level, holder_level=higher),
            level_share(size, modifier_level=modifier_level, holder_level=holder_level),
        )

    @settings(deadline=None, max_examples=60)
    @given(first=_levels, second=_levels)
    def test_a_higher_damage_level_never_has_a_lower_minimum(
        self, first: Decimal, second: Decimal
    ) -> None:
        low, high = sorted((first, second))
        self.assertLessEqual(damage_range(low)[0], damage_range(high)[0])

    @settings(deadline=None, max_examples=60)
    @given(lane=st.sampled_from(_LEVEL_LANES), level=st.integers(1, _MAX_LEVEL))
    def test_a_lane_read_at_a_whole_level_is_that_levels_row(self, lane: str, level: int) -> None:
        self.assertEqual(
            value_at_level(Decimal(level), lane), Decimal(load_baselines(lane).baseline(level))
        )
