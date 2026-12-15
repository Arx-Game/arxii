"""Fuzz: what a study reads, and how often it rolls (#5423).

The rules, from the owner's words in the approved spec:

    "Just definitely not for looking at people normally": a look with no sense up that sees
    through nothing hidden writes no notice roll and sends the target no line.
    "Probably one roll to keep things simple": whatever order a viewer looks, studies and
    identifies in, she holds at most one stored roll against a face or a thing in a scene.
    "agree on 1-5": a study that finds nothing reads the same as one that fails.
    "It's not binary": whatever conceals a thing, some sight value reads it.
    Rule 16: a sight at 0 reads nothing of its kind, whatever the roll.

The oracles below are written from those rules, never read back from the code.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.constants import SIGHT_CAPABILITY_NAMES, SightCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.types import SightValues
from world.forms.constants import StudyKind
from world.forms.models import LookOutcomeAward, LookResult
from world.forms.services.appearance import FaceRead
from world.forms.services.identification import attempt_identification
from world.forms.services.looks import NOTICED_LINE, look_key
from world.forms.services.study import Finding, read_look, reads, study_person
from world.scenes.models import Interaction
from world.scenes.services import create_mask
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

LEVELS = (-2, -1, 0, 1, 2)
levels = st.sampled_from(LEVELS)
#: The sights that read something; the veil only hides.
READING_SIGHTS = sorted(set(SIGHT_CAPABILITY_NAMES) - {SightCapability.AURA_VEIL})
#: Readings never touch the sheet for a sight capability; the pure rules pass none.
NO_SHEET = cast("CharacterSheet", None)


def _finding(capability: str, concealment: int) -> Finding:
    return Finding(
        kind=StudyKind.HIDDEN_CONDITION,
        key="condition:1",
        required=capability,
        invasive=True,
        concealment=lambda: concealment,
    )


class SightIsNotBinary(SimpleTestCase):
    """ "It's not binary": some sight value reads any concealment; a sight at 0 reads none."""

    @settings(max_examples=200, deadline=None)
    @given(
        capability=st.sampled_from(READING_SIGHTS),
        concealment=st.integers(min_value=0, max_value=30),
        level=levels,
    )
    def test_some_sight_value_reads_every_concealment(self, capability, concealment, level):
        roll = LookResult(success_level=level)
        finding = _finding(capability, concealment)
        strong = SightValues(**{capability: 5 * (concealment + 3)})
        self.assertTrue(reads(roll, NO_SHEET, strong, finding))

    @settings(max_examples=200, deadline=None)
    @given(
        capability=st.sampled_from(READING_SIGHTS),
        others=st.integers(min_value=0, max_value=100),
        concealment=st.integers(min_value=-5, max_value=30),
        level=st.integers(min_value=-3, max_value=10),
    )
    def test_a_sight_at_zero_never_reads_its_kind(self, capability, others, concealment, level):
        roll = LookResult(success_level=level)
        values = {
            name: others for name in SIGHT_CAPABILITY_NAMES if name != capability
        }  # every other sight as strong as you like
        self.assertFalse(
            reads(roll, NO_SHEET, SightValues(**values), _finding(capability, concealment))
        )


class _AStranger(HypothesisTestCase):
    """A viewer and a target in no scene, with Perception authored and the sights seeded."""

    def _build(self):
        flush_test_caches()
        ensure_level_ladder()
        for name in SIGHT_CAPABILITY_NAMES:
            CapabilityTypeFactory(name=name, innate_level_tenths=0)
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.outcomes = {
            level: CheckOutcomeFactory(name=f"<study {level}>", success_level=level)
            for level in LEVELS
        }
        for outcome in self.outcomes.values():
            LookOutcomeAward.objects.create(outcome_tier=outcome, detail_chance_percent=100)
        self.viewer = CharacterSheetFactory()
        self.target = CharacterSheetFactory(matured_years=47, withered_years=0)
        create_mask(self.viewer, name="Heron Mask")

    def hidden_hold(self) -> None:
        """A hold that alters behaviour, which plain eyes can find on a study."""
        category = ConditionCategoryFactory(name="<hold>", alters_behavior=True)
        ConditionInstanceFactory(
            target=self.target.character,
            condition=ConditionTemplateFactory(
                name="<hold>", category=category, is_visible_to_others=False
            ),
        )

    def sense_up(self, capability: str) -> None:
        ConditionInstanceFactory(
            target=self.viewer.character,
            condition=ConditionTemplateFactory(
                name=f"<{capability}>", **{_FACTORY_FLAGS[capability]: True}
            ),
        )


_FACTORY_FLAGS = {
    SightCapability.AURA_SIGHT: "sight_reads_aura",
    SightCapability.SCAR_SIGHT: "sight_reads_scars",
    SightCapability.PERK_SIGHT: "sight_reads_perks",
    SightCapability.TRUE_SIGHT: "sight_reads_true_nature",
}


def _notices() -> list[str]:
    return [
        row.content
        for row in Interaction.objects.all()
        if row.content.endswith(NOTICED_LINE.format(name=""))
    ]


class AnOrdinaryLookTellsNobody(_AStranger):
    """ "Just definitely not for looking at people normally"."""

    @settings(max_examples=20, deadline=None)
    @given(masked=st.booleans(), hidden=st.booleans(), level=levels)
    def test_a_look_with_no_sense_that_sees_through_nothing_is_never_noticed(
        self, masked, hidden, level
    ):
        self._build()
        if masked:
            create_mask(self.target, name="Stag Mask")
        if hidden:
            self.hidden_hold()

        with force_every_check_outcome(self.outcomes[level]):
            read = read_look(self.viewer, FaceRead(self.target))

        if not read.reveal.keys:
            self.assertEqual(_notices(), [])
        # No sense is up, so nothing hidden is listed whatever the roll.
        self.assertEqual(read.findings, [])
        if not masked:
            # A bare face has nothing to see through: no roll at all.
            self.assertFalse(LookResult.objects.exists())


class OneRollWhateverTheOrder(_AStranger):
    """ "Probably one roll to keep things simple"."""

    acts = st.lists(
        st.sampled_from(("look", "study", "identity", "mood", "identify")),
        min_size=1,
        max_size=6,
    )

    @settings(max_examples=25, deadline=None)
    @given(acts=acts, level=levels)
    def test_at_most_one_stored_roll_per_viewer_and_face(self, acts, level):
        self._build()
        create_mask(self.target, name="Stag Mask")
        self.hidden_hold()
        self.sense_up(SightCapability.AURA_SIGHT)

        with force_every_check_outcome(self.outcomes[level]):
            for act in acts:
                if act == "look":
                    read_look(self.viewer, FaceRead(self.target))
                elif act == "identify":
                    attempt_identification(self.viewer.character, self.target.character)
                else:
                    purpose = "" if act == "study" else act
                    study_person(self.viewer, self.target, purpose=purpose)

        self.assertLessEqual(LookResult.objects.filter(viewer=self.viewer).count(), 1)


class NothingFoundReadsAsAFailure(_AStranger):
    """ "agree on 1-5": a study that finds nothing reads the same as one that fails."""

    @settings(max_examples=len(LEVELS) * 2, deadline=None)
    @given(level=levels, capability=st.sampled_from(sorted(_FACTORY_FLAGS)))
    def test_an_empty_study_and_a_failed_one_give_the_same_answer(self, level, capability):
        self._build()
        self.sense_up(capability)
        look_key(self.viewer, self.target).store(level)
        empty = study_person(self.viewer, self.target)

        self.hidden_hold()
        found = study_person(self.viewer, self.target)

        # Nothing is there to find: whatever the roll, the answer is the failure's.
        self.assertFalse(empty.success)
        if not found.success:
            self.assertEqual(found, empty)
