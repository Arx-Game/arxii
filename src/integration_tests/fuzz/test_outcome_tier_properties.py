"""Fuzz: moving between outcome tiers, as properties (#5697).

Four written rules act on a result's tier. Each expected value here is worked out from the
sentence that states the rule, over any set of tiers a table or a database holds:

- **A lift** (#5381 ruling 36): "One reverie can be spent on a roll. It lifts the final result
  one tier." It is the final result, so a guarantee raises it first. The ladder is the seven
  named tiers, so another system's row never stands in for one of them.
- **A table with no row at a tier** (the rule the #5381 spec sets): "A tier above Critical
  Success that has no row of its own reads the nearest LOWER success tier that has one. It
  never reads a higher tier and never crosses to a failure or a Partial Success." A tier at or
  below Critical Success reads its own row or nothing.
- **A pool fired at a graded tier it has no row for** (#3559): the authored tier nearest the
  roll on its own side, never past it.
- **A resisted roll read from the other side** (#4418): the row at the negated level, else the
  nearest on the mirrored side, "the milder one on a tie". Zero mirrors to itself.
"""

from __future__ import annotations

from unittest.mock import patch

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.types import WeightedConsequence
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.consequence_resolution import clamp_tier_to_pool, select_consequence_from_result
from world.checks.factories import CheckTypeFactory
from world.checks.models import Consequence
from world.checks.outcome_tiers import (
    level_read_by,
    lifted_outcome,
    nearest_tier_row,
    tier_read_by,
)
from world.checks.services import mirrored_outcome, perform_check
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.mechanics.constants import BOTCH_IMMUNITY_CATEGORY_NAME
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.mechanics.test_helpers import _grant_on_target
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart

#: The seven named tiers, worst to best (#5381 ruling 37 puts two above Critical Success).
LADDER = {
    -2: "Critical Failure",
    -1: "Failure",
    0: "Partial Success",
    1: "Success",
    2: "Critical Success",
    3: "Spectacular Success",
    4: "Inhumanly Successful",
}
CRITICAL_SUCCESS = 2
TOP = 4

ladder_levels = st.sampled_from(sorted(LADDER))
#: Wider than the ladder: a battle or a clash grades past it on both sides.
any_levels = st.integers(-8, 8)


def _tiers(levels) -> dict[int, CheckOutcome]:
    return {
        level: CheckOutcome.objects.create(name=f"<tier {level}>", success_level=level)
        for level in levels
    }


def _written_read_level(landed: int, held: set[int]) -> int | None:
    """The level whose row ``landed`` reads, straight from the spec's sentence."""
    if landed in held:
        return landed
    successes_below = [level for level in held if level > 0 and level < landed]
    if landed > CRITICAL_SUCCESS and successes_below:
        return max(successes_below)
    return None


class ATierWithNoRowOfItsOwn(HypothesisTestCase):
    @given(landed=ladder_levels, held=st.sets(ladder_levels))
    @example(landed=4, held={1, 2})
    @example(landed=3, held={1, 4})
    @example(landed=3, held={0, -1})
    @example(landed=2, held={1})
    @example(landed=-1, held={-2})
    def test_every_reader_of_a_table_reads_the_row_the_rule_names(
        self, landed: int, held: set[int]
    ) -> None:
        tiers = _tiers(LADDER)
        rows = {
            level: Consequence.objects.create(outcome_tier=tiers[level], label=f"<row {level}>")
            for level in held
        }
        expected = _written_read_level(landed, held)

        assert level_read_by(landed, held) == expected
        assert tier_read_by(tiers[landed], [tiers[level] for level in held]) == (
            None if expected is None else tiers[expected]
        )
        assert nearest_tier_row(Consequence.objects.all(), tiers[landed]) == (
            None if expected is None else rows[expected]
        )

        pending = select_consequence_from_result(
            ObjectDBFactory(db_key="<roller>"),
            make_check_result(landed, outcome=tiers[landed]),
            list(rows.values()),
        )
        # The roll was that good and stays it; only its consequence is read from below.
        assert pending.check_result.outcome == tiers[landed]
        selected = pending.selected_consequence
        if expected is None:
            assert selected.pk is None
            assert selected.label == tiers[landed].name
        else:
            assert isinstance(selected, WeightedConsequence)
            assert selected.consequence == rows[expected]


