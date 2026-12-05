"""Affection-derived social difficulty + relative shifts (#1697)."""

from types import SimpleNamespace

from django.test import TestCase, override_settings

from world.scenes.action_constants import DIFFICULTY_VALUES, DifficultyChoice
from world.scenes.social_difficulty import resolved_base_difficulty


def _request(*, category, tier_modifier=0):
    """A minimal SceneActionRequest stand-in for the difficulty helper (it reads template only)."""
    template = SimpleNamespace(category=category, difficulty_tier_modifier=tier_modifier)
    return SimpleNamespace(action_template=template, initiator_persona=None)


class ResolvedBaseDifficultyTests(TestCase):
    def test_non_social_uses_absolute_choice(self) -> None:
        req = _request(category="magic")
        value = resolved_base_difficulty(
            action_request=req, difficulty_choice=DifficultyChoice.HARD, target_sheet=None
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.HARD])

    def test_social_neutral_no_target_is_normal(self) -> None:
        # No target_sheet → affection 0 (neutral); defender NORMAL → no shift → Normal.
        req = _request(category="social")
        value = resolved_base_difficulty(
            action_request=req, difficulty_choice=DifficultyChoice.NORMAL, target_sheet=None
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.NORMAL])

    def test_defender_hard_shifts_one_tier_above_the_derived_base(self) -> None:
        # Neutral base (Normal) + defender HARD (+1 tier relative to Normal) → Hard.
        req = _request(category="social")
        value = resolved_base_difficulty(
            action_request=req, difficulty_choice=DifficultyChoice.HARD, target_sheet=None
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.HARD])

    def test_seduce_tier_modifier_adds_a_tier(self) -> None:
        # Neutral base (Normal) + defender NORMAL (no shift) + Seduce (+1 tier) → Hard.
        req = _request(category="social", tier_modifier=1)
        value = resolved_base_difficulty(
            action_request=req, difficulty_choice=DifficultyChoice.NORMAL, target_sheet=None
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.HARD])

    def test_clamps_at_the_top_tier(self) -> None:
        # Defender DAUNTING (+2) + Seduce (+1) from Normal base → clamps at Harrowing (top).
        req = _request(category="social", tier_modifier=1)
        value = resolved_base_difficulty(
            action_request=req, difficulty_choice=DifficultyChoice.DAUNTING, target_sheet=None
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.HARROWING])


@override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_smitten_condition gates on #2698
class AffectionTierLadderTests(TestCase):
    """The #1697 ladder: one tier per affection band, rungs from the #3957 tier ladder."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.relationships.factories import RelationshipTierFactory

        for tier_number, depth_threshold in ((1, 25), (2, 100), (3, 500), (4, 2000)):
            RelationshipTierFactory(tier_number=tier_number, depth_threshold=depth_threshold)

    def setUp(self) -> None:
        from evennia.utils.idmapper.models import flush_cache

        from world.character_sheets.factories import CharacterSheetFactory

        flush_cache()
        self.actor_sheet = CharacterSheetFactory()
        self.target_sheet = CharacterSheetFactory()

    def _social_request(self, tier_modifier: int = 0):
        template = SimpleNamespace(category="social", difficulty_tier_modifier=tier_modifier)
        persona = SimpleNamespace(character_sheet=self.actor_sheet)
        return SimpleNamespace(action_template=template, initiator_persona=persona)

    def _give_affection(self, amount: int) -> None:
        """Give the target's side `amount` net affection toward the actor (conflict if negative)."""
        from world.relationships.models import CharacterRelationship

        relationship, _ = CharacterRelationship.objects.get_or_create(
            source=self.target_sheet, target=self.actor_sheet
        )
        if amount >= 0:
            relationship.affection = amount
        else:
            relationship.conflict = -amount
        relationship.save()

    def _value(self, tier_modifier: int = 0) -> int:
        return resolved_base_difficulty(
            action_request=self._social_request(tier_modifier),
            difficulty_choice=DifficultyChoice.NORMAL,
            target_sheet=self.target_sheet,
        )

    def test_one_band_of_warmth_eases_one_tier(self) -> None:
        self._give_affection(25)
        self.assertEqual(self._value(), DIFFICULTY_VALUES[DifficultyChoice.EASY])

    def test_two_bands_of_warmth_ease_two_tiers(self) -> None:
        self._give_affection(100)
        self.assertEqual(self._value(), DIFFICULTY_VALUES[DifficultyChoice.TRIVIAL])

    def test_one_band_of_dislike_hardens_one_tier(self) -> None:
        self._give_affection(-25)
        self.assertEqual(self._value(), DIFFICULTY_VALUES[DifficultyChoice.HARD])

    def test_deep_hostility_clamps_at_harrowing(self) -> None:
        self._give_affection(-2000)
        self.assertEqual(self._value(), DIFFICULTY_VALUES[DifficultyChoice.HARROWING])

    def test_below_first_band_stays_normal(self) -> None:
        self._give_affection(10)
        self.assertEqual(self._value(), DIFFICULTY_VALUES[DifficultyChoice.NORMAL])

    def test_exploitable_condition_eases_rolls_against_the_bearer(self) -> None:
        from world.conditions.services import apply_condition
        from world.seeds.social_actions import ensure_smitten_condition

        smitten = ensure_smitten_condition()
        apply_condition(self.target_sheet.character, smitten, severity=1)
        # Neutral base (Normal) − 2 exploitable tiers → Trivial.
        self.assertEqual(self._value(), DIFFICULTY_VALUES[DifficultyChoice.TRIVIAL])


