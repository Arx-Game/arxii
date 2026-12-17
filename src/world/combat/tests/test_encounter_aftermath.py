"""Tests for encounter aftermath (#876): outcome fields, rules, completion seam."""

from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import TestCase, tag
from rest_framework import status as http_status
from rest_framework.test import APIClient

from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from flows.constants import EventName
from world.achievements.factories import (
    AchievementFactory,
    AchievementStatRequirementFactory,
    StatDefinitionFactory,
)
from world.achievements.models import CharacterAchievement, Discovery, StatDefinition
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.consequence_resolution import apply_resolution
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import make_check_result
from world.checks.types import CheckResult
from world.combat.achievement_counters import (
    STAT_KEY_ENCOUNTERS_FLED,
    STAT_KEY_ENCOUNTERS_LOST,
    STAT_KEY_ENCOUNTERS_WON,
)
from world.combat.constants import (
    ActionCategory,
    EncounterOutcome,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    ParticipantStatus,
    RiskLevel,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    EncounterAftermathRuleFactory,
    ThreatPoolFactory,
)
from world.combat.interaction_services import render_encounter_outcome_narration
from world.combat.models import CombatEncounter, CombatParticipant, CombatRoundAction
from world.combat.serializers import EncounterDetailSerializer, EncounterListSerializer
from world.combat.services import _classify_encounter_outcome, complete_encounter, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.magic.factories import (
    CharacterAnimaFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.mechanics.factories import CharacterEngagementFactory
from world.roster.factories import RosterTenureFactory, grant_test_tenure
from world.scenes.constants import InteractionMode, InteractionVisibility, PersonaType, RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction
from world.scenes.services import set_active_persona
from world.stories.constants import BeatPredicateType, BeatVisibility
from world.stories.factories import BeatCompletionFactory, BeatFactory
from world.traits.factories import CheckOutcomeFactory
from world.vitals.models import CharacterVitals


class EncounterOutcomeFieldTests(TestCase):
    def test_encounter_outcome_defaults_empty(self) -> None:
        encounter = CombatEncounterFactory()
        self.assertEqual(encounter.outcome, "")
        self.assertIsNone(encounter.completed_at)

    def test_serializers_declare_blank_allowing_outcome(self) -> None:
        # Declared explicitly so drf-spectacular emits the blank-inclusive type the
        # API actually serves before completion (#959). Guards the regression where
        # ModelSerializer inference dropped the empty string from the enum.
        for serializer_cls in (EncounterListSerializer, EncounterDetailSerializer):
            outcome_field = serializer_cls().fields["outcome"]
            self.assertTrue(outcome_field.allow_blank, serializer_cls.__name__)
            self.assertTrue(outcome_field.read_only, serializer_cls.__name__)


class EncounterAftermathRuleTests(TestCase):
    def test_unique_per_outcome_risk_cell(self) -> None:
        EncounterAftermathRuleFactory(outcome=EncounterOutcome.DEFEAT, risk_level=RiskLevel.LETHAL)
        with self.assertRaises(IntegrityError), transaction.atomic():
            EncounterAftermathRuleFactory(
                outcome=EncounterOutcome.DEFEAT, risk_level=RiskLevel.LETHAL
            )


class RenderEncounterOutcomeNarrationTests(TestCase):
    def test_victory_names_victors_and_defeated(self) -> None:
        narration = render_encounter_outcome_narration(
            outcome=EncounterOutcome.VICTORY,
            active_labels=["Alaric", "Bryn"],
            fled_labels=[],
            defeated_opponent_labels=["Gravewight"],
        )
        self.assertIn("victory", narration.lower())
        self.assertIn("Alaric and Bryn", narration)
        self.assertIn("Gravewight", narration)

    def test_one_victor_stands_and_several_stand(self) -> None:
        # Round 7: "Ysmay stand victorious." read wrong for one victor.
        alone = render_encounter_outcome_narration(
            outcome=EncounterOutcome.VICTORY,
            active_labels=["Ysmay"],
            fled_labels=[],
            defeated_opponent_labels=["Sergeant Mira"],
        )
        self.assertIn("Ysmay stands victorious.", alone)
        together = render_encounter_outcome_narration(
            outcome=EncounterOutcome.VICTORY,
            active_labels=["Alaric", "Bryn"],
            fled_labels=[],
            defeated_opponent_labels=[],
        )
        self.assertIn("Alaric and Bryn stand victorious.", together)

    def test_fled_outcome_names_the_scattered(self) -> None:
        narration = render_encounter_outcome_narration(
            outcome=EncounterOutcome.FLED,
            active_labels=[],
            fled_labels=["Alaric"],
            defeated_opponent_labels=[],
        )
        self.assertIn("Alaric", narration)
        self.assertIn("fled", narration.lower())

    def test_defeat_names_the_fallen(self) -> None:
        narration = render_encounter_outcome_narration(
            outcome=EncounterOutcome.DEFEAT,
            active_labels=["Alaric", "Bryn"],
            fled_labels=["Cael"],
            defeated_opponent_labels=[],
        )
        self.assertIn("Alaric and Bryn can fight no longer", narration)
        self.assertIn("Cael fled the field", narration)


class _CompletionSeamTestBase(TestCase):
    """Shared helpers for completion-seam tests (#876 Task 4)."""

    def _make_encounter(self, **overrides: object) -> CombatEncounter:
        defaults: dict[str, object] = {
            "scene": SceneFactory(),
            "status": RoundStatus.BETWEEN_ROUNDS,
        }
        defaults.update(overrides)
        return CombatEncounterFactory(**defaults)

    def _add_pc(
        self,
        encounter: CombatEncounter,
        status: str = ParticipantStatus.ACTIVE,
    ) -> CombatParticipant:
        sheet = CharacterSheetFactory()
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        return CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            status=status,
        )

    def _outcome_interaction_qs(self, encounter: CombatEncounter):
        """The room-wide ceremonial OUTCOME line only (#3551 added private,

        PERCEIVED_ONLY per-participant aftermath-digest OUTCOME interactions
        alongside it, so this narrows back to the one every pre-#3551 test expects).
        """
        return Interaction.objects.filter(
            scene=encounter.scene,
            mode=InteractionMode.OUTCOME,
            visibility=InteractionVisibility.DEFAULT,
        )


