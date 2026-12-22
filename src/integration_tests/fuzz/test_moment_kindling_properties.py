"""Fuzz: a clear moment kindles a resonance, and a later one only raises it (#5614, #5618).

The owner's rulings, from the issues:

    #5614 ruling 4. A kindling lasts the whole scene, as a GM's kindling does. "I think
    duration should be identical for everyone. It just might intensify"

    #5614 ruling 12. A roll at long odds is a "Moment" source. The stronger of the reads counts
    and they do not add to each other.

Over any run of moments in one scene, the character keeps ONE moment kindling for the
resonance. Its strength never goes down and equals the strongest strength any moment gave, and
it names the row of the latest moment that reached that strength, which is where the player's
reason is read from (#5618): an equal moment from another row takes the reason over, the same
row again writes nothing, and a weaker one changes nothing. A moment gives the higher of its
row's strength and the table's strength for the roll's result (the row's strength alone when
the table has no row for it). A moment whose row sets a percent counts only for a chance at or
under it. With no active scene and no fight, a moment writes nothing.

Taking a try's moments back (#5618) undoes only what is still the try's own. A later moment
that changed the kindling (a stronger one, or an equal one from another row) keeps it as that
moment left it, and a try that took a tie over gives the earlier moment its reason back.

A moment written by an act that was stopped leaves nothing behind (``docs/systems/magic.md``,
"No stale row"), even when somebody read the character's kindlings before the act stopped.
"""

from __future__ import annotations

