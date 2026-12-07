"""Tests for the one social difficulty function (#4145)."""

from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, create_resistance_check_types
from world.checks.social_target import (
    DriveHit,
    social_defense_tiers,
    social_target_difficulty,
)
from world.magic.constants import TargetKind
from world.magic.factories import ThreadFactory
from world.mechanics.constants import (
    SOCIAL_DEFENSE_CATEGORY_NAME,
    SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TARGET_NAMES,
    SOCIAL_DEFENSE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME,
)
from world.mechanics.factories import ModifierTargetFactory
from world.mechanics.test_helpers import grant_lever
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipCapstoneFactory,
)
from world.scenes.action_constants import DIFFICULTY_BAND_STEP
from world.traits.factories import ensure_level_ladder


class SocialTargetDifficultyTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        create_resistance_check_types()
        cls.actor = CharacterSheetFactory()
        cls.target = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()
        cls.sway = ModifierTargetFactory()

    def test_drive_strength_eases_by_bands(self) -> None:
        plain = social_target_difficulty(
            actor_sheet=self.actor,
            target_character=self.target.character,
            check_type=self.check_type,
            base_difficulty=60,
        )
        eased = social_target_difficulty(
            actor_sheet=self.actor,
            target_character=self.target.character,
            check_type=self.check_type,
            base_difficulty=60,
            drive_hits=[DriveHit(label="fearful", strength=2)],
        )
        self.assertEqual(plain.difficulty - eased.difficulty, 2 * DIFFICULTY_BAND_STEP)
        self.assertEqual(eased.eased_bands, 2)

    def test_sway_counts_once_plus_drive_strength(self) -> None:
        with patch("world.checks.social_target.get_modifier_total", return_value=4):
            result = social_target_difficulty(
                actor_sheet=self.actor,
                target_character=None,
                check_type=self.check_type,
                sway_target=self.sway,
                drive_hits=[DriveHit(label="fearful", strength=2)],
            )
        self.assertEqual(sum(c.value for c in result.contributions), 4 * 3)

    def test_sway_counts_once_without_a_drive(self) -> None:
        with patch("world.checks.social_target.get_modifier_total", return_value=4):
            result = social_target_difficulty(
                actor_sheet=self.actor,
                target_character=None,
                check_type=self.check_type,
                sway_target=self.sway,
            )
        self.assertEqual(sum(c.value for c in result.contributions), 4)

    def test_mindless_resistance_and_never_negative(self) -> None:
        result = social_target_difficulty(
            actor_sheet=self.actor,
            target_character=None,
            check_type=self.check_type,
            base_difficulty=0,
            drive_hits=[DriveHit(label="x", strength=3)],
            mindless_resistance=30,
        )
        # 30 - 45: the grade can be below 0 (#5405), and a caller wanting a floor takes it.
        self.assertEqual(result.difficulty, 30 - 3 * DIFFICULTY_BAND_STEP)
        self.assertEqual(result.floored().difficulty, 0)

    def test_target_level_adds_resistance(self) -> None:
        low = social_target_difficulty(
            actor_sheet=self.actor,
            target_character=self.target.character,
            check_type=self.check_type,
            target_level=1,
        )
        high = social_target_difficulty(
            actor_sheet=self.actor,
            target_character=self.target.character,
            check_type=self.check_type,
            target_level=10,
        )
        self.assertGreater(high.difficulty, low.difficulty)