class ClassifyEncounterOutcomeTests(_CompletionSeamTestBase):
    """Tests for _classify_encounter_outcome (#876 spec §1)."""

    def test_no_active_opponents_is_victory(self) -> None:
        encounter = self._make_encounter()
        CombatOpponentFactory(encounter=encounter, status=OpponentStatus.DEFEATED)
        self._add_pc(encounter)
        self.assertEqual(_classify_encounter_outcome(encounter), EncounterOutcome.VICTORY)

    def test_no_active_pcs_with_fled_is_fled(self) -> None:
        encounter = self._make_encounter()
        CombatOpponentFactory(encounter=encounter)
        self._add_pc(encounter, status=ParticipantStatus.FLED)
        self.assertEqual(_classify_encounter_outcome(encounter), EncounterOutcome.FLED)

    def test_downed_active_pc_is_defeat(self) -> None:
        """An ACTIVE-status PC who cannot act (KO'd) leaves the encounter DEFEAT."""
        from world.conditions.constants import FoundationalCapability
        from world.conditions.factories import (
            CapabilityTypeFactory,
            ConditionCapabilityEffectFactory,
            UnconsciousConditionFactory,
        )
        from world.conditions.services import apply_condition

        encounter = self._make_encounter()
        CombatOpponentFactory(encounter=encounter)
        participant = self._add_pc(encounter)
        awareness = CapabilityTypeFactory(
            name=FoundationalCapability.AWARENESS, innate_level_tenths=10
        )
        condition = UnconsciousConditionFactory()
        ConditionCapabilityEffectFactory(
            condition=condition, capability=awareness, level_tenths=-100
        )
        apply_condition(target=participant.character_sheet.character, condition=condition)
        self.assertEqual(_classify_encounter_outcome(encounter), EncounterOutcome.DEFEAT)

    def test_all_removed_no_fled_is_defeat(self) -> None:
        encounter = self._make_encounter()
        CombatOpponentFactory(encounter=encounter)
        self._add_pc(encounter, status=ParticipantStatus.REMOVED)
        self.assertEqual(_classify_encounter_outcome(encounter), EncounterOutcome.DEFEAT)


