"""Fuzz: what rolls about a goal or a like kindle, and take back (#5618).

The owner's rulings, from the issue:

    8. "Determination is persisting despite failures and never the failure itself: 'this would
    kindle if she failed and gave up, which is the exact opposite.'"

    11. "Joy is kindled only when a roll tagged with one of her likes succeeds, never on a
    crash-out."

    32. "A failed roll tagged with a goal takes back the victory that this try lit. Trying
    still kindles it: ''my victory is at hand' makes sense as a kindled thing, just feels like
    success would kindle it more, while failure might kill it.' Victory she earned from an
    earlier success in the scene stays."

And from the spec's verification table: a cast that is stopped leaves the panel as it was.

Victory (a goal row) is lit as a try begins, at the row's strength. A success raises it to what
the result gives, a partial success leaves it, and a failure puts it back as it was before the
roll. Determination (a tried-again row) is lit by a try that follows a failure of the same goal
or quirk by the same character in this scene, and stays whatever the result. A success forgets
an earlier failure of the goal or quirk it was tagged with. Joy (a like row) is lit only by a
success tagged with a like. A moment from another source kindles victory and determination too,
and no try removes it. A roll that is stopped, or that raises and is rolled back, changes
nothing, in the database and in the cached rows alike.
"""

from __future__ import annotations

