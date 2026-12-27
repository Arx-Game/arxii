"""Fuzz: how hard a face is to place, and what one roll at it tells (#5697).

The rules, from ``docs/systems/appearance_and_identity.md`` ("Identification loop"):

- "A mundane overlay holds a difficulty word read at the target's own level (Easy, Normal or
  Hard by concealment). A magical overlay keeps fixed points (45, 75 and 100)"; a name-only
  mask "is Trivial at the target's level"; with neither there is nothing to identify.
- An active relationship and the fame of the true persona each ease it, and "both eases stack
  additively". "A mundane difficulty may fall below 0; a magical one is floored there."
- "Auto-fail starts at ``AUTO_FAIL_GAP`` past Harrowing at the target's level, or at 100
  points for a magical overlay." The gap is 10 points.
- A kit's quality adds to the baseline: nothing at a multiplier of 1.0, 5 at 1.5 and 10 at 2.0
  (the comment over ``_KIT_QUALITY_SCALE``).
- "The identity reading is the stored roll, one level higher for a correct named guess, less
  the disguise's concealment ... A reading above 0 succeeds." A bare false name is Trivial, a
  level under the look's Normal, so a roll at 0 sees through it (#5423).
- A guess names the true persona "case-insensitively"; "a wrong guess is just a failure".
- A botch (-2 or worse) names a Functionary and never a player's character, and with no
  Functionary in the world is a plain failure. A repeated botch names nobody.
- Success writes one ``PersonaDiscovery``; a repeat is already known and rolls nothing.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.gm_words import gm_word_difficulty
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.forms.factories import CharacterFormFactory
from world.forms.models import ConcealmentLevel, DisguiseKind, FormType
from world.forms.services import apply_disguise
from world.forms.services.identification import (
    attempt_identification,
    identification_difficulty,
)
from world.forms.types import IdentificationOutcome
from world.items.factories import ItemInstanceFactory
from world.items.models import QualityTier
from world.npc_services.factories import FunctionaryFactory, NPCRoleFactory
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.action_constants import DifficultyChoice
from world.scenes.models import PersonaDiscovery
from world.scenes.services import create_mask
from world.societies.constants import FameTier
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

WORDS = {
    ConcealmentLevel.NONE: DifficultyChoice.EASY,
    ConcealmentLevel.DESCRIPTOR: DifficultyChoice.NORMAL,
    ConcealmentLevel.FULL: DifficultyChoice.HARD,
}
POINTS = {
    ConcealmentLevel.NONE: 45,
    ConcealmentLevel.DESCRIPTOR: 75,
    ConcealmentLevel.FULL: 100,
}
KIT_BONUS = {None: 0, 1.0: 0, 1.5: 5, 2.0: 10, 4.6: 36, 5.2: 42, 10.0: 90}
CANT_PLACE = "You can't place who is underneath."
MASK, NOTHING = "mask", "nothing"

faces = st.one_of(
    st.sampled_from([NOTHING, MASK]),
    st.tuples(
        st.sampled_from(DisguiseKind.values),
        st.sampled_from(list(WORDS)),
        st.sampled_from(list(KIT_BONUS)),
    ),
)
famous = st.sampled_from([tier for tier in FameTier.values if tier != FameTier.NORMAL])


class HowHardAFaceIsToPlace(HypothesisTestCase):
    def _put_on(self, sheet, face) -> None:
        if face == MASK:
            create_mask(sheet, name="Nobody in Particular")
        elif face != NOTHING:
            kind, concealment, quality = face
            kit = None
            if quality is not None:
                tier = QualityTier.objects.create(
                    name="<kit tier>",
                    color_hex="#123456",
                    numeric_min=0,
                    numeric_max=100,
                    stat_multiplier=quality,
                    sort_order=99,
                )
                kit = ItemInstanceFactory(quality_tier=tier)
            form = CharacterFormFactory(
                character=sheet, form_type=FormType.DISGUISE, kit_instance=kit
            )
            apply_disguise(sheet.character, form, kind=kind, concealment_level=concealment)

    @settings(max_examples=30)
    @given(face=faces, level=st.none() | st.integers(1, 12), tier=famous)
    @example(face=NOTHING, level=1, tier=FameTier.CELEBRITY)
    @example(face=MASK, level=None, tier=FameTier.CELEBRITY)
    @example(face=MASK, level=1, tier=FameTier.WORLD_FAMOUS)
    @example(
        face=(DisguiseKind.MUNDANE, ConcealmentLevel.DESCRIPTOR, None),
        level=None,
        tier=FameTier.WORLD_FAMOUS,
    )
    @example(
        face=(DisguiseKind.MUNDANE, ConcealmentLevel.NONE, None),
        level=None,
        tier=FameTier.TALKED_ABOUT,
    )
    # Hard is 32 points short of Harrowing on this ladder: 4 past it can be rolled, 10 cannot.
    @example(
        face=(DisguiseKind.MUNDANE, ConcealmentLevel.FULL, 4.6), level=1, tier=FameTier.TALKED_ABOUT
    )
    @example(
        face=(DisguiseKind.MUNDANE, ConcealmentLevel.FULL, 5.2), level=1, tier=FameTier.TALKED_ABOUT
    )
    @example(
        face=(DisguiseKind.MAGICAL, ConcealmentLevel.FULL, None),
        level=1,
        tier=FameTier.WORLD_FAMOUS,
    )
    @example(
        face=(DisguiseKind.MAGICAL, ConcealmentLevel.FULL, 10.0),
        level=1,
        tier=FameTier.TALKED_ABOUT,
    )
    @example(
        face=(DisguiseKind.MUNDANE, ConcealmentLevel.DESCRIPTOR, 2.0),
        level=4,
        tier=FameTier.CELEBRITY,
    )
    def test_the_disguise_sets_it_and_knowing_her_eases_it(
        self, face: object, level: int | None, tier: str
    ) -> None:
        flush_test_caches()
        ensure_level_ladder()
        viewer, target = CharacterSheetFactory(), CharacterSheetFactory()
        if level is None:
            level = 1  # A character with no class level is read at level 1.
        else:
            CharacterClassLevelFactory(character=target, level=level, is_primary=True)
        self._put_on(target, face)

        def odds():
            return identification_difficulty(viewer, target.character)

        stranger = odds()
        tie = CharacterRelationshipFactory(source=viewer, target=target, is_active=True)
        friend = odds()
        persona = target.primary_persona
        persona.fame_tier = tier
        persona.save()
        both = odds()
        tie.is_active = False
        tie.save()
        admirer = odds()

        if face == NOTHING:
            for read in (stranger, friend, admirer, both):
                self.assertFalse(read.applicable)
                self.assertFalse(read.auto_fail)
                self.assertEqual((read.difficulty, read.baseline, read.guess_ease), (0, 0, 0))
            return

        magical = face != MASK and face[0] == DisguiseKind.MAGICAL
        if face == MASK:
            baseline = gm_word_difficulty(DifficultyChoice.TRIVIAL, level)
        elif magical:
            baseline = POINTS[face[1]] + KIT_BONUS[face[2]]
        else:
            baseline = gm_word_difficulty(WORDS[face[1]], level) + KIT_BONUS[face[2]]
        limit = 100 if magical else gm_word_difficulty(DifficultyChoice.HARROWING, level) + 10
        # A bare false name or a plain mundane disguise is never past the limit.
        kitless = face == MASK or KIT_BONUS[face[2]] == 0
        if not magical and kitless:
            self.assertFalse(stranger.auto_fail)
        self.assertEqual(stranger.familiarity_ease, 0)
        self.assertGreater(friend.familiarity_ease, 0)
        self.assertGreater(admirer.familiarity_ease, 0)
        self.assertEqual(both.familiarity_ease, friend.familiarity_ease + admirer.familiarity_ease)
        for read in (stranger, friend, admirer, both):
            self.assertTrue(read.applicable)
            self.assertEqual(read.baseline, baseline)
            self.assertEqual(read.kit_quality_bonus, 0 if face == MASK else KIT_BONUS[face[2]])
            # What a right guess is worth is shown, and is no part of the difficulty.
            self.assertGreater(read.guess_ease, 0)
            eased = baseline - read.familiarity_ease
            self.assertEqual(read.difficulty, max(0, eased) if magical else eased)
            self.assertEqual(read.auto_fail, eased >= limit)


guesses = st.sampled_from([None, "Definitely Not Them", "Sable Ward", " sABLE wARD "])


class WhatOneRollTells(HypothesisTestCase):
    @settings(max_examples=30)
    @given(roll=st.integers(-3, 3), guess=guesses, clerk=st.booleans(), masked=st.booleans())
    @example(roll=0, guess=None, clerk=False, masked=True)
    @example(roll=2, guess=None, clerk=False, masked=True)
    @example(roll=-1, guess=None, clerk=False, masked=True)
    @example(roll=-1, guess="sable ward", clerk=False, masked=True)
    @example(roll=-1, guess="Definitely Not Them", clerk=False, masked=True)
    @example(roll=-2, guess=None, clerk=True, masked=True)
    @example(roll=-2, guess=None, clerk=False, masked=True)
    @example(roll=-3, guess=None, clerk=False, masked=True)
    @example(roll=3, guess=None, clerk=True, masked=False)
    def test_the_stored_roll_places_her_or_does_not(
        self, roll: int, guess: str | None, clerk: bool, masked: bool
    ) -> None:
        flush_test_caches()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        rolled = CheckOutcomeFactory(name="<rolled>", success_level=roll)
        best = CheckOutcomeFactory(name="<best>", success_level=3)
        viewer, target = CharacterSheetFactory(), CharacterSheetFactory()
        persona = target.primary_persona
        persona.name = "Sable Ward"
        persona.save()
        if masked:
            create_mask(target, name="Nobody in Particular")
        if clerk:
            FunctionaryFactory(role=NPCRoleFactory(name="Gate Clerk"), name_override="Old Marta")

        def study(outcome, *, first_study: bool):
            with force_every_check_outcome(outcome) as capture:
                result = attempt_identification(
                    viewer.character, target.character, guess, first_study=first_study
                )
            return result, len(capture.calls)

        first, rolls = study(rolled, first_study=True)
        # Asked again, the roll made is the roll read, however well the dice would fall now.
        again, more_rolls = study(best, first_study=False)

        self.assertEqual((rolls, more_rolls), (1 if masked else 0, 0))
        guessed = guess is not None and guess.strip().lower() == "sable ward"
        placed = masked and roll + guessed >= 0
        self.assertEqual(PersonaDiscovery.objects.count(), 1 if placed else 0)
        if placed:
            self.assertEqual(first.outcome, IdentificationOutcome.SUCCESS)
            self.assertEqual(first.player_message, "That is Sable Ward.")
            self.assertEqual(again.outcome, IdentificationOutcome.ALREADY_KNOWN)
            self.assertEqual(again.revealed_name, "Sable Ward")
            self.assertEqual(again.player_message, "You already know this face.")
            return
        if masked and roll <= -2 and clerk:
            self.assertEqual(first.outcome, IdentificationOutcome.BOTCH_FAKE_ID)
            self.assertEqual(first.player_message, "That is Old Marta.")
        else:
            self.assertEqual(first.outcome, IdentificationOutcome.FAILURE)
            self.assertEqual((first.revealed_name, first.player_message), ("", CANT_PLACE))
        self.assertEqual(again.outcome, IdentificationOutcome.FAILURE)
        self.assertEqual((again.revealed_name, again.player_message), ("", CANT_PLACE))