class CompleteEncounterTests(_CompletionSeamTestBase):
    """Tests for the complete_encounter seam (#876 spec §2-§7)."""

    def _seed_rule_with_pool(
        self,
        outcome: EncounterOutcome,
        risk_level: str,
        success_level: int = -1,
    ) -> tuple:
        """Seed an aftermath rule cell whose pool has one consequence at a tier."""
        tier = CheckOutcomeFactory(
            name=f"AftermathTier{outcome}{success_level}", success_level=success_level
        )
        consequence = ConsequenceFactory(outcome_tier=tier, character_loss=False)
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        rule = EncounterAftermathRuleFactory(
            outcome=outcome,
            risk_level=risk_level,
            consequence_pool=pool,
        )
        return rule, pool, consequence, tier

    def test_sets_fields_and_creates_outcome_interaction(self) -> None:
        encounter = self._make_encounter()
        participant = self._add_pc(encounter)
        CombatOpponentFactory(
            encounter=encounter, status=OpponentStatus.DEFEATED, name="Gravewight"
        )

        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        encounter.refresh_from_db()
        self.assertEqual(encounter.status, RoundStatus.COMPLETED)
        self.assertEqual(encounter.outcome, EncounterOutcome.VICTORY)
        self.assertIsNotNone(encounter.completed_at)

        interaction = self._outcome_interaction_qs(encounter).get()
        self.assertIn(participant.character_sheet.character.key, interaction.content)
        self.assertIn("Gravewight", interaction.content)

    def test_double_completion_raises(self) -> None:
        encounter = self._make_encounter()
        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)
        with self.assertRaises(ValueError):
            complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

    def test_abandoned_skips_aftermath_and_counters_but_narrates(self) -> None:
        encounter = self._make_encounter()
        self._add_pc(encounter)
        self._seed_rule_with_pool(EncounterOutcome.ABANDONED, encounter.risk_level)

        complete_encounter(encounter, outcome=EncounterOutcome.ABANDONED)

        self.assertEqual(ConsequenceOutcome.objects.count(), 0)
        self.assertFalse(
            StatDefinition.objects.filter(
                key__in=[
                    STAT_KEY_ENCOUNTERS_WON,
                    STAT_KEY_ENCOUNTERS_LOST,
                    STAT_KEY_ENCOUNTERS_FLED,
                ]
            ).exists()
        )
        self.assertTrue(self._outcome_interaction_qs(encounter).exists())

    def test_aftermath_rule_applies_per_active_participant_on_defeat(self) -> None:
        encounter = self._make_encounter()
        pc_one = self._add_pc(encounter)
        pc_two = self._add_pc(encounter)
        self._add_pc(encounter, status=ParticipantStatus.FLED)
        rule, pool, consequence, tier = self._seed_rule_with_pool(
            EncounterOutcome.DEFEAT, encounter.risk_level
        )

        forced = CheckResult(
            check_type=rule.check_type,
            outcome=tier,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        with patch(
            "world.checks.consequence_resolution.perform_check",
            return_value=forced,
        ):
            complete_encounter(encounter, outcome=EncounterOutcome.DEFEAT)

        outcomes = list(ConsequenceOutcome.objects.all())
        self.assertEqual(len(outcomes), 2)
        interaction = self._outcome_interaction_qs(encounter).get()
        for outcome_row in outcomes:
            # The roll rides the fighter's own digest row, not the room's closing line.
            self.assertNotEqual(outcome_row.combat_interaction, interaction)
            self.assertTrue(outcome_row.combat_interaction.content.startswith("Aftermath:"))
            # The aftermath (and flee) writer reads the round the fight ended on (#4884).
            self.assertEqual(outcome_row.combat_round, encounter.round_number)
            self.assertEqual(outcome_row.pool, pool)
            self.assertEqual(outcome_row.selected_consequence, consequence)
        self.assertEqual(
            {o.character for o in outcomes},
            {pc_one.character_sheet, pc_two.character_sheet},
        )

    def test_null_pool_rule_cell_records_nothing(self) -> None:
        encounter = self._make_encounter()
        self._add_pc(encounter)
        EncounterAftermathRuleFactory(
            outcome=EncounterOutcome.DEFEAT,
            risk_level=encounter.risk_level,
            consequence_pool=None,
        )

        complete_encounter(encounter, outcome=EncounterOutcome.DEFEAT)

        self.assertEqual(ConsequenceOutcome.objects.count(), 0)

    def test_opponent_aftermath_pool_fires_on_victory(self) -> None:
        encounter = self._make_encounter()
        self._add_pc(encounter)
        pool = ConsequencePoolFactory()
        opponent = CombatOpponentFactory(
            encounter=encounter,
            status=OpponentStatus.DEFEATED,
            aftermath_pool=pool,
        )

        # Capture at call time: cleanup deletes the ephemeral NPC ObjectDB
        # afterwards, which nulls the instance's pk in place. The expected pk is
        # read up front for the same reason: ``delete_ephemeral_npc`` also nulls
        # the identity-map-shared ``opponent.objectdb`` (#4091 fix round 2).
        expected_objectdb_pk = opponent.objectdb_id
        self.assertIsNotNone(expected_objectdb_pk)
        captured: dict[str, object] = {}

        def _capture(*, pool: object, context: object) -> list:
            captured["pool"] = pool
            captured["character_pk"] = context.character.pk
            captured["scene"] = context.scene
            return []

        with patch(
            "world.checks.consequence_resolution.apply_pool_deterministically",
            side_effect=_capture,
        ) as mock_apply:
            complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        mock_apply.assert_called_once()
        self.assertEqual(captured["pool"], pool)
        self.assertEqual(captured["character_pk"], expected_objectdb_pk)
        self.assertEqual(captured["scene"], encounter.scene)
        # The pool fired against the live NPC before cleanup deleted it.
        self.assertIsNone(opponent.objectdb_id)

    def test_opponent_aftermath_pool_skipped_on_defeat(self) -> None:
        encounter = self._make_encounter()
        self._add_pc(encounter)
        pool = ConsequencePoolFactory()
        CombatOpponentFactory(
            encounter=encounter,
            status=OpponentStatus.DEFEATED,
            aftermath_pool=pool,
        )

        with patch(
            "world.checks.consequence_resolution.apply_pool_deterministically"
        ) as mock_apply:
            complete_encounter(encounter, outcome=EncounterOutcome.DEFEAT)

        mock_apply.assert_not_called()

    def test_counters_increment_won_and_fled_on_victory(self) -> None:
        encounter = self._make_encounter()
        active = self._add_pc(encounter)
        fled = self._add_pc(encounter, status=ParticipantStatus.FLED)

        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        won_def = StatDefinition.objects.get(key=STAT_KEY_ENCOUNTERS_WON)
        self.assertEqual(active.character_sheet.stats.get(won_def), 1)
        fled_def = StatDefinition.objects.get(key=STAT_KEY_ENCOUNTERS_FLED)
        self.assertEqual(fled.character_sheet.stats.get(fled_def), 1)
        self.assertFalse(StatDefinition.objects.filter(key=STAT_KEY_ENCOUNTERS_LOST).exists())

    def test_counters_increment_lost_on_defeat(self) -> None:
        encounter = self._make_encounter()
        active = self._add_pc(encounter)

        complete_encounter(encounter, outcome=EncounterOutcome.DEFEAT)

        lost_def = StatDefinition.objects.get(key=STAT_KEY_ENCOUNTERS_LOST)
        self.assertEqual(active.character_sheet.stats.get(lost_def), 1)
        self.assertFalse(StatDefinition.objects.filter(key=STAT_KEY_ENCOUNTERS_WON).exists())

    def test_duel_credits_only_winner_with_win_and_loser_with_loss(self) -> None:
        """On a DUEL VICTORY both PCs are ACTIVE; only ``duel_winner`` is credited
        a win and the other duelist a loss — not both a win (#1182)."""
        encounter = self._make_encounter(encounter_type=EncounterType.DUEL)
        winner = self._add_pc(encounter)
        loser = self._add_pc(encounter)
        encounter.duel_winner = winner.character_sheet
        encounter.save(update_fields=["duel_winner"])

        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        won_def = StatDefinition.objects.get(key=STAT_KEY_ENCOUNTERS_WON)
        lost_def = StatDefinition.objects.get(key=STAT_KEY_ENCOUNTERS_LOST)
        self.assertEqual(winner.character_sheet.stats.get(won_def), 1)
        self.assertEqual(loser.character_sheet.stats.get(won_def), 0)
        self.assertEqual(loser.character_sheet.stats.get(lost_def), 1)
        self.assertEqual(winner.character_sheet.stats.get(lost_def), 0)

    def test_duel_without_winner_credits_neither(self) -> None:
        """An abandoned/mutual-stop duel (no ``duel_winner``) credits no win or
        loss even if a VICTORY outcome is recorded (#1182)."""
        encounter = self._make_encounter(encounter_type=EncounterType.DUEL)
        self._add_pc(encounter)
        self._add_pc(encounter)

        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        self.assertFalse(StatDefinition.objects.filter(key=STAT_KEY_ENCOUNTERS_WON).exists())
        self.assertFalse(StatDefinition.objects.filter(key=STAT_KEY_ENCOUNTERS_LOST).exists())

    def test_emits_encounter_completed(self) -> None:
        encounter = self._make_encounter()
        self._add_pc(encounter)

        with patch("world.combat.services.emit_event") as mock_emit:
            complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        mock_emit.assert_called_once()
        event_name, payload = mock_emit.call_args.args
        self.assertEqual(event_name, EventName.ENCOUNTER_COMPLETED)
        self.assertEqual(payload.encounter, encounter)
        self.assertEqual(payload.outcome, EncounterOutcome.VICTORY.value)
        self.assertEqual(payload.scene, encounter.scene)
        self.assertEqual(payload.room, encounter.room)
        self.assertEqual(mock_emit.call_args.kwargs["location"], encounter.room)

    def test_no_room_skips_emit(self) -> None:
        encounter = self._make_encounter(room=None)
        self._add_pc(encounter)

        with patch("world.combat.services.emit_event") as mock_emit:
            complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        mock_emit.assert_not_called()

    @tag("regression")
    def test_aftermath_credits_the_face_the_fighter_wears(self) -> None:
        """Regression for #5403. A deed out of the aftermath belongs to the mask."""
        encounter = self._make_encounter()
        participant = self._add_pc(encounter)
        mask = PersonaFactory(
            character_sheet=participant.character_sheet, persona_type=PersonaType.TEMPORARY
        )
        set_active_persona(participant.character_sheet, mask)
        self._seed_rule_with_pool(EncounterOutcome.VICTORY, encounter.risk_level)

        with patch(
            "world.checks.consequence_resolution.apply_resolution", wraps=apply_resolution
        ) as applied:
            complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        credited = [
            call.args[1].participants
            for call in applied.call_args_list
            if call.args[1].participants
        ]
        self.assertEqual(credited, [[mask]])


class CompletionCounterGroupAchievementTests(_CompletionSeamTestBase):
    """#3075: completion counters batch the achievement grant per outcome bucket.

    A party win is a genuinely simultaneous moment for everyone who stayed and
    won -- a first-ever threshold achievement should share one Discovery
    across the whole winning bucket, not go solely to whichever participant
    ``_increment_completion_counters`` happened to process first. A party
    member who fled instead is a different bucket entirely and must not be
    swept into the winners' Discovery.
    """

    def test_mixed_won_fled_party_shares_discovery_among_winners_only(self) -> None:
        won_stat = StatDefinitionFactory(key=STAT_KEY_ENCOUNTERS_WON, name="Encounters Won")
        achievement = AchievementFactory(name="First Victory", slug="first-victory")
        AchievementStatRequirementFactory(achievement=achievement, stat=won_stat, threshold=1)

        encounter = self._make_encounter()
        winner_one = self._add_pc(encounter)
        winner_two = self._add_pc(encounter)
        fled = self._add_pc(encounter, status=ParticipantStatus.FLED)
        tenure_one = grant_test_tenure(winner_one.character_sheet)
        tenure_two = grant_test_tenure(winner_two.character_sheet)
        grant_test_tenure(fled.character_sheet)

        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)

        discovery = Discovery.objects.get(achievement=achievement)
        # BOTH winners are credited, as a set (#3319). Which of them lands in the
        # primary ``discovered_by_tenure`` FK and which in ``shared_with_tenures``
        # is arbitrary bookkeeping the FK has to point somewhere -- #3063 ruled it
        # invisible to players, and the serializer reads the two identically. This
        # test asserted a specific winner in that slot and so went red whenever
        # Postgres handed the participants back in a different order; the credit is
        # the invariant, the slot is not.
        credited = {
            discovery.discovered_by_tenure_id,
            *discovery.shared_with_tenures.values_list("pk", flat=True),
        }
        self.assertEqual(credited, {tenure_one.pk, tenure_two.pk})
        self.assertTrue(
            CharacterAchievement.objects.filter(
                character_sheet=winner_one.character_sheet, achievement=achievement
            ).exists()
        )
        self.assertTrue(
            CharacterAchievement.objects.filter(
                character_sheet=winner_two.character_sheet, achievement=achievement
            ).exists()
        )
        self.assertFalse(
            CharacterAchievement.objects.filter(
                character_sheet=fled.character_sheet, achievement=achievement
            ).exists()
        )


