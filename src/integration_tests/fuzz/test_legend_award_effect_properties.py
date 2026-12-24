"""Fuzz: the Legend a consequence awards (#5697).

The rules, from the ``LEGEND_AWARD`` handler and #4599, #1824:

- The authored value "is the author's ceiling on each deed, never a floor", and a better
  result never pays less.
- With no contract, fight or mission "there is nothing to price, so it mints nothing".
- One event holds one deed for each participant. It is told in the effect's own words, else in
  the beat's resolution text, else as "Legendary deed".
- "Choosing a Stealth approach for the challenge IS the 'do it sneakily' declaration": it alone
  makes the actor roll to go unseen. "A full success leaves only the actors in the witness set
  ...; a partial sheds half the outsiders; a failure changes nothing."

What the pricing is worth is ``test_legend_settlement_properties``'.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_every_check_outcome
from world.checks.types import ResolutionContext
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.mechanics.effect_handlers import apply_all_effects
from world.mechanics.factories import ChallengeApproachFactory
from world.scenes.factories import InteractionFactory, SceneFactory
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import LegendEntry, LegendEvent, PersonaDeedKnowledge
from world.stories.factories import BeatFactory
from world.traits.factories import CheckOutcomeFactory

few = settings(max_examples=25)

LEVEL = 5

#: How a roll to go unseen landed: a full success, a partial one, a failure.
UNSEEN, HALF_SEEN, SEEN = 3, 1, -1


def _hero():
    """A levelled character's own face; without a level nobody earns a station."""
    sheet = CharacterSheetFactory()
    CharacterClassLevelFactory(
        character=sheet, character_class=CharacterClassFactory(), level=LEVEL
    )
    return sheet.primary_persona


def _award(ceiling: int, words: str = ""):
    """A consequence whose one effect awards Legend, capped at ``ceiling``."""
    consequence = ConsequenceFactory()
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=EffectType.LEGEND_AWARD,
        legend_base_value=ceiling,
        legend_source_type=LegendSourceTypeFactory(),
        legend_description_template=words,
    )
    return consequence


def _fight():
    encounter = CombatEncounterFactory(risk_level="extreme")
    CombatOpponentFactory(encounter=encounter, level=LEVEL)
    return encounter


class TheLegendAConsequenceAwards(HypothesisTestCase):
    @few
    @given(
        ceiling=st.integers(1, 5000),
        words=st.sampled_from(["", "She slew the dragon with one blow."]),
        beat_words=st.sampled_from([None, "", "The dragon lies dead."]),
        heroes=st.integers(1, 3),
        in_a_fight=st.booleans(),
    )
    @example(ceiling=10, words="", beat_words=None, heroes=2, in_a_fight=True)
    @example(ceiling=10, words="", beat_words="", heroes=1, in_a_fight=True)
    @example(ceiling=10, words="", beat_words="The dragon lies dead.", heroes=1, in_a_fight=True)
    @example(
        ceiling=10,
        words="She slew the dragon with one blow.",
        beat_words="The dragon lies dead.",
        heroes=1,
        in_a_fight=True,
    )
    @example(ceiling=500, words="", beat_words="The dragon lies dead.", heroes=1, in_a_fight=False)
    def test_each_hero_gets_the_one_deed_in_the_words_written_for_it(
        self,
        ceiling: int,
        words: str,
        beat_words: str | None,
        heroes: int,
        in_a_fight: bool,
    ) -> None:
        personas = [_hero() for _ in range(heroes)]
        beat = None if beat_words is None else BeatFactory(player_resolution_text=beat_words)

        award = _award(ceiling, words)

        (result,) = apply_all_effects(
            award,
            ResolutionContext(
                character=ObjectDBFactory(db_key="<the actor>"),
                participants=personas,
                beat=beat,
                encounter=_fight() if in_a_fight else None,
            ),
        )

        if not in_a_fight:
            # Nobody was in danger and no contract was locked: a flat amount never pays.
            assert result.applied is False
            assert result.skip_reason
            assert not LegendEvent.objects.exists()
            return
        assert result.applied is True
        event = LegendEvent.objects.get()
        assert 0 < event.base_value <= ceiling
        assert event.source_type == award.effects.get().legend_source_type
        assert event.description == (words or beat_words or "Legendary deed")
        entries = LegendEntry.objects.filter(event=event)
        assert sorted(entry.persona_id for entry in entries) == sorted(p.pk for p in personas)

    @few
    @given(degrees=st.lists(st.integers(0, 6), min_size=2, max_size=4, unique=True))
    @example(degrees=[0, 1, 3, 6])
    def test_a_better_result_never_pays_less(self, degrees: list[int]) -> None:
        hero, consequence, encounter = _hero(), _award(100_000), _fight()
        paid = []
        for degree in sorted(degrees):
            (result,) = apply_all_effects(
                consequence,
                ResolutionContext(
                    character=ObjectDBFactory(db_key="<the actor>"),
                    participants=[hero],
                    encounter=encounter,
                    outcome_tier=CheckOutcomeFactory(name=f"<by {degree}>", success_level=degree),
                ),
            )
            paid.append(result.created_instance.base_value)

        assert paid == sorted(paid)
        assert paid[0] > 0

    @few
    @given(
        approach=st.sampled_from([None, "Stealth", "Oratory"]),
        onlookers=st.integers(1, 4),
        landed=st.sampled_from([UNSEEN, HALF_SEEN, SEEN]),
    )
    @example(approach="Stealth", onlookers=2, landed=UNSEEN)
    @example(approach="Stealth", onlookers=2, landed=HALF_SEEN)
    @example(approach="Stealth", onlookers=2, landed=SEEN)
    @example(approach="Oratory", onlookers=2, landed=UNSEEN)
    @example(approach=None, onlookers=2, landed=UNSEEN)
    def test_only_a_deed_done_sneakily_can_go_unseen(
        self, approach: str | None, onlookers: int, landed: int
    ) -> None:
        hero = _hero()
        CheckTypeFactory(name="Stealth")
        scene = SceneFactory()
        watchers = [CharacterSheetFactory().primary_persona for _ in range(onlookers)]
        for persona in (hero, *watchers):
            InteractionFactory(scene=scene, persona=persona)
        chosen = (
            None
            if approach is None
            else ChallengeApproachFactory(check_type=CheckTypeFactory(name=approach))
        )

        with force_every_check_outcome(CheckOutcomeFactory(name="<landed>", success_level=landed)):
            (result,) = apply_all_effects(
                _award(10),
                ResolutionContext(
                    character=hero.character_sheet.character,
                    participants=[hero],
                    encounter=_fight(),
                    scene=scene,
                    chosen_approach=chosen,
                ),
            )

        knowing = PersonaDeedKnowledge.objects.filter(
            deed__event=result.created_instance, persona__in=watchers
        ).count()
        rolled = landed if approach == "Stealth" else SEEN
        if rolled == HALF_SEEN:
            # Half of an odd crowd is written down neither way.
            assert abs(2 * knowing - onlookers) <= 1
        else:
            assert knowing == (0 if rolled == UNSEEN else onlookers)
