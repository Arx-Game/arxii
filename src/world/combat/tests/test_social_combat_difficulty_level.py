"""Tests for the CombatOpponent.level -> resist-path wiring fix

(#2707 whole-branch-review finding 4).

``_social_combat_difficulty`` (backing Demoralize/Taunt/Parley) obtained a
CombatOpponent's morale defense via
``compute_resist_increment(target.objectdb, effort_level)``. That resolved level
through the objectdb's ``CharacterClassLevel`` rows, which an EPHEMERAL
CombatOpponent (the default -- a fresh CombatNPC objectdb, not a persona-backed
character) has none of, so it always floored at 1 -- ``CombatOpponent.level`` was
silently ignored on this path even though the SAME opponent's offense already
opposed PC checks at its real authored level (via ``level_opposition``). This is
the case that was broken, so it is the case these tests cover: an ephemeral
opponent, never a persona-backed one.
"""

from types import SimpleNamespace
from unittest import mock

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, create_resistance_check_types
from world.combat.constants import CombatManeuver
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.combat.services import _social_combat_difficulty, _social_verb_success_level
from world.combat.services.declarations.social_check import SUBTLE_SOCIAL_MANEUVERS
from world.mechanics.constants import (
    SOCIAL_DEFENSE_CATEGORY_NAME,
    SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.scenes.action_constants import DIFFICULTY_BAND_STEP
from world.traits.factories import ensure_level_ladder
from world.traits.models import PointConversionRange, TraitType


class SocialCombatDifficultyLevelTests(TestCase):
    """A high-level ephemeral opponent must resist harder than a low-level one."""

    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        create_resistance_check_types()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        cls.encounter = CombatEncounterFactory()
        cls.actor = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()

    def test_high_level_ephemeral_opponent_resists_harder_than_low_level(self):
        """The gap this fix closes: without level_override this used to be a tie."""
        low = CombatOpponentFactory(encounter=self.encounter, level=1)
        high = CombatOpponentFactory(encounter=self.encounter, level=20)

        # Confirm the fixture actually is the broken case: an ephemeral opponent
        # with no persona/CharacterClassLevel rows behind its objectdb.
        self.assertTrue(low.objectdb_is_ephemeral)
        self.assertTrue(high.objectdb_is_ephemeral)
        self.assertIsNotNone(low.objectdb)
        self.assertIsNotNone(high.objectdb)

        low_difficulty = _social_combat_difficulty(
            low, actor_sheet=self.actor, check_type=self.check_type
        ).difficulty
        high_difficulty = _social_combat_difficulty(
            high, actor_sheet=self.actor, check_type=self.check_type
        ).difficulty

        self.assertGreater(high_difficulty, low_difficulty)
        # An ephemeral opponent has no sheet, so it resists as its level's baseline: level
        # 20's 170 and the three tier jumps of 24 at levels 6, 11 and 16, less level 1's 18.
        self.assertEqual(high_difficulty - low_difficulty, 170 + 3 * 24 - 18)


class SocialCombatSubtleVerbTests(TestCase):
    """Demoralize and Taunt are subtle for the target's card (#5381).

    The card table's row for Oblivious: "Social actions that rely on subtlety are one tier
    harder against the character: Flirt, Seduce, Blackmail, Demoralize and Taunt. Other
    social actions are unchanged."

    U-keep: module tests of which verbs say they are subtle and of the term reaching a
    sheeted opponent; the verbs' own journeys cover the roll.
    """

    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        create_resistance_check_types()
        cls.encounter = CombatEncounterFactory()
        cls.actor = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()

    def test_the_two_subtle_verbs_are_demoralize_and_taunt(self):
        self.assertEqual(SUBTLE_SOCIAL_MANEUVERS, {CombatManeuver.DEMORALIZE, CombatManeuver.TAUNT})

    def test_the_verb_roll_says_whether_its_maneuver_is_subtle(self):
        participant = SimpleNamespace(character_sheet=self.actor)
        for maneuver, subtle in (
            (CombatManeuver.DEMORALIZE, True),
            (CombatManeuver.TAUNT, True),
            (CombatManeuver.PARLEY, False),
        ):
            with (
                self.subTest(maneuver=maneuver),
                mock.patch(
                    "world.combat.services.declarations.social_check._social_combat_difficulty",
                    side_effect=_StopAfterGrading,
                ) as graded,
                self.assertRaises(_StopAfterGrading),
            ):
                _social_verb_success_level(
                    participant, self.check_type, SimpleNamespace(maneuver=maneuver), object()
                )
            self.assertEqual(graded.call_args.kwargs["subtle"], subtle)

    def test_a_subtle_verb_is_one_tier_harder_against_an_oblivious_opponent(self):
        oblivious = CharacterSheetFactory()
        grant_lever(
            oblivious, SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, 1
        )
        opponent = CombatOpponentFactory(
            encounter=self.encounter, level=1, persona=oblivious.primary_persona
        )

        plain = _social_combat_difficulty(
            opponent, actor_sheet=self.actor, check_type=self.check_type
        ).difficulty
        subtle = _social_combat_difficulty(
            opponent, actor_sheet=self.actor, check_type=self.check_type, subtle=True
        ).difficulty

        self.assertEqual(subtle - plain, DIFFICULTY_BAND_STEP)

    def test_an_opponent_with_no_sheet_reads_no_card(self):
        grant_lever(
            self.actor, SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, 1
        )
        opponent = CombatOpponentFactory(encounter=self.encounter, level=1)

        plain = _social_combat_difficulty(
            opponent, actor_sheet=self.actor, check_type=self.check_type
        ).difficulty
        subtle = _social_combat_difficulty(
            opponent, actor_sheet=self.actor, check_type=self.check_type, subtle=True
        ).difficulty

        self.assertEqual(subtle, plain)


class _StopAfterGrading(Exception):
    """Raised by the patched grade so the verb roll stops before it rolls."""
