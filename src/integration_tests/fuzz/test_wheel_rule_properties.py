"""Fuzz: when a wheel spins (#5373, call 32).

The rule, from the issue:

    32. One rule decides whether the wheel spins [...]. It spins when any outcome the check
    can lead to is ticked "Can kill", when the success level that came up has an outcome
    ticked "Spin the wheel", or when the roll is a social action and the roller is not in an
    unfinished fight.

A standoff, the stretch before round one while a group is still undecided, is not a fight.

The property is generated over pools of outcomes with either tick on any success level, the
success level that came up (or none), whether the roll is a social action, and where the
roller stands: out of any fight, in one, in a standoff, or done with one. The fights and the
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

    @given(pools, landings, st.booleans(), standings)
    # A result that can kill, on a level that did not come up, in a fight.
    @example([("Critical Failure", True, False)], "Success", False, "in a fight's round")
    # The tick on the level that came up, and the same tick on another level.
    @example([("Success", False, True)], "Success", False, "in a fight's round")
    @example([("Failure", False, True)], "Success", False, "never in one")
    # A social action out of a fight, in a standoff and in a fight.
    @example([], "Success", True, "never in one")
    @example([], "Success", True, "in a standoff")
    @example([], "Success", True, "in a fight's round")
    @example([("Success", False, False)], "Success", False, "never in one")
    @settings(max_examples=150, deadline=None)
    def test_the_wheel_spins_only_for_a_kill_a_ticked_level_or_a_social_action_out_of_a_fight(
        self,
        pool: list[tuple[str, bool, bool]],
        landed: str | None,
        is_social_action: bool,
        standing: str,
    ) -> None:
        """It spins when any outcome can kill, when the level that came up has an outcome ticked "Spin the wheel", or for a social action by someone not in an unfinished fight (call 32)."""  # noqa: E501 - the rule is stated on one line
        spins = should_spin(
            rows=self._weighted(pool),
            landed_outcome=None if landed is None else self.levels[landed],
            is_social_action=is_social_action,
            roller_sheet=self.rollers[standing],
        )

        can_kill = any(row_can_kill for _level, row_can_kill, _spin in pool)
        ticked_where_it_landed = any(spin and level == landed for level, _kill, spin in pool)
        social_out_of_a_fight = is_social_action and standing in OUT_OF_A_FIGHT
        self.assertEqual(spins, can_kill or ticked_where_it_landed or social_out_of_a_fight)
