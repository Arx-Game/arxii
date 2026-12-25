"""Fuzz: the one consequence selection function (#5373).

``select_consequence_from_result`` draws the consequence a roll lands on from a pool that
spans several success levels. The properties are generated over pools with rows at any
subset of levels, any landed level, and both settings of the character state the draw reads.

A level above Critical Success that the pool holds no row for reads the nearest lower success
level that has one (#5381), and the result keeps the level it landed on.
"""

from __future__ import annotations

from collections.abc import Container
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.types import WeightedConsequence
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.consequence_resolution import (
    select_consequence,
    select_consequence_from_result,
)
from world.checks.factories import CheckTypeFactory
from world.checks.models import Consequence
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult, PendingResolution
from world.traits.factories import CheckOutcomeFactory

LEVELS = tuple(range(-3, 4))
CRITICAL_SUCCESS = 2

#: A row is its weight and whether it can kill.
rows = st.lists(st.tuples(st.integers(1, 5), st.booleans()), min_size=1, max_size=3)

#: Rows at any subset of the levels, a landed level, and the character state.
pools = st.dictionaries(st.sampled_from(LEVELS), rows, max_size=len(LEVELS))
landed_levels = st.sampled_from(LEVELS)
flags = st.booleans()


def level_read(pool: Container[int], landed: int) -> int:
    """The level whose rows ``landed`` draws among: its own, or by the #5381 rule a lower one."""
    if landed in pool or landed <= CRITICAL_SUCCESS:
        return landed
    return next((level for level in range(landed - 1, 0, -1) if level in pool), landed)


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
    @example({1: [(1, False)], 0: [(1, False)]}, 3, False)
    @example({1: [(1, True)], -1: [(1, False)]}, 3, True)
    @example({1: [(10, False), (90, False)], 0: [(1, False)]}, 1, False)
    @example({1: [(10, False)]}, 0, False)
    @example({}, 1, False)
    def test_selection_falls_back_to_nearest_level_with_eligible_row(
        self, drawn: dict[int, list[tuple[int, bool]]], landed: int, flag: bool
    ) -> None:
        """When no row of the landed level is eligible, selection falls back to the nearest
        level with an eligible row, the better level on a tie."""
        pool = self._pool(drawn)

        self._assert_drawn(self._select(pool, landed, flag), pool, landed, flag)

    @settings(max_examples=30)
    @given(pools, landed_levels, flags)
    @example({1: [(1, False)], -1: [(1, False)]}, 1, False)
    @example({1: [(1, False)], -1: [(1, False)]}, 2, False)
    @example({1: [(10000, True), (1, False)], -1: [(1, False)]}, 1, True)
    @example({}, 1, False)
    def test_a_check_draws_from_the_level_its_own_roll_lands_on(
        self, drawn: dict[int, list[tuple[int, bool]]], landed: int, protected: bool
    ) -> None:
        """``select_consequence`` rolls the check itself. A roller with a positive roll modifier
        is protected from a result that kills."""
        pool = self._pool(drawn)
        roller = CharacterSheetFactory(rollmod=5 if protected else 0).character

        with force_check_outcome(self.outcomes[landed]):
            pending = select_consequence(
                roller,
                CheckTypeFactory(),
                0,
                [row for level in sorted(pool) for row in pool[level]],
            )

        self._assert_drawn(pending, pool, landed, protected)

    def _assert_drawn(
        self,
        pending: PendingResolution,
        pool: dict[int, list[Consequence]],
        landed: int,
        flag: bool,
    ) -> None:
        """The level the draw settles on, and a row of it, both worked out from the rules."""

        def eligible(level: int) -> list[Consequence]:
            return [row for row in pool[level] if not (flag and row.character_loss)]

        levels_with_eligible_row = [level for level in pool if eligible(level)]
        read = level_read(pool, landed)
        if read not in pool:
            expected_level, expected_rows = landed, []
        elif eligible(read) or not levels_with_eligible_row:
            expected_level, expected_rows = landed, eligible(read) or pool[read]
        else:
            expected_level = min(levels_with_eligible_row, key=lambda n: (abs(n - landed), -n))
            expected_rows = eligible(expected_level)

        assert pending.check_result.success_level == expected_level
        selected = pending.selected_consequence
        if expected_rows:
            assert isinstance(selected, WeightedConsequence)
            assert selected.consequence in expected_rows
        else:
            assert not isinstance(selected, WeightedConsequence)
            assert (selected.pk, selected.label) == (None, self.outcomes[landed].name)

    @given(pools, landed_levels, flags)
    @example({1: [(1, False)]}, 3, False)
    def test_returned_outcome_is_the_selected_rows_tier(
        self, drawn: dict[int, list[tuple[int, bool]]], landed: int, flag: bool
    ) -> None:
        """The returned check result's outcome is the selected row's outcome tier, but for a
        row read from below, which leaves the result where it landed."""
        pending = self._select(self._pool(drawn), landed, flag)

        selected_tier = pending.selected_consequence.outcome_tier
        if selected_tier == self.outcomes[level_read(drawn, landed)]:
            assert pending.check_result.outcome == self.outcomes[landed]
        else:
            assert pending.check_result.outcome == selected_tier