@override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_smitten_condition gates on #2698
class NonSocialExploitableEasingTests(TestCase):
    """#2241: exploitable_tiers easing extends beyond social-category checks."""

    def setUp(self) -> None:
        from evennia.utils.idmapper.models import flush_cache

        from world.character_sheets.factories import CharacterSheetFactory

        flush_cache()
        self.actor_sheet = CharacterSheetFactory()
        self.target_sheet = CharacterSheetFactory()

    def _non_social_request(self):
        template = SimpleNamespace(category="items", difficulty_tier_modifier=0)
        persona = SimpleNamespace(character_sheet=self.actor_sheet)
        return SimpleNamespace(action_template=template, initiator_persona=persona)

    def test_non_social_no_target_uses_absolute_choice(self) -> None:
        """Non-social with no target → raw difficulty choice (no easing)."""
        req = self._non_social_request()
        value = resolved_base_difficulty(
            action_request=req,
            difficulty_choice=DifficultyChoice.HARD,
            target_sheet=None,
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.HARD])

    def test_non_social_no_exploitable_condition_is_unaffected(self) -> None:
        """Non-social with a target but no exploitable condition → raw difficulty."""
        req = self._non_social_request()
        value = resolved_base_difficulty(
            action_request=req,
            difficulty_choice=DifficultyChoice.HARD,
            target_sheet=self.target_sheet,
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.HARD])

    def test_non_social_with_exploitable_condition_eases_tiers(self) -> None:
        """Non-social with a Smitten target → eased by exploitable_tiers."""
        from world.conditions.services import apply_condition
        from world.seeds.social_actions import ensure_smitten_condition

        smitten = ensure_smitten_condition()
        apply_condition(self.target_sheet.character, smitten, severity=1)
        req = self._non_social_request()
        # HARD (index 3) − 2 exploitable tiers → EASY (index 1).
        value = resolved_base_difficulty(
            action_request=req,
            difficulty_choice=DifficultyChoice.HARD,
            target_sheet=self.target_sheet,
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.EASY])

    def test_non_social_exploitable_easing_clamps_at_trivial(self) -> None:
        """Easing clamps at the bottom of the tier ladder (Trivial)."""
        from world.conditions.services import apply_condition
        from world.seeds.social_actions import ensure_smitten_condition

        smitten = ensure_smitten_condition()
        apply_condition(self.target_sheet.character, smitten, severity=1)
        req = self._non_social_request()
        # NORMAL (index 2) − 2 exploitable tiers → TRIVIAL (index 0).
        value = resolved_base_difficulty(
            action_request=req,
            difficulty_choice=DifficultyChoice.NORMAL,
            target_sheet=self.target_sheet,
        )
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.TRIVIAL])

    def test_non_social_exploitable_easing_no_affection_base(self) -> None:
        """Non-social easing does NOT apply affection-derived base (social-only)."""
        from world.relationships.models import CharacterRelationship

        # Give the target high affection for the actor — should NOT ease a
        # non-social check (affection base is social-only).
        relationship, _ = CharacterRelationship.objects.get_or_create(
            source=self.target_sheet, target=self.actor_sheet
        )
        relationship.affection = 2000
        relationship.save()
        req = self._non_social_request()
        value = resolved_base_difficulty(
            action_request=req,
            difficulty_choice=DifficultyChoice.NORMAL,
            target_sheet=self.target_sheet,
        )
        # No exploitable condition → raw difficulty, despite high affection.
        self.assertEqual(value, DIFFICULTY_VALUES[DifficultyChoice.NORMAL])


class SubtleSceneActionTests(TestCase):
    """A scene action is subtle when its template defaults to a whisper (#5381).

    The spec's note on Oblivious: "A social action whose default is a whisper counts as
    subtle however a player delivers it."

    U-keep: a module test of what the scene path passes to the shared difficulty function;
    the action's journey covers the roll.
    """

    BASE = 60

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.mechanics.constants import (
            SOCIAL_DEFENSE_CATEGORY_NAME,
            SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
        )
        from world.mechanics.test_helpers import grant_lever

        cls.actor_sheet = CharacterSheetFactory()
        cls.oblivious = CharacterSheetFactory()
        grant_lever(
            cls.oblivious, SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, 1
        )

    def _graded(self, default_delivery: str) -> int:
        from world.scenes.action_services import _graded_scene_difficulty

        request = SimpleNamespace(
            action_template=SimpleNamespace(check_type=None, default_delivery=default_delivery),
            initiator_persona=SimpleNamespace(character_sheet=self.actor_sheet),
        )
        return _graded_scene_difficulty(
            action_request=request,
            target_persona=SimpleNamespace(character_sheet=self.oblivious),
            base=self.BASE,
            increment=0,
        )

    def test_a_whispered_action_is_one_tier_harder_against_oblivious(self) -> None:
        from world.scenes.action_constants import DIFFICULTY_BAND_STEP, ActionDelivery

        self.assertEqual(self._graded(ActionDelivery.WHISPER), self.BASE + DIFFICULTY_BAND_STEP)

    def test_any_other_action_is_unchanged(self) -> None:
        from world.scenes.action_constants import ActionDelivery

        self.assertEqual(self._graded(ActionDelivery.POSE), self.BASE)
        self.assertEqual(self._graded(ActionDelivery.TABLE_TALK), self.BASE)
