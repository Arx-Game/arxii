"""What a resolution knows about where it happens, and a roll read from the other side (#5697).

- A consequence lands where its character stands, and is named after the challenge it came from.
  With no source there is no name to give, which is an error and never a blank.
- "``context.interaction`` is passed through so a public, crime-tagged entry can open a WITNESS
  reaction window for bystanders" (#2987).
- "The PC's outcome is mirrored to the NPC's side" (#4418): the result is "a copy replacing only
  its outcome tier", so the points and the face stay as the PC rolled them.
"""

from __future__ import annotations

from dataclasses import fields

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.services import mirrored_outcome
from world.checks.types import CheckResult, ResolutionContext
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.justice.factories import CrimeKindFactory
from world.justice.models import WitnessReactionTarget
from world.mechanics.effect_handlers import apply_all_effects
from world.mechanics.factories import ChallengeTemplateFactory
from world.mechanics.models import ChallengeInstance
from world.scenes.constants import ReactionWindowKind
from world.scenes.factories import InteractionFactory, SceneFactory
from world.scenes.reaction_models import ReactionWindow
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import LegendEntry
from world.traits.factories import CheckOutcomeFactory


class WhereAResolutionHappens(HypothesisTestCase):
    def test_it_follows_the_character_and_takes_the_challenges_name(self) -> None:
        room = ObjectDBFactory(db_key="<a cell>")
        character = CharacterSheetFactory().character
        character.location = room
        door = ChallengeInstance.objects.create(
            template=ChallengeTemplateFactory(name="Locked Door"),
            location=room,
            target_object=room,
        )

        at_the_door = ResolutionContext(character=character, challenge_instance=door)

        assert at_the_door.location == room
        assert at_the_door.display_label == "Locked Door"
        with self.assertRaises(ValueError):
            _ = ResolutionContext(character=character).display_label

    def test_a_public_crime_told_in_an_interaction_opens_its_witness_window_there(self) -> None:
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(
            character=sheet, character_class=CharacterClassFactory(), level=5
        )
        encounter = CombatEncounterFactory(risk_level="extreme")
        CombatOpponentFactory(encounter=encounter, level=5)
        scene = SceneFactory(
            location=RoomProfileFactory(area=AreaFactory(level=AreaLevel.KINGDOM), is_public=True)
        )
        interaction = InteractionFactory(scene=scene, persona=sheet.primary_persona)
        consequence = ConsequenceFactory()
        effect = ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.LEGEND_AWARD,
            legend_base_value=10,
            legend_source_type=LegendSourceTypeFactory(),
            legend_description_template="A public crime.",
        )
        effect.crime_kinds.add(CrimeKindFactory(name="Theft"))

        (result,) = apply_all_effects(
            consequence,
            ResolutionContext(
                character=sheet.character,
                participants=[sheet.primary_persona],
                scene=scene,
                interaction=interaction,
                encounter=encounter,
            ),
        )

        assert result.applied is True
        assert "1 participant" in result.description
        deed = LegendEntry.objects.get(event=result.created_instance)
        window = ReactionWindow.objects.get(kind=ReactionWindowKind.WITNESS)
        assert window.interaction_id == interaction.pk
        assert WitnessReactionTarget.objects.get(window=window).legend_entry_id == deed.pk


class ARollReadFromTheOtherSide(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        level=st.sampled_from([-2, -1, 1, 2]),
        gap=st.integers(-8, 8),
        points=st.integers(0, 200),
        face=st.integers(1, 100),
    )
    @example(level=2, gap=3, points=25, face=73)
    def test_only_the_outcome_is_mirrored(
        self, level: int, gap: int, points: int, face: int
    ) -> None:
        outcomes = {
            at: CheckOutcomeFactory(name=f"<level {at}>", success_level=at) for at in (-2, -1, 1, 2)
        }
        rolled = CheckResult(
            check_type=CheckTypeFactory(),
            outcome=outcomes[level],
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=gap,
            trait_points=points,
            aspect_bonus=0,
            total_points=points,
            effective_roll=face,
        )

        mirrored = rolled.with_outcome(mirrored_outcome(rolled.outcome))

        assert mirrored.outcome == outcomes[-level]
        # The PC's own result is still the one she rolled.
        assert rolled.outcome == outcomes[level]
        unchanged = [field.name for field in fields(CheckResult) if field.name != "outcome"]
        assert [getattr(mirrored, name) for name in unchanged] == [
            getattr(rolled, name) for name in unchanged
        ]
        assert (mirrored.rank_difference, mirrored.total_points, mirrored.effective_roll) == (
            gap,
            points,
            face,
        )