from django.db import transaction
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.covenants.perks.constants import Situation
from world.magic.constants import KindlingSource
from world.magic.factories import (
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    RallyKindlingStrengthFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Kindling, KindlingSituation
from world.magic.services.kindling_moments import kindle_situation, take_back_moments
from world.scenes.factories import SceneFactory
from world.scenes.models import Scene
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

LONG_ODDS_PERCENT = 40
#: The success levels of the roll results; the table has a row for each but the first two.
LEVELS = (-2, -1, 1, 2)
#: What the table gives for the results that have a row (success level to strength).
TABLE = {1: 2, 2: 4}
#: The two moments that reach the resonance; only the first one's row sets a percent.
MOMENTS = (Situation.ROLL_AT_LONG_ODDS, Situation.WEAKNESS_FOUND)

#: One step: (which moment, its row's strength, the result level, the chance in percent).
moment = st.tuples(
    st.sampled_from(MOMENTS),
    st.integers(1, 4),
    st.sampled_from(LEVELS),
    st.integers(1, 100),
)
steps = st.lists(moment, min_size=1, max_size=12)


class _StoppedError(Exception):
    """What stops an act part way."""


def _given(situation: str, strength: int, level: int, chance: int) -> int | None:
    """The strength this moment gives by the rule, or None when it kindles nothing."""
    if situation == Situation.ROLL_AT_LONG_ODDS and chance > LONG_ODDS_PERCENT:
        return None
    return max(strength, TABLE.get(level) or 0)


def _after(
    state: tuple[int, int] | None, given_strength: int | None, row_id: int
) -> tuple[int, int] | None:
    """The (strength, row) a moment leaves by the rule: the latest of the strongest."""
    if given_strength is None or (state is not None and given_strength < state[0]):
        return state
    return given_strength, row_id


class MomentKindlingOnlyRises(HypothesisTestCase):
    """One resonance in her aura, two moment rows, a table with two rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        for rank in range(1, 5):
            KindledStrengthTierFactory(rank=rank)
        resonance = ResonanceFactory(name="Moment Fortitude", affinity=primal)
        sheet = CharacterSheetFactory()
        room = RoomProfileFactory()
        sheet.character.location = room.objectdb
        cls.scene_id = SceneFactory(location=room).pk
        # One character in a room with no scene, and one who is nowhere.
        unstaged = CharacterSheetFactory()
        unstaged.character.location = RoomProfileFactory().objectdb
        nowhere = CharacterSheetFactory()
        nowhere.character.location = None
        for holder in (sheet, unstaged, nowhere):
            CharacterResonanceFactory(character_sheet=holder, resonance=resonance)
        cls.row_ids = {
            situation: KindlingSituationFactory(
                resonance=resonance,
                situation=situation,
                threshold_percent=(
                    LONG_ODDS_PERCENT if situation == Situation.ROLL_AT_LONG_ODDS else None
                ),
                strength=1,
            ).pk
            for situation in MOMENTS
        }
        cls.outcome_ids = {}
        for level in LEVELS:
            outcome = CheckOutcomeFactory(name=f"Moment result {level}", success_level=level)
            cls.outcome_ids[level] = outcome.pk
            if level in TABLE:
                RallyKindlingStrengthFactory(outcome_tier=outcome, strength=TABLE[level])
        cls.sheet_id = sheet.pk
        cls.unscoped_ids = (unstaged.pk, nowhere.pk)
        cls.resonance_id = resonance.pk
        flush_cache()

    def _moments(self, sheet_id: int) -> list[tuple[int, int | None]]:
        return list(
            Kindling.objects.filter(
                character_sheet_id=sheet_id,
                resonance_id=self.resonance_id,
                source=KindlingSource.MOMENT,
            ).values_list("strength", "situation_row_id")
        )

    def _shown(self) -> list[tuple[int, int | None]]:
        """The same rows as the game reads them, from the list the scene keeps."""
        rows = Scene.objects.get(pk=self.scene_id).cached_kindlings
        return [(row.strength, row.situation_row_id) for row in rows]

    def _happen(self, sheet: CharacterSheet, step: tuple[str, int, int, int]) -> list:
        situation, strength, level, chance = step
        row = KindlingSituation.objects.get(pk=self.row_ids[situation])
        row.strength = strength
        row.save()
        return kindle_situation(
            [sheet],
            situation,
            outcome=CheckOutcome.objects.get(pk=self.outcome_ids[level]),
            chance_percent=float(chance),
        )

    @settings(max_examples=40, deadline=None)
    @given(steps)
    def test_the_strongest_moment_so_far_gives_the_strength_and_the_reason(self, run) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        strongest: tuple[int, int] | None = None
        for step in run:
            changes = self._happen(sheet, step)
            expected = _after(strongest, _given(*step), self.row_ids[step[0]])
            self.assertEqual(bool(changes), expected != strongest)
            strongest = expected
            self.assertEqual(self._moments(self.sheet_id), [strongest] if strongest else [])

    @settings(max_examples=40, deadline=None)
    @given(st.lists(moment, max_size=4), moment, st.lists(moment, max_size=4))
    def test_taking_a_try_back_leaves_what_other_moments_gave(self, prior, tried, later) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        state: tuple[int, int] | None = None
        for step in prior:
            self._happen(sheet, step)
            state = _after(state, _given(*step), self.row_ids[step[0]])
        before = state
        changes = self._happen(sheet, tried)
        after_try = _after(before, _given(*tried), self.row_ids[tried[0]])
        state = after_try
        for step in later:
            self._happen(sheet, step)
            state = _after(state, _given(*step), self.row_ids[step[0]])

        take_back_moments(changes)

        expected = before if state == after_try and after_try != before else state
        self.assertEqual(self._moments(self.sheet_id), [expected] if expected else [])

    @settings(max_examples=40, deadline=None)
    @given(st.lists(moment, max_size=3), moment, st.lists(moment, max_size=4))
    def test_a_moment_of_a_stopped_act_leaves_nothing_behind(self, prior, stopped, later) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        state: tuple[int, int] | None = None
        for step in prior:
            self._happen(sheet, step)
            state = _after(state, _given(*step), self.row_ids[step[0]])

        with self.assertRaises(_StoppedError), transaction.atomic():
            self._happen(sheet, stopped)
            during = _after(state, _given(*stopped), self.row_ids[stopped[0]])
            self.assertEqual(self._shown(), [during] if during else [])
            raise _StoppedError

        # Nobody reads the kindlings between the stop and the next moment: a read would load
        # them fresh and hide a copy the stopped act had left behind.
        for step in later:
            self._happen(sheet, step)
            state = _after(state, _given(*step), self.row_ids[step[0]])
        self.assertEqual(self._moments(self.sheet_id), [state] if state else [])
        self.assertEqual(self._shown(), [state] if state else [])

    @settings(max_examples=20, deadline=None)
    @given(steps)
    def test_with_no_scene_and_no_fight_nothing_is_written(self, moments) -> None:
        flush_cache()
        sheets = [CharacterSheet.objects.get(pk=pk) for pk in self.unscoped_ids]
        for sheet in sheets:
            for step in moments:
                self._happen(sheet, step)
            self.assertEqual(self._moments(sheet.pk), [])