class APoolFiredAtAGradedTier(HypothesisTestCase):
    @given(rolled=any_levels, authored=st.sets(any_levels, max_size=5))
    @example(rolled=6, authored={3, 6, -2})
    @example(rolled=5, authored={3, 6, -2})
    @example(rolled=-6, authored={3, 6, -2})
    @example(rolled=-2, authored={3})
    @example(rolled=0, authored={0, 1})
    def test_it_fires_the_nearest_authored_tier_on_the_rolls_side_and_never_past_it(
        self, rolled: int, authored: set[int]
    ) -> None:
        tiers = _tiers(authored | {rolled})
        pool = ConsequencePoolFactory()
        for level in authored:
            row = Consequence.objects.create(outcome_tier=tiers[level], label=f"<row {level}>")
            ConsequencePoolEntryFactory(pool=pool, consequence=row)

        # A success looks down to 1, a failure looks up to 0, each from where it landed.
        reachable = range(rolled, 0, -1) if rolled > 0 else range(rolled, 1)
        expected = next((level for level in reachable if level in authored), None)

        found = clamp_tier_to_pool(pool, tiers[rolled])

        assert found == (None if expected is None else tiers[expected])


class AResistedRollReadFromTheOtherSide(HypothesisTestCase):
    @given(level=any_levels, others=st.sets(any_levels, max_size=6))
    @example(level=3, others={-2, -1})
    @example(level=-3, others={2, 4})
    @example(level=3, others={-2, -4})
    @example(level=0, others={1, -1})
    @example(level=2, others={0, 1})
    def test_the_mirror_is_the_negated_level_or_the_nearest_on_that_side(
        self, level: int, others: set[int]
    ) -> None:
        tiers = _tiers(others | {level})
        # Whatever else the test database holds would answer too, so it must hold nothing.
        assert CheckOutcome.objects.count() == len(tiers)

        mirrored = mirrored_outcome(tiers[level])

        if level == 0:
            assert mirrored == tiers[0]
            return
        side = [other for other in tiers if other * level < 0]
        if not side:
            assert mirrored is None
            return
        assert mirrored is not None
        nearest = min(abs(other + level) for other in side)
        tied = [other for other in side if abs(other + level) == nearest]
        assert mirrored.success_level == min(tied, key=abs)


class ALiftClimbsTheNamedLadder(HypothesisTestCase):
    """What a lift does beside the count of tiers, which ``test_reverie_properties`` holds."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()

    def setUp(self) -> None:
        super().setUp()
        ResultChart.clear_cache()
        ModifierTarget.clear_trait_cache()

    def _named(self, level: int) -> CheckOutcome:
        return CheckOutcome.objects.get(name=LADDER[level])

    @given(level=ladder_levels, stray=st.integers(-3, 9))
    @example(level=2, stray=3)
    @example(level=4, stray=7)
    def test_another_systems_row_is_never_the_tier_a_lift_reaches(
        self, level: int, stray: int
    ) -> None:
        # Sorts before every named tier, as a clash's own "Clash: Critical Success" does.
        CheckOutcome.objects.create(name="<A clash's own row>", success_level=stray)

        if stray <= TOP and stray in LADDER:
            assert lifted_outcome(self._named(level), 1) == self._named(min(level + 1, TOP))
        elif stray > TOP:
            assert lifted_outcome(self._named(level), 9) == self._named(TOP)

    @given(face=st.integers(1, 100), difficulty=st.integers(-200, 200))
    @example(face=1, difficulty=0)
    @example(face=100, difficulty=0)
    def test_a_rolled_result_is_lifted_one_tier_and_the_roll_stays_as_rolled(
        self, face: int, difficulty: int
    ) -> None:
        character = CharacterSheetFactory().character
        check_type = CheckTypeFactory()

        with patch("world.checks.services.random.randint", return_value=face):
            plain = perform_check(character, check_type, difficulty)
            lifted = perform_check(character, check_type, difficulty, outcome_lift=1)

        # No chart rolls the two tiers above Critical Success; only the lift reaches them.
        assert plain.success_level <= CRITICAL_SUCCESS
        assert lifted.outcome == self._named(plain.success_level + 1)
        assert (lifted.effective_roll, lifted.total_points) == (
            plain.effective_roll,
            plain.total_points,
        )

    @given(level=ladder_levels, cannot_botch=st.booleans())
    @example(level=-2, cannot_botch=True)
    @example(level=-2, cannot_botch=False)
    def test_the_lift_comes_after_the_guarantees(self, level: int, cannot_botch: bool) -> None:
        sheet = CharacterSheetFactory()
        check_type = CheckTypeFactory()
        if cannot_botch:
            target = ModifierTargetFactory(
                category=ModifierCategoryFactory(name=BOTCH_IMMUNITY_CATEGORY_NAME),
                name="<cannot botch>",
                target_scope_check_type=check_type,
            )
            ModifierTarget.clear_trait_cache()
            _grant_on_target(sheet, target, 1)

        with force_check_outcome(self._named(level)):
            result = perform_check(sheet.character, check_type, outcome_lift=1)

        # A botch she cannot make is a Failure before it is lifted, so it ends a tier higher.
        guaranteed = -1 if cannot_botch and level == -2 else level
        assert result.outcome == self._named(min(guaranteed + 1, TOP))
        ModifierTarget.clear_trait_cache()
