"""Fuzz: a roll at long odds kindles a moment that only rises (#5614).

The owner's rulings, from the issue:

    4. A kindling lasts the whole scene, as a GM's kindling does. "I think duration should be
    identical for everyone. It just might intensify"

    12. A roll at long odds is a "Moment" source. The stronger of the reads counts and they do
    not add to each other.

Over any run of rolls in one scene, the character keeps ONE moment kindling for the
resonance. Its strength never goes down and equals the strongest strength any roll gave. A roll
at or under the long-odds row's percent gives the higher of the row's strength and the table's
strength for its result (the lowest rank when the table has no row for it); a roll above it
kindles nothing.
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
    RallyKindlingStrengthFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Kindling
from world.magic.services.kindling import kindle_long_odds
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

#: One step: a roll the game reads, as (success level, chance of success in percent).
odds = st.tuples(st.sampled_from(LEVELS), st.integers(1, 100))
steps = st.lists(odds, min_size=1, max_size=12)


def _given(level: int, chance: int) -> int | None:
    """The strength this roll gives by the rule, or None when it kindles nothing."""
    if chance > LONG_ODDS_PERCENT:
        return None
    return max(LONG_ODDS_STRENGTH, TABLE.get(level) or 0)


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
                RallyKindlingStrengthFactory(outcome_tier=outcome, strength=TABLE[level])
        cls.sheet_id = sheet.pk
        cls.resonance_id = resonance.pk
        flush_cache()

    @settings(max_examples=40, deadline=None)
    @given(steps)
    def test_the_strength_never_drops_and_is_the_strongest_step(self, run) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        strongest: int | None = None
        for level, chance in run:
            outcome = CheckOutcome.objects.get(pk=self.outcome_ids[level])
            kindle_long_odds(sheet, float(chance), outcome)
            given = _given(level, chance)
            if given is not None:
                strongest = given if strongest is None else max(strongest, given)
            rows = list(
                Kindling.objects.filter(
                    character_sheet_id=self.sheet_id,
                    resonance_id=self.resonance_id,
                    source=KindlingSource.MOMENT,
                ).values_list("strength", flat=True)
            )
            if strongest is None:
                self.assertEqual(rows, [])
                continue
            self.assertEqual(rows, [strongest])