class ResolveRoundCompletionTests(TestCase):
    """resolve_round drives the completion seam end-to-end (#876)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()

    def test_resolve_round_records_victory(self) -> None:
        """Defeating the last opponent stamps VICTORY + completed_at via resolve_round."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=1,
            max_health=10,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="AftermathCompletionRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()

        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        result = resolve_round(encounter, offense_check_fn=mock_check_fn)

        self.assertTrue(result.encounter_completed)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, RoundStatus.COMPLETED)
        self.assertEqual(encounter.outcome, EncounterOutcome.VICTORY)
        self.assertIsNotNone(encounter.completed_at)


class EndEncounterApiTests(TestCase):
    """API tests for the GM end endpoint (#876 Task 5)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.gm_account = AccountFactory(username="aftermath_gm")
        cls.gm_character = CharacterFactory(db_key="aftermath_gmchar")
        cls.gm_sheet = CharacterSheetFactory(character=cls.gm_character)
        cls.gm_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.gm_character,
            player_data__account=cls.gm_account,
        )

        cls.player_account = AccountFactory(username="aftermath_player")
        cls.player_character = CharacterFactory(db_key="aftermath_playerchar")
        cls.player_sheet = CharacterSheetFactory(character=cls.player_character)
        cls.player_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.player_character,
            player_data__account=cls.player_account,
        )

        cls.scene = SceneFactory()
        SceneParticipationFactory(
            scene=cls.scene,
            account=cls.gm_account,
            is_gm=True,
        )

    def setUp(self) -> None:
        # Fresh encounter per test so completed_at state doesn't bleed across tests.
        self.encounter = CombatEncounterFactory(scene=self.scene)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )

    def test_gm_end_returns_200_with_abandoned_outcome(self) -> None:
        """GM POST /api/combat/{id}/end/ → 200; response has status=completed, outcome=abandoned."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(f"/api/combat/{self.encounter.pk}/end/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertEqual(response.data["status"], RoundStatus.COMPLETED)
        self.assertEqual(response.data["outcome"], EncounterOutcome.ABANDONED)
        self.encounter.refresh_from_db()
        self.assertIsNotNone(self.encounter.completed_at)

    def test_non_gm_participant_end_returns_403(self) -> None:
        """Non-GM participant POST → 403."""
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(f"/api/combat/{self.encounter.pk}/end/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_gm_end_already_completed_returns_400(self) -> None:
        """GM POST on already-COMPLETED encounter → 400 with detail message."""
        complete_encounter(self.encounter, outcome=EncounterOutcome.VICTORY)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(f"/api/combat/{self.encounter.pk}/end/")
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "Encounter is already completed.")

    def test_detail_response_includes_outcome_and_completed_at(self) -> None:
        """Detail GET response includes outcome and completed_at keys."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertIn("outcome", response.data)
        self.assertIn("completed_at", response.data)

    def test_list_response_items_include_outcome_and_completed_at(self) -> None:
        """List GET items include outcome and completed_at keys."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.get("/api/combat/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        results = response.data["results"]
        self.assertTrue(len(results) > 0)
        item = results[0]
        self.assertIn("outcome", item)
        self.assertIn("completed_at", item)


