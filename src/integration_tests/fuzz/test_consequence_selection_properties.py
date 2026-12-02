"""Fuzz: the one consequence selection function (#5373).

``select_consequence_from_result`` draws the consequence a roll lands on from a pool that
spans several success levels. The properties are generated over pools with rows at any
subset of levels, any landed level, and both settings of the character state the draw reads.
"""

from __future__ import annotations

from unittest.mock import patch

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.types import WeightedConsequence
from evennia_extensions.factories import ObjectDBFactory
from world.checks.consequence_resolution import select_consequence_from_result
from world.checks.models import Consequence
from world.checks.types import CheckResult, PendingResolution
from world.traits.factories import CheckOutcomeFactory

LEVELS = tuple(range(-3, 4))

#: A row is its weight and whether it can kill.
rows = st.lists(st.tuples(st.integers(1, 5), st.booleans()), min_size=1, max_size=3)

#: Rows at any subset of the levels, a landed level, and the character state.
pools = st.dictionaries(st.sampled_from(LEVELS), rows, max_size=len(LEVELS))
landed_levels = st.sampled_from(LEVELS)
flags = st.booleans()


class TheOneSelectionFunction(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = ObjectDBFactory(db_key="<roller>")
        cls.outcomes = {
            level: CheckOutcomeFactory(name=f"<level {level}>", success_level=level)
            for level in LEVELS
        }

    def _roll(self, level: int) -> CheckResult:
        return CheckResult(
            check_type=None,  # type: ignore[arg-type]
            outcome=self.outcomes[level],
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

    def _pool(self, pool: dict[int, list[tuple[int, bool]]]) -> dict[int, list[Consequence]]:
        return {
            level: [
                Consequence(
                    outcome_tier=self.outcomes[level],
                    label=f"<row {level} {index}>",
                    weight=weight,
                    character_loss=loss,
                )
                for index, (weight, loss) in enumerate(level_rows)
            ]
            for level, level_rows in pool.items()
        }

    def _select(
        self, pool: dict[int, list[Consequence]], landed: int, flag: bool
    ) -> PendingResolution:
        passed = [row for level in sorted(pool) for row in pool[level]]
        with patch("world.checks.services.get_rollmod", return_value=1 if flag else 0):
            return select_consequence_from_result(self.character, self._roll(landed), passed)

    @given(pools, landed_levels, flags)
    @example({0: [(1, True)], -1: [(1, False)], 1: [(1, False)]}, 0, True)
    @example({0: [(1, True)], -2: [(1, False)], 1: [(1, False)]}, 0, True)
    @example({0: [(1, True)], -1: [(1, False)], 2: [(1, False)]}, 0, True)
    def test_selection_falls_back_to_nearest_level_with_eligible_row(
        self, drawn: dict[int, list[tuple[int, bool]]], landed: int, flag: bool
    ) -> None:
        """When no row of the landed level is eligible, selection falls back to the nearest
        level with an eligible row, the better level on a tie."""
        pool = self._pool(drawn)
        pending = self._select(pool, landed, flag)

        def eligible(level: int) -> list[Consequence]:
            return [row for row in pool[level] if not (flag and row.character_loss)]

        levels_with_eligible_row = [level for level in pool if eligible(level)]
        if landed not in pool:
            expected_level, expected_rows = landed, []
        elif eligible(landed) or not levels_with_eligible_row:
            expected_level, expected_rows = landed, eligible(landed) or pool[landed]
        else:
            expected_level = min(levels_with_eligible_row, key=lambda n: (abs(n - landed), -n))
            expected_rows = eligible(expected_level)

        assert pending.check_result.success_level == expected_level
        selected = pending.selected_consequence
        if expected_rows:
            assert isinstance(selected, WeightedConsequence)
            assert selected.consequence in expected_rows
        else:
            assert selected.pk is None

    @given(pools, landed_levels, flags)
    def test_returned_outcome_is_the_selected_rows_tier(
        self, drawn: dict[int, list[tuple[int, bool]]], landed: int, flag: bool
    ) -> None:
        """The returned check result's outcome is the selected row's outcome tier."""
        pending = self._select(self._pool(drawn), landed, flag)

        assert pending.check_result.outcome == pending.selected_consequence.outcome_tier
