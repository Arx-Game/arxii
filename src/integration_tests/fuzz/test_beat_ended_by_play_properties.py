"""Fuzz: a story beat with a legend reward, ended by play (#5849).

The rules, from #5849:

- A fight, battle, check or mission always ends, whoever owns the story: the beat completes.
- Legend goes to people who can be credited. A world story's beat completes without it.
- Nobody holds two deeds of one beat.
- A covenant's members get the beat's legend when something prices it.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.gm.factories import GMTableFactory
from world.gm.services import join_table
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import LegendEntry
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    GlobalStoryProgressFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StoryFactory,
    StoryProgressFactory,
)
from world.stories.models import Beat, BeatCompletion
from world.stories.services.beats import (
    record_gm_marked_outcome,
    record_outcome_tier_completion,
    record_scenario_outcome,
)
from world.traits.factories import CheckOutcomeFactory

few = settings(max_examples=25)

DEED = "Held the line"

#: The three ways play ends a beat: a fight, battle or check; a mission run's scenario;
#: a mission run on a beat a GM would otherwise mark.
GRADED, SCENARIO, RUN = "graded", "scenario", "run"


def _hero():
    sheet = CharacterSheetFactory()
    CharacterClassLevelFactory(character=sheet, character_class=CharacterClassFactory(), level=5)
    return sheet


def _legend_pool(tier):
    consequence = ConsequenceFactory(outcome_tier=tier)
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=EffectType.LEGEND_AWARD,
        legend_base_value=5,
        legend_source_type=LegendSourceTypeFactory(),
        legend_description_template=DEED,
    )
    pool = ConsequencePoolFactory()
    ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    return pool


def _progress(owner: str, seated: list, table):
    """A running story of this owner, and its progress."""
    if owner == StoryOwner.CHARACTER:
        sheet = _hero()
        story = StoryFactory(owner=owner, character_sheet=sheet, primary_table=table)
    else:
        story = StoryFactory(owner=owner, primary_table=table)
    episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1), order=1)
    if owner == StoryOwner.CHARACTER:
        return StoryProgressFactory(story=story, character_sheet=sheet, current_episode=episode)
    if owner == StoryOwner.GROUP:
        return GroupStoryProgressFactory(story=story, gm_table=table, current_episode=episode)
    return GlobalStoryProgressFactory(story=story, current_episode=episode)


class ABeatWithLegendEndedByPlay(HypothesisTestCase):
    @few
    @given(
        owner=st.sampled_from([StoryOwner.CHARACTER, StoryOwner.GROUP, StoryOwner.GLOBAL]),
        way=st.sampled_from([GRADED, SCENARIO, RUN]),
        on_a_stake=st.booleans(),
        won=st.booleans(),
        members=st.integers(0, 2),
        two_faces=st.booleans(),
        named=st.booleans(),
        fighting=st.booleans(),
    )
    @example(StoryOwner.GLOBAL, RUN, True, True, 2, True, True, True)
    @example(StoryOwner.GROUP, GRADED, False, True, 0, False, False, False)
    @example(StoryOwner.GROUP, SCENARIO, True, False, 2, True, False, True)
    def test_it_ends_and_pays_those_it_can_once(  # noqa: PLR0913
        self, owner, way, on_a_stake, won, members, two_faces, named, fighting
    ) -> None:
        tier = CheckOutcomeFactory(success_level=2 if won else -2)
        outcome = BeatOutcome.SUCCESS if won else BeatOutcome.FAILURE
        table = GMTableFactory()
        seated = [_hero() for _ in range(members)]
        for sheet in seated:
            join_table(table, sheet.primary_persona)
        if seated and two_faces:
            join_table(
                table,
                PersonaFactory(character_sheet=seated[0], persona_type=PersonaType.ESTABLISHED),
            )
        progress = _progress(owner, seated, table)
        pools = {}
        if not on_a_stake:
            field = "success_consequences" if won else "failure_consequences"
            pools[field] = _legend_pool(tier)
        beat = BeatFactory(
            episode=progress.current_episode,
            predicate_type=(
                BeatPredicateType.GM_MARKED if way == RUN else BeatPredicateType.OUTCOME_TIER
            ),
            **pools,
        )
        if on_a_stake:
            StakeResolutionFactory(
                stake=StakeFactory(beat=beat),
                column=StakeResolutionColumn.WIN if won else StakeResolutionColumn.LOSS,
                consequence_pool=_legend_pool(tier),
            )
        faces = [sheet.primary_persona for sheet in seated] if named else []
        if fighting and seated:
            # A running fight gives the legend something to be priced from.
            encounter = CombatEncounterFactory(risk_level="extreme")
            CombatOpponentFactory(encounter=encounter, level=5)
            CombatParticipantFactory(encounter=encounter, character_sheet=seated[0])

        if way == GRADED:
            record_outcome_tier_completion(
                progress=progress, beat=beat, outcome_tier=tier, participants=faces
            )
        elif way == SCENARIO:
            record_scenario_outcome(
                progress=progress,
                beat=beat,
                outcome=outcome,
                outcome_tier=tier,
                outcome_key="",
                participants=faces,
            )
        else:
            record_gm_marked_outcome(
                progress=progress,
                beat=beat,
                outcome=outcome,
                participants=faces,
                from_run=True,
            )

        self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, outcome)
        self.assertEqual(BeatCompletion.objects.filter(beat=beat).count(), 1)
        paid = [e.persona.character_sheet_id for e in LegendEntry.objects.filter(title=DEED)]
        self.assertEqual(len(paid), len(set(paid)))
        if owner == StoryOwner.GLOBAL:
            self.assertEqual(paid, [])
        if owner == StoryOwner.GROUP and seated and fighting and not on_a_stake:
            self.assertEqual(set(paid), {sheet.pk for sheet in seated})
