"""Fuzz: a moment's kindling only rises, and its naming sticks (#5614).

The owner's rulings, from the issue:

    3. The attempt kindles before the roll, and the result can make it stronger. "that would
    probably, kindle her resonance possibly to a lesser extent ... and then it would kindle
    more if she succeeds spectacularly"

    4. A player's say-so lasts the whole scene, as a GM's kindling does. "I think duration
    should be identical for everyone. It just might intensify"

    12. A say-so and a long-odds read are one kind of source, "Moment". The stronger of the
    two counts and they do not add to each other.

Over any run of named moments (before a roll, or with a result) and long-odds reads in one
scene, the character keeps ONE moment kindling for the resonance. Its strength never goes down
and equals the strongest strength any step gave. A step gives the lowest rank when she names
the moment with no result, the table's strength for the result (the lowest rank when the table
has no row for it), and for a roll at or under the long-odds row's percent the higher of the
row's strength and the table's. Once a moment has been named, ``kindled_by`` stays set.
"""

from __future__ import annotations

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
    MomentKindlingStrengthFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Kindling, Resonance
from world.magic.services.kindling import kindle_long_odds, kindle_named_moment
from world.scenes.factories import SceneFactory
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

LOWEST = 1
LONG_ODDS_PERCENT = 40
LONG_ODDS_STRENGTH = 2
#: The success levels of the roll results; the table has a row for each but the first two.
LEVELS = (-2, -1, 1, 2)
#: What the table gives for the results that have a row (success level to strength).
TABLE = {1: 2, 2: 4}

#: One step: ("named", None) before a roll, ("named", level) with a result, or
#: ("odds", level, chance) for a roll the game reads.
named_before = st.tuples(st.just("named"), st.none(), st.none())
named_after = st.tuples(st.just("named"), st.sampled_from(LEVELS), st.none())
odds = st.tuples(st.just("odds"), st.sampled_from(LEVELS), st.integers(1, 100))
steps = st.lists(st.one_of(named_before, named_after, odds), min_size=1, max_size=12)


def _given(kind: str, level: int | None, chance: int | None) -> int | None:
    """The strength this step gives by the rule, or None when it kindles nothing."""
    from_table = TABLE.get(level) if level is not None else None
    if kind == "named":
        return max(LOWEST, from_table or LOWEST)
    if chance is not None and chance <= LONG_ODDS_PERCENT:
        return max(LONG_ODDS_STRENGTH, from_table or 0)
    return None


class MomentKindlingOnlyRises(HypothesisTestCase):
    """One scene, one resonance in her aura, one long-odds row, a table with two rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        for rank in range(1, 5):
            KindledStrengthTierFactory(rank=rank)
        resonance = ResonanceFactory(name="Moment Fortitude", affinity=primal)
        sheet = CharacterSheetFactory()
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
        room = RoomProfileFactory()
        sheet.character.location = room.objectdb
        SceneFactory(location=room)
        KindlingSituationFactory(
            resonance=resonance,
            situation=Situation.ROLL_AT_LONG_ODDS,
            threshold_percent=LONG_ODDS_PERCENT,
            strength=LONG_ODDS_STRENGTH,
        )
        cls.outcome_ids = {}
        for level in LEVELS:
            outcome = CheckOutcomeFactory(name=f"Moment result {level}", success_level=level)
            cls.outcome_ids[level] = outcome.pk
            if level in TABLE:
                MomentKindlingStrengthFactory(outcome_tier=outcome, strength=TABLE[level])
        cls.sheet_id = sheet.pk
        cls.resonance_id = resonance.pk
        flush_cache()

    @settings(max_examples=40, deadline=None)
    @given(steps)
    def test_the_strength_never_drops_and_is_the_strongest_step(self, run) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        resonance = Resonance.objects.get(pk=self.resonance_id)
        strongest: int | None = None
        named = False
        for kind, level, chance in run:
            outcome = CheckOutcome.objects.get(pk=self.outcome_ids[level]) if level else None
            if kind == "named":
                kindle_named_moment(sheet, resonance, outcome)
                named = True
            else:
                kindle_long_odds(sheet, float(chance), outcome)
            given = _given(kind, level, chance)
            if given is not None:
                strongest = given if strongest is None else max(strongest, given)
            rows = list(
                Kindling.objects.filter(
                    character_sheet_id=self.sheet_id,
                    resonance_id=self.resonance_id,
                    source=KindlingSource.MOMENT,
                ).values_list("strength", "kindled_by_id")
            )
            if strongest is None:
                self.assertEqual(rows, [])
                continue
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], strongest)
            if named:
                self.assertEqual(rows[0][1], self.sheet_id)
