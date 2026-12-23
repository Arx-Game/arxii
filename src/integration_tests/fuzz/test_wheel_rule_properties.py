"""Fuzz: when a wheel spins (#5373, call 32).

The rule, from the issue:

    32. One rule decides whether the wheel spins [...]. It spins when any outcome the check
    can lead to is ticked "Can kill", when the success level that came up has an outcome
    ticked "Spin the wheel", or when the roll is a social action and the roller is not in an
    unfinished fight.

It also spins when the outcome that was drawn is ticked "Spin the wheel" (#5664): a botched
roll in a pool with no botch outcome draws one of its failure outcomes, whose level is not
the one that came up.

A standoff, the stretch before round one while a group is still undecided, is not a fight.

The property is generated over pools of outcomes with either tick on any success level, the
success level that came up (or none), which outcome was drawn (or none), whether the roll is a
social action, and where the roller stands: out of any fight, in one, in a standoff, or done
with one. The fights and the
people in them live once in ``setUpTestData`` (a Hypothesis test's own ``setUp`` runs
outside any transaction, so it would leak rows between examples). The outcome rows are
never saved.
"""

from __future__ import annotations

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.types import WeightedConsequence
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.models import Consequence
from world.checks.theater import should_spin
from world.combat.constants import ParticipantStatus
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.standoffs.factories import StandoffGroupFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckOutcomeFactory

OUTCOME_NAMES = tuple(CANONICAL_OUTCOME_LEVELS)

#: Where a roller stands who is not in an unfinished fight.
OUT_OF_A_FIGHT = ("never in one", "in a standoff", "in a finished fight", "fled from one")
#: Where a roller stands who is in an unfinished fight.
IN_A_FIGHT = (
    "in a fight's round",
    "in a fight with a group still undecided after round one began",
    "before round one with no group to talk with",
)

#: One outcome a check can lead to: its success level, "Can kill" and "Spin the wheel".
rows = st.tuples(st.sampled_from(OUTCOME_NAMES), st.booleans(), st.booleans())
#: The outcomes of a check. Ticks are drawn rarely enough that pools with none are common.
pools = st.lists(
    st.one_of(
        st.tuples(st.sampled_from(OUTCOME_NAMES), st.just(False), st.just(False)),
        rows,
    ),
    max_size=5,
)
landings = st.one_of(st.none(), st.sampled_from(OUTCOME_NAMES))
standings = st.sampled_from(OUT_OF_A_FIGHT + IN_A_FIGHT)
#: Which outcome of the pool was drawn, counted round the pool; None for no draw.
draws = st.one_of(st.none(), st.integers(min_value=0, max_value=4))


class TheWheelSpinsByOneRule(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.levels = {
            name: CheckOutcomeFactory(name=name, success_level=level)
            for name, level in CANONICAL_OUTCOME_LEVELS.items()
        }
        cls.rollers = {name: CharacterSheetFactory() for name in OUT_OF_A_FIGHT + IN_A_FIGHT}

        def seat(
            standing: str,
            *,
            round_number: int,
            status: str = ParticipantStatus.ACTIVE,
            group: bool = False,
            finished: bool = False,
        ) -> None:
            encounter = CombatEncounterFactory(
                round_number=round_number,
                completed_at=timezone.now() if finished else None,
            )
            CombatParticipantFactory(
                encounter=encounter, character_sheet=cls.rollers[standing], status=status
            )
            if group:
                StandoffGroupFactory(encounter=encounter)

        seat("in a standoff", round_number=0, group=True)
        seat("in a finished fight", round_number=3, finished=True)
        seat("fled from one", round_number=2, status=ParticipantStatus.FLED)
        seat("in a fight's round", round_number=2)
        seat(
            "in a fight with a group still undecided after round one began",
            round_number=1,
            group=True,
        )
        seat("before round one with no group to talk with", round_number=0)

    def _weighted(self, pool: list[tuple[str, bool, bool]]) -> list[WeightedConsequence]:
        return [
            WeightedConsequence(
                consequence=Consequence(
                    outcome_tier=self.levels[level],
                    label=f"<outcome {index}>",
                    character_loss=can_kill,
                    theater=spin,
                ),
                weight=1,
                character_loss=can_kill,
            )
            for index, (level, can_kill, spin) in enumerate(pool)
        ]

    @given(pools, landings, st.booleans(), standings, draws)
    # A result that can kill, on a level that did not come up, in a fight.
    @example([("Critical Failure", True, False)], "Success", False, "in a fight's round", None)
    # The tick on the level that came up, and the same tick on another level.
    @example([("Success", False, True)], "Success", False, "in a fight's round", None)
    @example([("Failure", False, True)], "Success", False, "never in one", None)
    # A social action out of a fight, in a standoff and in a fight.
    @example([], "Success", True, "never in one", None)
    @example([], "Success", True, "in a standoff", None)
    @example([], "Success", True, "in a fight's round", None)
    @example([("Success", False, False)], "Success", False, "never in one", None)
    # A botch that drew the pool's ticked failure outcome, having none of its own.
    @example([("Failure", False, True)], "Critical Failure", False, "in a fight's round", 0)
    @settings(max_examples=150, deadline=None)
    def test_the_wheel_spins_only_for_a_kill_a_tick_or_a_social_action_out_of_a_fight(
        self,
        pool: list[tuple[str, bool, bool]],
        landed: str | None,
        is_social_action: bool,
        standing: str,
        drawn: int | None,
    ) -> None:
        """It spins when any outcome can kill, when the level that came up has an outcome ticked "Spin the wheel", when the drawn outcome is ticked (#5664), or for a social action by someone not in an unfinished fight (call 32)."""  # noqa: E501 - the rule is stated on one line
        weighted = self._weighted(pool)
        drawn_index = None if drawn is None or not pool else drawn % len(pool)

        spins = should_spin(
            rows=weighted,
            selected=None if drawn_index is None else weighted[drawn_index],
            landed_outcome=None if landed is None else self.levels[landed],
            is_social_action=is_social_action,
            roller_sheet=self.rollers[standing],
        )

        can_kill = any(row_can_kill for _level, row_can_kill, _spin in pool)
        ticked_where_it_landed = any(spin and level == landed for level, _kill, spin in pool)
        social_out_of_a_fight = is_social_action and standing in OUT_OF_A_FIGHT
        ticked_draw = drawn_index is not None and pool[drawn_index][2]
        self.assertEqual(
            spins, can_kill or ticked_where_it_landed or ticked_draw or social_out_of_a_fight
        )
