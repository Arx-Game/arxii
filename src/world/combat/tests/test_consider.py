"""Tests for the consider band computation and skew logic (#2716)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase

from world.checks.test_helpers import make_check_result
from world.combat.consider import (
    COARSE_BANDS,
    FINE_BANDS,
    apply_skew,
    band_prose,
    bias_direction,
    gap_to_band_index,
    health_band,
    skew_for_success_level,
)


class GapToBandIndexTest(TestCase):
    """Level gap maps to the correct band index."""

    def test_coarse_bands_have_five_entries(self) -> None:
        self.assertEqual(len(COARSE_BANDS), 5)

    def test_fine_bands_have_nine_entries(self) -> None:
        self.assertEqual(len(FINE_BANDS), 9)

    def test_coarse_far_above(self) -> None:
        self.assertEqual(gap_to_band_index(5, fine=False), 4)

    def test_coarse_far_below(self) -> None:
        self.assertEqual(gap_to_band_index(-5, fine=False), 0)

    def test_coarse_even_match(self) -> None:
        self.assertEqual(gap_to_band_index(0, fine=False), 2)

    def test_fine_beyond_reckoning(self) -> None:
        self.assertEqual(gap_to_band_index(10, fine=True), 8)

    def test_fine_beneath_notice(self) -> None:
        self.assertEqual(gap_to_band_index(-10, fine=True), 0)

    def test_fine_even_match(self) -> None:
        self.assertEqual(gap_to_band_index(0, fine=True), 4)

    def test_band_prose_returns_correct_string(self) -> None:
        self.assertEqual(band_prose(2, fine=False), "an even match")
        self.assertEqual(band_prose(4, fine=False), "far above you")
        self.assertEqual(band_prose(8, fine=True), "beyond your reckoning")


class SkewForSuccessLevelTest(TestCase):
    """Success level maps to the correct skew magnitude."""

    def test_precise_no_skew(self) -> None:
        self.assertEqual(skew_for_success_level(5), 0)
        self.assertEqual(skew_for_success_level(10), 0)

    def test_solid_no_skew(self) -> None:
        self.assertEqual(skew_for_success_level(1), 0)
        self.assertEqual(skew_for_success_level(4), 0)

    def test_mistaken_skew_one(self) -> None:
        self.assertEqual(skew_for_success_level(0), 1)
        self.assertEqual(skew_for_success_level(-4), 1)

    def test_wildly_wrong_skew_two(self) -> None:
        self.assertEqual(skew_for_success_level(-5), 2)
        self.assertEqual(skew_for_success_level(-9), 2)

    def test_crit_fail_skew_three(self) -> None:
        self.assertEqual(skew_for_success_level(-10), 3)


class BiasDirectionTest(TestCase):
    """Default bias direction is random; the seam is pluggable."""

    @patch("world.combat.consider.random.choice")
    def test_default_returns_plus_or_minus_one(self, mock_choice) -> None:
        mock_choice.return_value = 1
        self.assertEqual(bias_direction(2, 1, sheet=None), 1)

    @patch("world.combat.consider.random.choice")
    def test_default_can_return_negative(self, mock_choice) -> None:
        mock_choice.return_value = -1
        self.assertEqual(bias_direction(2, 1, sheet=None), -1)

    def test_zero_skew_returns_zero(self) -> None:
        self.assertEqual(bias_direction(2, 0, sheet=None), 0)


class OverconfidentBiasDirectionTest(TestCase):
    """bias_direction returns -1 for characters with the Overconfident distinction."""

    def test_overconfident_always_underestimates(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import ensure_consider_check_type
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionCategoryFactory,
            DistinctionFactory,
        )
        from world.mechanics.services import create_distinction_modifiers

        sheet = CharacterSheetFactory()
        category = DistinctionCategoryFactory(slug="personality")
        distinction = DistinctionFactory(
            slug="overconfident",
            category=category,
            cost_per_rank=-10,
        )
        # Wire the bias DistinctionEffect now that the distinction exists.
        ensure_consider_check_type()
        cd = CharacterDistinctionFactory(
            character=sheet,
            distinction=distinction,
        )
        create_distinction_modifiers(cd)
        # skew > 0, should always return -1 (underestimate)
        result = bias_direction(2, 1, sheet=sheet)
        self.assertEqual(result, -1)

    def test_overconfident_with_higher_skew(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import ensure_consider_check_type
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionCategoryFactory,
            DistinctionFactory,
        )
        from world.mechanics.services import create_distinction_modifiers

        sheet = CharacterSheetFactory()
        category = DistinctionCategoryFactory(slug="personality")
        distinction = DistinctionFactory(
            slug="overconfident",
            category=category,
        )
        ensure_consider_check_type()
        cd = CharacterDistinctionFactory(
            character=sheet,
            distinction=distinction,
        )
        create_distinction_modifiers(cd)
        # skew = 3 (crit fail), should still return -1
        result = bias_direction(2, 3, sheet=sheet)
        self.assertEqual(result, -1)

    def test_non_overconfident_uses_random(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import ensure_consider_check_type

        ensure_consider_check_type()
        sheet = CharacterSheetFactory()
        # No distinction — should fall through to random.choice
        with patch("world.combat.consider.random.choice") as mock_choice:
            mock_choice.return_value = 1
            result = bias_direction(2, 1, sheet=sheet)
            self.assertEqual(result, 1)

    def test_overconfident_zero_skew_returns_zero(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import ensure_consider_check_type
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionCategoryFactory,
            DistinctionFactory,
        )
        from world.mechanics.services import create_distinction_modifiers

        sheet = CharacterSheetFactory()
        category = DistinctionCategoryFactory(slug="personality")
        distinction = DistinctionFactory(
            slug="overconfident",
            category=category,
        )
        ensure_consider_check_type()
        cd = CharacterDistinctionFactory(
            character=sheet,
            distinction=distinction,
        )
        create_distinction_modifiers(cd)
        # skew == 0 always returns 0, even with the distinction
        result = bias_direction(2, 0, sheet=sheet)
        self.assertEqual(result, 0)


class BiasDirectionModifierTest(TestCase):
    """bias_direction reads get_modifier_total and interprets the sign."""

    def setUp(self) -> None:
        from world.combat.consider import ensure_consider_check_type

        ensure_consider_check_type()

    def test_direct_negative_modifier_biases_underestimate(self) -> None:
        """A CharacterModifier directly against the bias target (not via
        a distinction) also biases direction — proves multi-source principle."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.mechanics.models import (
            CharacterModifier,
            ModifierSource,
            ModifierTarget,
        )

        sheet = CharacterSheetFactory()
        target = ModifierTarget.objects.get(name="consider_bias_direction")
        # achievement_reward=True marks the source as a recognized non-distinction
        # source so get_modifier_breakdown includes it in other_mods (#909).
        source = ModifierSource.objects.create(achievement_reward=True)
        CharacterModifier.objects.create(
            character=sheet,
            target=target,
            value=-1,
            source=source,
        )
        result = bias_direction(2, 1, sheet=sheet)
        self.assertEqual(result, -1)

    def test_positive_modifier_biases_overestimate(self) -> None:
        """A positive modifier returns +1 (overestimate) — proves sign
        interpretation works both ways."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.mechanics.models import (
            CharacterModifier,
            ModifierSource,
            ModifierTarget,
        )

        sheet = CharacterSheetFactory()
        target = ModifierTarget.objects.get(name="consider_bias_direction")
        source = ModifierSource.objects.create(achievement_reward=True)
        CharacterModifier.objects.create(
            character=sheet,
            target=target,
            value=1,
            source=source,
        )
        result = bias_direction(2, 1, sheet=sheet)
        self.assertEqual(result, 1)


class ApplySkewTest(TestCase):
    """Skewed band indices clamp to valid range."""

    def test_no_skew_returns_true_index(self) -> None:
        self.assertEqual(apply_skew(2, 0, sheet=None, max_index=4), 2)

    @patch("world.combat.consider.random.choice")
    def test_skew_up(self, mock_choice) -> None:
        mock_choice.return_value = 1
        self.assertEqual(apply_skew(2, 1, sheet=None, max_index=4), 3)

    @patch("world.combat.consider.random.choice")
    def test_skew_down(self, mock_choice) -> None:
        mock_choice.return_value = -1
        self.assertEqual(apply_skew(2, 1, sheet=None, max_index=4), 1)

    @patch("world.combat.consider.random.choice")
    def test_clamp_at_max(self, mock_choice) -> None:
        mock_choice.return_value = 1
        self.assertEqual(apply_skew(4, 2, sheet=None, max_index=4), 4)

    @patch("world.combat.consider.random.choice")
    def test_clamp_at_zero(self, mock_choice) -> None:
        mock_choice.return_value = -1
        self.assertEqual(apply_skew(0, 2, sheet=None, max_index=4), 0)


class HealthBandTest(TestCase):
    """Health percentage maps to narrative prose."""

    def test_hale(self) -> None:
        self.assertEqual(health_band(100, 100), "hale and unwounded")
        self.assertEqual(health_band(75, 100), "hale and unwounded")

    def test_wounded(self) -> None:
        self.assertEqual(health_band(74, 100), "wounded but standing")
        self.assertEqual(health_band(50, 100), "wounded but standing")

    def test_bloodied(self) -> None:
        self.assertEqual(health_band(49, 100), "bloodied and flagging")
        self.assertEqual(health_band(25, 100), "bloodied and flagging")

    def test_verge_of_collapse(self) -> None:
        self.assertEqual(health_band(24, 100), "on the verge of collapse")
        self.assertEqual(health_band(1, 100), "on the verge of collapse")

    def test_zero_max_health(self) -> None:
        self.assertEqual(health_band(0, 0), "on the verge of collapse")


class EnhancementDetectionTest(TestCase):
    """_has_engaged_assessment_role follows the reveals_weakness pattern."""

    def test_no_role_returns_false(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import _has_engaged_assessment_role

        sheet = CharacterSheetFactory()
        self.assertFalse(_has_engaged_assessment_role(sheet))

    def test_engaged_role_with_flag_returns_true(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import _has_engaged_assessment_role
        from world.covenants.factories import (
            CharacterCovenantRoleFactory,
            CovenantRoleFactory,
        )

        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory(enhances_assessment=True)
        CharacterCovenantRoleFactory(
            character_sheet=sheet,
            covenant_role=role,
            engaged=True,
        )
        self.assertTrue(_has_engaged_assessment_role(sheet))

    def test_disengaged_role_returns_false(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.consider import _has_engaged_assessment_role
        from world.covenants.factories import (
            CharacterCovenantRoleFactory,
            CovenantRoleFactory,
        )

        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory(enhances_assessment=True)
        CharacterCovenantRoleFactory(
            character_sheet=sheet,
            covenant_role=role,
            engaged=False,
        )
        self.assertFalse(_has_engaged_assessment_role(sheet))


class ConsiderOpponentServiceTest(TestCase):
    """consider_opponent runs the check, caches the reading, returns prose."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.classes.factories import CharacterClassLevelFactory
        from world.combat.constants import (
            OpponentTier,
            ParticipantStatus,
        )
        from world.combat.factories import (
            CombatEncounterFactory,
            CombatOpponentFactory,
            CombatParticipantFactory,
            seed_scaling_defaults,
        )

        seed_scaling_defaults()
        cls.encounter = CombatEncounterFactory()
        cls.participant = CombatParticipantFactory(
            encounter=cls.encounter,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterClassLevelFactory(
            character=cls.participant.character_sheet,
            level=10,
            is_primary=True,
        )
        cls.opponent = CombatOpponentFactory(
            encounter=cls.encounter,
            tier=OpponentTier.MOOK,
            level=10,
        )

    def test_returns_a_reading_with_prose(self) -> None:
        from world.combat.consider import consider_opponent
        from world.combat.models import ConsiderReading

        reading = consider_opponent(self.participant, self.opponent)
        self.assertIsInstance(reading, ConsiderReading)
        self.assertTrue(reading.prose)
        self.assertFalse(reading.is_enhanced)

    def test_caches_reading_no_reroll(self) -> None:
        from world.combat.consider import consider_opponent

        first = consider_opponent(self.participant, self.opponent)
        second = consider_opponent(self.participant, self.opponent)
        self.assertEqual(first.pk, second.pk)

    def test_reading_stores_success_level(self) -> None:
        from world.combat.consider import consider_opponent

        reading = consider_opponent(self.participant, self.opponent)
        self.assertIsNotNone(reading.success_level)

    def test_enhanced_reading_is_flagged(self) -> None:
        from world.combat.consider import consider_opponent
        from world.covenants.factories import (
            CharacterCovenantRoleFactory,
            CovenantRoleFactory,
        )

        role = CovenantRoleFactory(enhances_assessment=True)
        CharacterCovenantRoleFactory(
            character_sheet=self.participant.character_sheet,
            covenant_role=role,
            engaged=True,
        )
        reading = consider_opponent(self.participant, self.opponent)
        self.assertTrue(reading.is_enhanced)

    def test_consider_picks_up_check_modifiers(self) -> None:
        """consider_opponent routes through collect_check_modifiers (#2742).

        Verifies the modifier aggregator is called by patching it and
        confirming the patched value reaches perform_check.
        """
        from unittest.mock import patch

        from world.checks.services import ModifierBreakdown, ModifierContribution
        from world.combat.consider import consider_opponent

        # Patch collect_check_modifiers to return a known breakdown.
        fake_contribution = ModifierContribution(
            source_kind="character",
            source_label="Test modifier",
            value=-42,
        )
        fake_breakdown = ModifierBreakdown(contributions=[fake_contribution])

        # Patch perform_check with a fixed result: only the arguments it was called with matter.
        fake_result = make_check_result(0)

        with (
            patch(
                "world.checks.services.collect_check_modifiers",
                return_value=fake_breakdown,
            ) as mock_collect,
            patch(
                "world.checks.services.perform_check",
                return_value=fake_result,
            ) as mock_perform,
        ):
            consider_opponent(self.participant, self.opponent)

            # collect_check_modifiers was called with the sheet.
            mock_collect.assert_called_once()
            call_args = mock_collect.call_args
            self.assertEqual(call_args.args[0], self.participant.character_sheet)

            # perform_check received extra_modifiers=-42 (the breakdown total).
            mock_perform.assert_called_once()
            perform_kwargs = mock_perform.call_args.kwargs
            self.assertEqual(perform_kwargs["extra_modifiers"], -42)


class EnsureConsiderCheckTypeTest(TestCase):
    """ensure_consider_check_type creates the CheckType + scoped ModifierTarget."""

    def test_creates_modifier_target_scoped_to_consider(self) -> None:
        from world.combat.consider import ensure_consider_check_type

        check_type = ensure_consider_check_type()
        # The reverse OneToOne accessor should resolve to a ModifierTarget
        # scoped to this CheckType.
        target = check_type.modifier_target
        self.assertIsNotNone(target)
        self.assertEqual(target.target_check_type, check_type)
        self.assertTrue(target.is_active)

    def test_modifier_target_is_idempotent(self) -> None:
        from world.combat.consider import ensure_consider_check_type
        from world.mechanics.models import ModifierTarget

        # Call twice — should not create a duplicate.
        ensure_consider_check_type()
        ensure_consider_check_type()
        count = ModifierTarget.objects.filter(
            target_check_type__name="Consider",
        ).count()
        self.assertEqual(count, 1)

    def test_creates_bias_direction_modifier_target(self) -> None:
        """ensure_consider_check_type also creates the bias-direction target."""
        from world.combat.consider import ensure_consider_check_type
        from world.mechanics.models import ModifierTarget

        ensure_consider_check_type()
        target = ModifierTarget.objects.get(name="consider_bias_direction")
        self.assertTrue(target.is_active)
        self.assertEqual(target.category.name, "check")

    def test_bias_direction_target_is_idempotent(self) -> None:
        """Calling ensure_consider_check_type twice does not duplicate the bias target."""
        from world.combat.consider import ensure_consider_check_type
        from world.mechanics.models import ModifierTarget

        ensure_consider_check_type()
        ensure_consider_check_type()
        count = ModifierTarget.objects.filter(name="consider_bias_direction").count()
        self.assertEqual(count, 1)


class ConsiderEndpointTest(TestCase):
    """GET /api/combat/encounters/<pk>/consider/<opp_pk>/ returns prose only."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import (
            AccountFactory,
            CharacterFactory,
        )
        from world.character_sheets.factories import CharacterSheetFactory
        from world.classes.factories import CharacterClassLevelFactory
        from world.combat.constants import (
            OpponentTier,
            ParticipantStatus,
        )
        from world.combat.factories import (
            CombatEncounterFactory,
            CombatOpponentFactory,
            CombatParticipantFactory,
            seed_scaling_defaults,
        )
        from world.roster.factories import RosterTenureFactory
        from world.scenes.factories import SceneFactory, SceneParticipationFactory

        seed_scaling_defaults()
        cls.player_account = AccountFactory(username="considerer")
        cls.player_character = CharacterFactory(db_key="considerer_char")
        cls.player_sheet = CharacterSheetFactory(character=cls.player_character)
        cls.tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.player_character,
            player_data__account=cls.player_account,
        )
        cls.scene = SceneFactory()
        SceneParticipationFactory(
            scene=cls.scene,
            account=cls.player_account,
            is_gm=True,
        )
        cls.encounter = CombatEncounterFactory(scene=cls.scene)
        cls.participant = CombatParticipantFactory(
            encounter=cls.encounter,
            character_sheet=cls.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterClassLevelFactory(
            character=cls.player_sheet,
            level=10,
            is_primary=True,
        )
        cls.opponent = CombatOpponentFactory(
            encounter=cls.encounter,
            tier=OpponentTier.MOOK,
            level=10,
        )

    def test_endpoint_returns_prose(self) -> None:
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=self.player_account)
        client.credentials(HTTP_X_CHARACTER_ID=str(self.player_character.pk))
        url = f"/api/combat/{self.encounter.pk}/consider/{self.opponent.pk}/"
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("prose", response.data)
        self.assertTrue(response.data["prose"])
        self.assertIn("assessed_at", response.data)
        self.assertIn("is_cached", response.data)

    def test_endpoint_never_exposes_mechanics(self) -> None:
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=self.player_account)
        client.credentials(HTTP_X_CHARACTER_ID=str(self.player_character.pk))
        url = f"/api/combat/{self.encounter.pk}/consider/{self.opponent.pk}/"
        response = client.get(url)
        self.assertNotIn("success_level", response.data)
        self.assertNotIn("true_band_index", response.data)
        self.assertNotIn("reported_band_index", response.data)

    def test_second_call_returns_cached(self) -> None:
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=self.player_account)
        client.credentials(HTTP_X_CHARACTER_ID=str(self.player_character.pk))
        url = f"/api/combat/{self.encounter.pk}/consider/{self.opponent.pk}/"
        first = client.get(url)
        second = client.get(url)
        self.assertFalse(first.data["is_cached"])
        self.assertTrue(second.data["is_cached"])
