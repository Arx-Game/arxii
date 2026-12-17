"""Fuzz: the level seam keeps its order over the seeded ladder (#5424).

``world.checks.levels`` moves between check points, sized modifiers and lane values on one
ladder of levels. Each property states a rule from the spec ("How damage works") and is
generated over the whole seeded ladder, so a retuned table that breaks the rule fails here:

- more points never reach a lower level;
- a modifier is worth no more to a higher-level holder than to a lower-level one;
- a higher damage level never has a lower minimum damage;
- a lane read at a whole level is the value the spec gives for that level.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.constants import ModifierLane, ModifierSize
from world.checks.levels import damage_range, level_share, points_to_level, value_at_level
from world.seeds.modifier_values import seed_modifier_value_tables

_MAX_LEVEL = 30
#: The seeded ladder ends at level 30, where the check lane has 18 + 8 x 29 points, and points
#: past the top row have no level to read. The biggest size (Massive) is 300 percent of a level's
#: width, so a modifier steps up to three levels above its level, and a holder takes those points
#: on top of its own baseline: the top three levels are read but never stepped from.
_TOP_POINTS = 18 + 8 * (_MAX_LEVEL - 1)
_STEPPABLE_LEVELS = _MAX_LEVEL - 3
_levels = st.decimals(min_value=0, max_value=_MAX_LEVEL + 3, places=2)

#: The damage range the spec table gives at levels 1 to 8, minimum and maximum.
_SPEC_DAMAGE_RANGES = (
    (10, 15),
    (15, 22),
    (22, 34),
    (34, 51),
    (51, 76),
    (76, 114),
    (114, 171),
    (171, 256),
)
#: What the spec gives each lane at a whole level: the check lane is 18 points at level 1 and 8
#: more at each level after (the rank ladder), toughness is the same ladder, damage and healing
#: share the range table, health is 20, 25 and 30 at levels 1 to 3, and the barrier pool is 40
#: at level 3.
_SPEC_LANE_VALUES: tuple[tuple[str, int, int], ...] = (
    *(
        (lane, level, 18 + 8 * (level - 1))
        for lane in (ModifierLane.CHECK, ModifierLane.TOUGHNESS)
        for level in range(1, _MAX_LEVEL + 1)
    ),
    *(
        (lane, level, low)
        for level, (low, _) in enumerate(_SPEC_DAMAGE_RANGES, start=1)
        for lane in (ModifierLane.DAMAGE_MIN, ModifierLane.HEALING_MIN)
    ),
    *(
        (lane, level, high)
        for level, (_, high) in enumerate(_SPEC_DAMAGE_RANGES, start=1)
        for lane in (ModifierLane.DAMAGE_MAX, ModifierLane.HEALING_MAX)
    ),
    (ModifierLane.HEALTH, 1, 20),
    (ModifierLane.HEALTH, 2, 25),
    (ModifierLane.HEALTH, 3, 30),
    (ModifierLane.BARRIER_POOL, 3, 40),
)


class LevelSeamProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_modifier_value_tables()

    @settings(deadline=None, max_examples=60)
    @given(first=st.integers(0, _TOP_POINTS), second=st.integers(0, _TOP_POINTS))
    def test_more_points_never_reach_a_lower_level(self, first: int, second: int) -> None:
        low, high = sorted((first, second))
        self.assertLessEqual(points_to_level(low), points_to_level(high))

    @settings(deadline=None, max_examples=60)
    @given(
        size=st.sampled_from(ModifierSize.values),
        modifier_level=st.integers(1, _STEPPABLE_LEVELS),
        holder_level=st.integers(1, _STEPPABLE_LEVELS),
        higher_by=st.integers(0, _STEPPABLE_LEVELS),
    )
    def test_a_modifier_is_worth_no_more_to_a_higher_level_holder(
        self, size: int, modifier_level: int, holder_level: int, higher_by: int
    ) -> None:
        higher = min(holder_level + higher_by, _STEPPABLE_LEVELS)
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

    @settings(deadline=None, max_examples=2 * len(_SPEC_LANE_VALUES))
    @given(row=st.sampled_from(_SPEC_LANE_VALUES))
    def test_a_lane_read_at_a_whole_level_is_the_specs_value(
        self, row: tuple[str, int, int]
    ) -> None:
        lane, level, expected = row
        self.assertEqual(value_at_level(Decimal(level), lane), Decimal(expected))