from django.db import transaction
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.covenants.perks.constants import Situation
from world.fatigue.models import FatiguePool
from world.goals.factories import CharacterGoalFactory
from world.goals.models import CharacterGoal
from world.magic.factories import (
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    RallyKindlingStrengthFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Kindling, KindlingSituation
from world.magic.services.kindling_moments import kindle_situation
from world.narrative.line_cooldowns import FAILED_TRY
from world.quirks.check_context import (
    open_check_context,
    release_check_context,
    settle_check_context,
)
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import Quirk, QuirkConfig
from world.quirks.types import CheckContext
from world.scenes.factories import SceneFactory
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

#: The five result tiers' success levels. Failure or worse fails, Success or better succeeds.
LEVELS = (-2, -1, 0, 1, 2)
FAILURE_OR_WORSE = -1
SUCCESS_OR_BETTER = 1
#: The one result the strength table has a row for, and what it gives.
TABLE = {2: 3}
#: The starting strength of each moment row (the goal's is above the weakest unrelated one).
GOAL_STRENGTH = 2
TRIED_STRENGTH = 1
LIKE_STRENGTH = 1

TAGS = (("goal",), ("like",), ("goal", "like"))

#: A step: (who, what, tags, result level, the unrelated moment's strength).
steps = st.lists(
    st.tuples(
        st.integers(0, 1),
        st.sampled_from(("roll", "roll", "roll", "stopped", "raised", "moment")),
        st.sampled_from(TAGS),
        st.sampled_from(LEVELS),
        st.integers(1, 4),
    ),
    min_size=1,
    max_size=8,
)


def _after(state: tuple[int, int] | None, strength: int, row_id: int) -> tuple[int, int]:
    """The (strength, row) a moment leaves: the latest of the strongest."""
    if state is not None and strength < state[0]:
        return state
    return strength, row_id


class _RolledBackError(Exception):
    """Raised to roll a try's transaction back."""


class TaggedRollsAndTheirMoments(HypothesisTestCase):
    """Two characters in one scene, each with a goal, a like and three resonances."""

    @classmethod
    def setUpTestData(cls) -> None:
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        for rank in range(1, 5):
            KindledStrengthTierFactory(rank=rank)
        victory = ResonanceFactory(name="Moment Victory", affinity=primal)
        resolve = ResonanceFactory(name="Moment Resolve", affinity=primal)
        joy = ResonanceFactory(name="Moment Joy", affinity=primal)
        room = RoomProfileFactory()
        SceneFactory(location=room)
        cls.sheet_ids, cls.goal_ids, cls.like_ids = [], [], []
        for _ in range(2):
            sheet = CharacterSheetFactory()
            sheet.character.location = room.objectdb
            sheet.character.save()
            for resonance in (victory, resolve, joy):
                CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
            cls.sheet_ids.append(sheet.pk)
            cls.goal_ids.append(CharacterGoalFactory(character=sheet).pk)
            cls.like_ids.append(QuirkFactory(character=sheet, kind=QuirkKind.LIKE).pk)

        def row(resonance, situation, strength):
            return KindlingSituationFactory(
                resonance=resonance, situation=situation, strength=strength
            ).pk

        cls.goal_row = row(victory, Situation.GOAL_ROLL, GOAL_STRENGTH)
        cls.tried_row = row(resolve, Situation.TRIED_AGAIN, TRIED_STRENGTH)
        cls.like_row = row(joy, Situation.LIKE_SUCCEEDED, LIKE_STRENGTH)
        cls.other_rows = (
            row(victory, Situation.WEAKNESS_FOUND, 1),
            row(resolve, Situation.WEAKNESS_FOUND, 1),
        )
        cls.resonance_ids = (victory.pk, resolve.pk, joy.pk)
        cls.check_type_id = CheckTypeFactory().pk
        cls.outcome_ids = {}
        for level in LEVELS:
            outcome = CheckOutcomeFactory(name=f"Tried result {level}", success_level=level)
            cls.outcome_ids[level] = outcome.pk
            if level in TABLE:
                RallyKindlingStrengthFactory(outcome_tier=outcome, strength=TABLE[level])
        cls.room_id = room.pk
        flush_cache()

    def _sheet(self, who: int) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_ids[who])

    def _panel(self, who: int) -> list[tuple[int, int] | None]:
        """Each resonance's moment as the cached rows give it: victory, resolve and joy."""
        rows = {
            row.resonance_id: (row.strength, row.situation_row_id)
            for row in Kindling.objects.filter(character_sheet_id=self.sheet_ids[who])
        }
        return [rows.get(pk) for pk in self.resonance_ids]

    def _try(self, who: int, tags: tuple[str, ...], how: str, level: int) -> None:
        sheet = self._sheet(who)
        context = CheckContext(
            goal=CharacterGoal.objects.get(pk=self.goal_ids[who]) if "goal" in tags else None,
            quirk=Quirk.objects.get(pk=self.like_ids[who]) if "like" in tags else None,
        )
        try:
            with transaction.atomic():
                opened = open_check_context(sheet, context, check_type=None)
                if how == "raised":
                    raise _RolledBackError
                if how == "stopped":
                    release_check_context(opened)
                    return
                outcome = CheckOutcome.objects.get(pk=self.outcome_ids[level])
                settle_check_context(opened, make_check_result(level, outcome=outcome))
        except _RolledBackError:
            pass

    def _other_moment(self, who: int, strength: int) -> None:
        for pk in self.other_rows:
            row = KindlingSituation.objects.get(pk=pk)
            row.strength = strength
            row.save()
        kindle_situation([self._sheet(who)], Situation.WEAKNESS_FOUND)

    def _expect_roll(
        self, held: list, roll: tuple[int, tuple[str, ...], int], failed: set[tuple[int, str]]
    ) -> None:
        """What the rulings say one finished roll does to ``held`` and to the failures."""
        who, tags, level = roll
        victory, resolve, joy = held
        again = any((who, entry) in failed for entry in tags)
        given_by_table = TABLE.get(level, 0)
        if again:
            resolve = _after(resolve, TRIED_STRENGTH, self.tried_row)
        if level <= FAILURE_OR_WORSE:
            # Victory is as it was before the roll.
            failed.update((who, entry) for entry in tags)
        else:
            if "goal" in tags:
                victory = _after(victory, GOAL_STRENGTH, self.goal_row)
            if level >= SUCCESS_OR_BETTER:
                if "goal" in tags:
                    victory = _after(victory, max(GOAL_STRENGTH, given_by_table), self.goal_row)
                if "like" in tags:
                    joy = _after(joy, max(LIKE_STRENGTH, given_by_table), self.like_row)
                failed.difference_update((who, entry) for entry in tags)
        if again:
            resolve = _after(resolve, max(TRIED_STRENGTH, given_by_table), self.tried_row)
        held[:] = [victory, resolve, joy]

    @settings(max_examples=60, deadline=None)
    @given(steps)
    def test_each_step_leaves_what_the_rulings_say(self, run) -> None:
        flush_cache()
        QuirkConfig.flush_instance_cache(force=True)
        FatiguePool.flush_instance_cache(force=True)
        self._sheet(0).character.location.line_cooldowns.forget_kind(FAILED_TRY)
        #: Each character's expected victory, resolve and joy.
        panel: list[list] = [[None, None, None], [None, None, None]]
        failed: set[tuple[int, str]] = set()
        for who, how, tags, level, strength in run:
            if how == "moment":
                self._other_moment(who, strength)
                victory, resolve, joy = panel[who]
                panel[who] = [
                    _after(victory, strength, self.other_rows[0]),
                    _after(resolve, strength, self.other_rows[1]),
                    joy,
                ]
            else:
                self._try(who, tags, how, level)
            if how == "roll":
                self._expect_roll(panel[who], (who, tags, level), failed)
            for index in (0, 1):
                self.assertEqual(self._panel(index), panel[index], (run, index))