class AftermathSerializerTests(_CompletionSeamTestBase):
    """Tests for ParticipantSerializer.aftermath (#3551 Task 2)."""

    def setUp(self) -> None:
        self.owner_account = AccountFactory(username="aftermath_ser_owner")
        self.owner_character = CharacterFactory(db_key="aftermath_ser_owner_char")
        self.owner_sheet = CharacterSheetFactory(character=self.owner_character)
        RosterTenureFactory(
            roster_entry__character_sheet__character=self.owner_character,
            player_data__account=self.owner_account,
        )
        CharacterVitals.objects.create(character_sheet=self.owner_sheet, health=100, max_health=100)

        self.other_account = AccountFactory(username="aftermath_ser_other")
        self.other_character = CharacterFactory(db_key="aftermath_ser_other_char")
        self.other_sheet = CharacterSheetFactory(character=self.other_character)
        RosterTenureFactory(
            roster_entry__character_sheet__character=self.other_character,
            player_data__account=self.other_account,
        )
        CharacterVitals.objects.create(character_sheet=self.other_sheet, health=100, max_health=100)

        self.staff_account = AccountFactory(username="aftermath_ser_staff", is_staff=True)

        self.encounter = self._make_encounter()
        self.owner_participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.owner_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        self.other_participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.other_sheet,
            status=ParticipantStatus.ACTIVE,
        )

    def _get_detail(self, account: object) -> dict:
        client = APIClient()
        client.force_authenticate(user=account)
        response = client.get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        return response.data

    def test_live_encounter_aftermath_is_none_for_every_participant(self) -> None:
        """A non-COMPLETED encounter never exposes an aftermath dict."""
        data = self._get_detail(self.owner_account)
        self.assertEqual(len(data["participants"]), 2)
        for row in data["participants"]:
            self.assertIsNone(row["aftermath"])

    def test_completed_without_completed_at_is_none_for_owner(self) -> None:
        """A pre-#876 legacy row (COMPLETED but completed_at still null) never builds

        a digest: aftermath_window() raises ValueError on a null completed_at, so
        the completed_at guard must short-circuit before build_aftermath_digest is
        called, or the detail endpoint would 500 (#3551 fix).
        """
        legacy_encounter = self._make_encounter(status=RoundStatus.COMPLETED)
        legacy_participant = CombatParticipantFactory(
            encounter=legacy_encounter,
            character_sheet=self.owner_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        self.assertIsNone(legacy_encounter.completed_at)

        client = APIClient()
        client.force_authenticate(user=self.owner_account)
        response = client.get(f"/api/combat/{legacy_encounter.pk}/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)

        owner_row = next(
            row for row in response.data["participants"] if row["id"] == legacy_participant.pk
        )
        self.assertIsNone(owner_row["aftermath"])

    def test_completed_owner_row_has_digest_other_row_is_none(self) -> None:
        """Owner sees their own aftermath dict; another player's row is None for them."""
        tier = CheckOutcomeFactory(name="AftermathSerializerTier", success_level=-1)
        consequence = ConsequenceFactory(outcome_tier=tier, character_loss=False)
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        rule = EncounterAftermathRuleFactory(
            outcome=EncounterOutcome.DEFEAT,
            risk_level=self.encounter.risk_level,
            consequence_pool=pool,
        )
        forced = CheckResult(
            check_type=rule.check_type,
            outcome=tier,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        with patch(
            "world.checks.consequence_resolution.perform_check",
            return_value=forced,
        ):
            complete_encounter(self.encounter, outcome=EncounterOutcome.DEFEAT)

        data = self._get_detail(self.owner_account)
        rows = {row["id"]: row for row in data["participants"]}

        owner_row = rows[self.owner_participant.pk]
        aftermath = owner_row["aftermath"]
        self.assertIsNotNone(aftermath)
        self.assertIn("outcome", aftermath)
        self.assertIn("conditions", aftermath)
        self.assertIn("legend", aftermath)
        self.assertIn("peril_round_active", aftermath)
        self.assertIsNotNone(aftermath["consequence"])

        other_row = rows[self.other_participant.pk]
        self.assertIsNone(other_row["aftermath"])

    def test_secret_beat_hidden_from_owner_visible_to_staff(self) -> None:
        """A SECRET beat's completion is withheld from the owning player but shown to staff."""
        beat = BeatFactory(
            predicate_type=BeatPredicateType.OUTCOME_TIER, visibility=BeatVisibility.SECRET
        )
        self.encounter.story_beat = beat
        self.encounter.save(update_fields=["story_beat"])

        complete_encounter(self.encounter, outcome=EncounterOutcome.VICTORY)
        self.encounter.refresh_from_db()

        BeatCompletionFactory(
            beat=beat,
            character_sheet=self.owner_sheet,
            outcome_tier=CheckOutcomeFactory(),
        )

        owner_data = self._get_detail(self.owner_account)
        owner_row = next(
            row for row in owner_data["participants"] if row["id"] == self.owner_participant.pk
        )
        self.assertIsNone(owner_row["aftermath"]["beat"])

        staff_data = self._get_detail(self.staff_account)
        staff_row = next(
            row for row in staff_data["participants"] if row["id"] == self.owner_participant.pk
        )
        self.assertIsNotNone(staff_row["aftermath"]["beat"])
        self.assertIn("outcome", staff_row["aftermath"]["beat"])
        self.assertIn("resolution_text", staff_row["aftermath"]["beat"])

    def test_fled_participant_on_completed_encounter_gets_digest_for_owner(self) -> None:
        """A FLED participant's row (and its aftermath) reaches its owner through the

        real endpoint once the encounter is COMPLETED (#3551 minor 3): the live
        prefetch stays ACTIVE-only, but a finished fight also lists FLED rows, since
        deliver_aftermath_digests already sends that participant a digest.
        """
        self.owner_participant.status = ParticipantStatus.FLED
        self.owner_participant.save(update_fields=["status"])

        complete_encounter(self.encounter, outcome=EncounterOutcome.FLED)

        data = self._get_detail(self.owner_account)
        rows = {row["id"]: row for row in data["participants"]}

        self.assertIn(self.owner_participant.pk, rows)
        owner_row = rows[self.owner_participant.pk]
        self.assertEqual(owner_row["status"], ParticipantStatus.FLED)
        self.assertIsNotNone(owner_row["aftermath"])