class SocialDefenseCardTermTests(TestCase):
    """The tiers the TARGET's cards add to a social check against them (#5381).

    From the card table: Painfully Naive "Social checks against the character are one tier
    easier"; Cynical "one tier harder"; Oblivious "Social actions that rely on subtlety are
    one tier harder against the character ... Other social actions are unchanged"; Trusting
    "two tiers easier when they come from someone the character has a relationship thread
    with". One tier is ``DIFFICULTY_BAND_STEP``.

    U-keep: module tests of one reader's terms; the scene action and the combat verbs
    that pass ``subtle`` are covered in their own modules.
    """

    BASE = 60

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        create_resistance_check_types()
        cls.actor = CharacterSheetFactory()
        cls.stranger = CharacterSheetFactory()
        cls.target = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()

    def _difficulty(self, *, actor: object = None, subtle: bool = False) -> int:
        return social_target_difficulty(
            actor_sheet=self.actor if actor is None else actor,
            target_character=self.target.character,
            check_type=self.check_type,
            base_difficulty=self.BASE,
            resist_increment=0,
            subtle=subtle,
        ).difficulty

    def _card(self, target_name: str, tiers: int) -> None:
        grant_lever(self.target, SOCIAL_DEFENSE_CATEGORY_NAME, target_name, tiers)

    def _thread_toward(self, other: object, *, retired: bool = False) -> None:
        ThreadFactory(
            owner=self.target,
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship=CharacterRelationshipFactory(source=self.target, target=other),
            target_trait=None,
            retired_at=timezone.now() if retired else None,
        )

    def test_no_card_changes_nothing(self) -> None:
        self.assertEqual(self._difficulty(), self.BASE)
        self.assertEqual(self._difficulty(subtle=True), self.BASE)

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        for name in SOCIAL_DEFENSE_TARGET_NAMES:
            self._card(name, 0)
        self._thread_toward(self.actor)

        self.assertEqual(self._difficulty(subtle=True), self.BASE)

    def test_painfully_naive_is_one_tier_easier(self) -> None:
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, -1)

        self.assertEqual(self._difficulty(), self.BASE - DIFFICULTY_BAND_STEP)

    def test_cynical_is_one_tier_harder(self) -> None:
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, 1)

        self.assertEqual(self._difficulty(), self.BASE + DIFFICULTY_BAND_STEP)

    def test_the_two_would_cancel_if_one_character_held_both(self) -> None:
        # The two cards exclude each other; the arithmetic still adds.
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, -1)
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, 1)

        self.assertEqual(self._difficulty(), self.BASE)

    def test_oblivious_is_harder_only_for_a_subtle_action(self) -> None:
        self._card(SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, 1)

        self.assertEqual(self._difficulty(), self.BASE)
        self.assertEqual(self._difficulty(subtle=True), self.BASE + DIFFICULTY_BAND_STEP)

    def test_trusting_is_two_tiers_easier_for_someone_they_wove_a_thread_toward(self) -> None:
        self._card(SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, -2)
        self._thread_toward(self.actor)

        self.assertEqual(self._difficulty(), self.BASE - 2 * DIFFICULTY_BAND_STEP)
        self.assertEqual(self._difficulty(actor=self.stranger), self.BASE)

    def test_trusting_does_not_count_a_thread_the_actor_wove(self) -> None:
        self._card(SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, -2)
        ThreadFactory(
            owner=self.actor,
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship=CharacterRelationshipFactory(source=self.actor, target=self.target),
            target_trait=None,
        )

        self.assertEqual(self._difficulty(), self.BASE)

    def test_trusting_does_not_count_a_retired_thread(self) -> None:
        self._card(SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, -2)
        self._thread_toward(self.actor, retired=True)

        self.assertEqual(self._difficulty(), self.BASE)

    def test_trusting_counts_a_capstone_thread(self) -> None:
        self._card(SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, -2)
        capstone = RelationshipCapstoneFactory(
            relationship=CharacterRelationshipFactory(source=self.target, target=self.actor)
        )
        ThreadFactory(
            owner=self.target,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            target_capstone=capstone,
            target_trait=None,
        )

        self.assertEqual(self._difficulty(), self.BASE - 2 * DIFFICULTY_BAND_STEP)

    def test_the_terms_add(self) -> None:
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, 1)
        self._card(SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, 1)
        self._card(SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, -2)
        self._thread_toward(self.actor)

        self.assertEqual(self._difficulty(subtle=True), self.BASE)
        self.assertEqual(self._difficulty(), self.BASE - DIFFICULTY_BAND_STEP)

    def test_the_card_terms_are_inside_the_floor_a_caller_applies(self) -> None:
        """The grade may be below 0 (#5405); ``floored`` holds it at 0, cards included."""
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, -10)

        self.assertEqual(self._difficulty(), self.BASE - 10 * DIFFICULTY_BAND_STEP)
        graded = social_target_difficulty(
            actor_sheet=self.actor,
            target_character=self.target.character,
            check_type=self.check_type,
            base_difficulty=self.BASE,
            resist_increment=0,
        )
        self.assertEqual(graded.floored().difficulty, 0)

    def test_a_target_with_no_sheet_reads_no_lever(self) -> None:
        self._card(SOCIAL_DEFENSE_TIER_TARGET_NAME, 1)
        bare = CharacterFactory(db_key="SheetlessSocialTarget")

        # Looking for the sheet is the one query; no lever is read after it.
        with self.assertNumQueries(1):
            self.assertEqual(social_defense_tiers(bare, self.actor, subtle=True), 0)
        with self.assertNumQueries(0):
            self.assertEqual(social_defense_tiers(None, self.actor, subtle=True), 0)

    def test_with_no_lever_authored_the_read_is_one_query(self) -> None:
        with self.assertNumQueries(1):
            self.assertEqual(
                social_defense_tiers(self.target.character, self.actor, subtle=True), 0
            )
