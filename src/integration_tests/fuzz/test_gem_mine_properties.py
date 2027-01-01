"""Fuzz: how rare each rung of a mined gem is (#6172).

The rules, from the issue and ``docs/systems/items.md`` (Holding production): whatever a mine's
quality, a better gem level, size or purity is less likely than the one below it, and a better
mine never makes the best one less likely.
"""

from __future__ import annotations

from unittest import TestCase

from hypothesis import given, strategies as st

from world.items.gems.constants import GEM_GRADE_ODDS, GEM_LEVEL_ODDS
from world.items.gems.mining import rung_weights

_LADDERS = st.sampled_from([GEM_LEVEL_ODDS, GEM_GRADE_ODDS])
#: Which levels have gem types is up to staff, so any set of them can be the ladder.
_RANKS = st.lists(st.integers(1, 15), min_size=2, max_size=15, unique=True).map(sorted)
_QUALITY = st.integers(0, 40_000)


class RareStonesStayRare(TestCase):
    @given(odds=_LADDERS, ranks=_RANKS, quality=_QUALITY)
    def test_each_rung_is_rarer_than_the_one_below(self, odds, ranks, quality) -> None:
        weights = rung_weights(ranks, quality, odds)
        self.assertEqual(weights, sorted(set(weights), reverse=True))
        self.assertGreater(weights[-1], 0)

    @given(odds=_LADDERS, ranks=_RANKS, quality=_QUALITY, better=st.integers(1, 1000))
    def test_a_better_mine_finds_the_best_more_often(self, odds, ranks, quality, better) -> None:
        def chance_of_best(boost: int) -> float:
            weights = rung_weights(ranks, boost, odds)
            return weights[-1] / sum(weights)

        self.assertGreaterEqual(chance_of_best(quality + better), chance_of_best(quality))
