"""Fuzz: which outcomes a draw that harms the body reads (#5664).

The rule:

    In a draw that harms the body, a failure level the pool has no outcome for reads the
    outcomes of the nearest milder failure level, never Partial Success. Every other draw
    reads the outcomes of the level that came up, or none. The roll keeps the level it
    landed on.

The pool is the outcomes left after the caller took any out, so a botch whose death outcome
was taken out reads the failure outcomes. Levels above Critical Success read a lower level
by their own rule (#5381) and are not drawn here. The outcome rows are never saved.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.types import WeightedConsequence
from world.checks.consequence_resolution import select_consequence_from_result
from world.checks.models import Consequence
from world.checks.test_helpers import make_check_result
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckOutcomeFactory

CRITICAL_SUCCESS = CANONICAL_OUTCOME_LEVELS["Critical Success"]
NAMES = tuple(name for name, level in CANONICAL_OUTCOME_LEVELS.items() if level <= CRITICAL_SUCCESS)


class ADrawThatHarmsTheBodyNeverReadsABotchAsMilder(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.levels = {
            name: CheckOutcomeFactory(name=name, success_level=CANONICAL_OUTCOME_LEVELS[name])
            for name in NAMES
        }

    @given(st.lists(st.sampled_from(NAMES), max_size=5), st.sampled_from(NAMES), st.booleans())
    # A botch with no outcome of its own, in a draw that harms and in one that does not.
    @example(["Success", "Failure"], "Critical Failure", True)
    @example(["Success", "Failure"], "Critical Failure", False)
    # Partial Success is never read for a failure.
    @example(["Partial Success"], "Failure", True)
    @settings(max_examples=150, deadline=None)
    def test_the_level_drawn_from(self, pool: list[str], landed: str, harms: bool) -> None:
        """A harming botch reads the nearest milder failure; others read their own level."""
        weighted = [
            WeightedConsequence(
                consequence=Consequence(outcome_tier=self.levels[name], label=f"<outcome {index}>"),
                weight=1,
                character_loss=False,
            )
            for index, name in enumerate(pool)
        ]
        rolled = self.levels[landed]

        pending = select_consequence_from_result(
            None,
            make_check_result(outcome=rolled, success_level=rolled.success_level),
            weighted,
            harms_body=harms,
        )

        level = rolled.success_level
        present = {CANONICAL_OUTCOME_LEVELS[name] for name in pool}
        expected = level if level in present else None
        if expected is None and harms and level < 0:
            expected = min((other for other in present if level < other < 0), default=None)
        drawn = pending.selected_consequence
        self.assertEqual(
            drawn.outcome_tier.success_level if isinstance(drawn, WeightedConsequence) else None,
            expected,
        )
        self.assertEqual(pending.check_result.outcome, rolled)
