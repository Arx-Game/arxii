"""Tests for CombatEncounterViewSet."""

from django.test import TestCase, tag
from rest_framework import status as http_status
from rest_framework.test import APIClient

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import (
    ActionCategory,
    DuelChallengeStatus,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    RiskLevel,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ComboDefinitionFactory,
    ComboLearningFactory,
    ComboSlotFactory,
    EscalationCurveFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
    seed_scaling_defaults,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatRoundAction,
    DuelChallenge,
)
from world.combat.scaling import compute_opponent_stat_block
from world.combat.test_helpers import make_fight, seed_damage_levels
from world.conditions.models import ConditionInstance
from world.covenants.constants import RoleArchetype
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.mechanics.factories import CharacterEngagementFactory
from world.roster.factories import RosterTenureFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.factories import CheckOutcomeFactory
from world.vitals.models import CharacterVitals


class CombatEncounterViewSetTestBase(TestCase):
    """Shared setup for view tests."""

    @classmethod
    def setUpTestData(cls) -> None:
        # GM account and character
        cls.gm_account = AccountFactory(username="testgm")
        cls.gm_character = CharacterFactory(db_key="gmchar")
        cls.gm_sheet = CharacterSheetFactory(character=cls.gm_character)
        cls.gm_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.gm_character,
            player_data__account=cls.gm_account,
        )

        # Player account and character
        cls.player_account = AccountFactory(username="testplayer")
        cls.player_character = CharacterFactory(db_key="playerchar")
        cls.player_sheet = CharacterSheetFactory(
            character=cls.player_character,
        )
        cls.player_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.player_character,
            player_data__account=cls.player_account,
        )

        # Scene with GM participation
        cls.scene = SceneFactory()
        SceneParticipationFactory(
            scene=cls.scene,
            account=cls.gm_account,
            is_gm=True,
        )

        # Encounter linked to scene
        cls.encounter = CombatEncounterFactory(scene=cls.scene)

        # Player is a participant
        cls.participant = CombatParticipantFactory(
            encounter=cls.encounter,
            character_sheet=cls.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )


class ListRetrieveTest(CombatEncounterViewSetTestBase):
    """Tests for list and retrieve permissions."""

    def test_list_requires_auth(self) -> None:
        client = APIClient()
        response = client.get("/api/combat/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_list_authenticated(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.get("/api/combat/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)

    def test_retrieve_authenticated(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.encounter.pk)

    def test_retrieve_unauthenticated(self) -> None:
        client = APIClient()
        response = client.get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)


class GMLifecycleTest(CombatEncounterViewSetTestBase):
    """Tests for GM-only lifecycle actions.

    Creates a fresh encounter in setUp (not setUpTestData) so that CombatNPCs
    created during test methods don't contaminate the room's Evennia identity-map
    cache across tests (DbHolder is not deepcopyable, which breaks setUpTestData).
    """

    def setUp(self) -> None:
        # Fresh encounter per test to avoid CombatNPC identity-map contamination.
        self.encounter = CombatEncounterFactory(scene=self.scene)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )

    def test_begin_round_as_gm(self) -> None:
        """GM can begin a round when encounter is BETWEEN_ROUNDS."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        # Ensure encounter has at least one opponent (required by service)
        CombatOpponentFactory(encounter=self.encounter)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/begin_round/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.status, RoundStatus.DECLARING)
        self.assertEqual(self.encounter.round_number, 1)

    def test_begin_round_during_standoff_breaks_it(self) -> None:
        """A GM beginning the round while groups are OPEN breaks the standoff."""
        from world.standoffs.constants import StandoffGroupState
        from world.standoffs.factories import StandoffGroupFactory

        group = StandoffGroupFactory(encounter=self.encounter)
        CombatOpponentFactory(encounter=self.encounter)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(f"/api/combat/{self.encounter.pk}/begin_round/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        group.refresh_from_db()
        self.assertEqual(self.encounter.round_number, 1)
        self.assertEqual(group.state, StandoffGroupState.FIGHTING)
        self.assertIsNone(self.encounter.initiated_by_pc_side)

    def test_begin_round_on_a_standoff_already_broken_is_a_conflict(self) -> None:
        from unittest.mock import patch

        CombatOpponentFactory(encounter=self.encounter)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        with patch("world.combat.views.begin_round_or_break_standoff", return_value=False):
            response = client.post(f"/api/combat/{self.encounter.pk}/begin_round/")
        self.assertEqual(response.status_code, http_status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["detail"], "The standoff has already ended.")

    def test_begin_round_non_gm_denied(self) -> None:
        """Non-GM player cannot begin a round."""
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/begin_round/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_begin_round_unauthenticated(self) -> None:
        client = APIClient()
        response = client.post(
            f"/api/combat/{self.encounter.pk}/begin_round/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_add_opponent_as_gm(self) -> None:
        """GM can add an opponent."""
        pool = ThreatPoolFactory()
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/add_opponent/",
            {
                "name": "Goblin",
                "tier": "mook",
                "max_health": 30,
                "threat_pool_id": pool.pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertEqual(
            self.encounter.opponents.count(),
            1,
        )

    def test_add_opponent_with_the_dialogs_blank_description(self) -> None:
        """The web dialog sends description "" when none was typed; that is not an error."""
        seed_scaling_defaults()
        pool = ThreatPoolFactory()
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/add_opponent/",
            {"name": "Goblin", "tier": "mook", "threat_pool_id": pool.pk, "description": ""},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK, response.data)

    def test_add_opponent_named_npc_needs_the_story_to_use_them(self) -> None:
        """#4373: a GM is refused a persona the story does not use; staff are not."""
        from evennia_extensions.factories import AccountFactory
        from world.character_sheets.factories import CharacterSheetFactory

        seed_scaling_defaults()
        pool = ThreatPoolFactory()
        stranger = CharacterSheetFactory().primary_persona
        body = {"tier": "mook", "threat_pool_id": pool.pk, "persona_id": stranger.pk}
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        url = f"/api/combat/{self.encounter.pk}/add_opponent/"
        refused = client.post(url, body, format="json")
        self.assertEqual(refused.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertIn("not a named NPC this story uses", str(refused.data))
        client.force_authenticate(user=AccountFactory(username="named_npc_staff", is_staff=True))
        allowed = client.post(url, body, format="json")
        self.assertEqual(allowed.status_code, http_status.HTTP_200_OK, allowed.data)
        opponent = CombatOpponent.objects.get(encounter=self.encounter, persona=stranger)
        self.assertEqual(opponent.name, stranger.name)

    def test_add_opponent_omitted_soak_uses_scaled_default(self) -> None:
        """Omitting soak preserves auto-scaling instead of becoming an override."""
        seed_scaling_defaults()
        pool = ThreatPoolFactory()
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/add_opponent/",
            {"name": "Scaled Elite", "tier": OpponentTier.ELITE, "threat_pool_id": pool.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK, response.data)
        preview = compute_opponent_stat_block(OpponentTier.ELITE, self.encounter)
        opponent = CombatOpponent.objects.get(encounter=self.encounter)
        self.assertEqual(opponent.max_health, preview.max_health)
        self.assertEqual(opponent.soak_value, preview.soak_value)

    def test_add_opponent_explicit_soak_is_preserved(self) -> None:
        """An explicit soak the GM sets stays on the opponent in auto-scaling mode."""
        seed_scaling_defaults()
        pool = ThreatPoolFactory()
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/add_opponent/",
            {
                "name": "Soaked Elite",
                "tier": OpponentTier.ELITE,
                "threat_pool_id": pool.pk,
                "soak_value": 4,
            },
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK, response.data)
        preview = compute_opponent_stat_block(OpponentTier.ELITE, self.encounter)
        opponent = CombatOpponent.objects.get(encounter=self.encounter)
        self.assertEqual(opponent.max_health, preview.max_health)
        self.assertEqual(opponent.soak_value, 4)
        self.assertEqual(preview.soak_value, 0)

    def test_pause_as_gm(self) -> None:
        """GM can toggle pause."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/pause/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        self.assertTrue(self.encounter.is_paused)

    def test_settings_as_gm(self) -> None:
        """GM can change stakes/risk/pace/timer (#3383), risk up to their level's cap (#4599)."""
        from world.gm.constants import GMLevel
        from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps

        seed_default_gm_level_caps()
        GMProfileFactory(account=self.gm_account, level=GMLevel.EXPERIENCED)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"stakes_level": "world", "risk_level": "lethal"},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.stakes_level, "world")
        self.assertEqual(self.encounter.risk_level, "lethal")

    def test_settings_sets_escalation_curve(self) -> None:
        """GM sets the escalation curve through the settings seam (#3552)."""
        curve = EscalationCurveFactory()
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"escalation_curve": curve.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.escalation_curve_id, curve.pk)
        self.assertEqual(response.data["escalation_curve"], curve.pk)

    def test_settings_clears_escalation_curve(self) -> None:
        curve = EscalationCurveFactory()
        self.encounter.escalation_curve = curve
        self.encounter.save(update_fields=["escalation_curve"])
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"escalation_curve": None},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        self.assertIsNone(self.encounter.escalation_curve_id)

    def test_settings_partial_payload_only_updates_given_fields(self) -> None:
        """Omitted fields are left unchanged."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        original_risk = self.encounter.risk_level
        response = client.patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"stakes_level": "national"},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.stakes_level, "national")
        self.assertEqual(self.encounter.risk_level, original_risk)

    def test_settings_non_gm_denied(self) -> None:
        """Non-GM participant cannot change encounter settings."""
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"stakes_level": "world"},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_settings_invalid_choice_returns_400(self) -> None:
        """An invalid choice value is rejected."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"risk_level": "not_a_real_level"},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)

    def test_remove_participant_as_gm(self) -> None:
        """GM can remove a participant."""
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/remove_participant/",
            {"participant_id": self.participant.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.participant.refresh_from_db()
        self.assertEqual(
            self.participant.status,
            ParticipantStatus.REMOVED_BY_GM,
        )

    def test_remove_opponent_as_gm(self) -> None:
        """GM can remove an NPC opponent (#3382)."""
        opponent = CombatOpponentFactory(encounter=self.encounter)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/remove_opponent/",
            {"opponent_id": opponent.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        opponent.refresh_from_db()
        self.assertEqual(opponent.status, OpponentStatus.REMOVED)
        # The payload lists every status, as a fresh read does; the client filters (#4784).
        statuses = {row["id"]: row["status"] for row in response.data["opponents"]}
        self.assertEqual(statuses[opponent.pk], OpponentStatus.REMOVED)

    def test_remove_opponent_non_gm_denied(self) -> None:
        """Non-GM player cannot remove an opponent."""
        opponent = CombatOpponentFactory(encounter=self.encounter)
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/remove_opponent/",
            {"opponent_id": opponent.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_remove_opponent_wrong_encounter_404s(self) -> None:
        """An opponent belonging to a different encounter 404s."""
        other_encounter = CombatEncounterFactory(scene=self.scene)
        other_opponent = CombatOpponentFactory(encounter=other_encounter)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/remove_opponent/",
            {"opponent_id": other_opponent.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_404_NOT_FOUND)

    def test_resolve_round_returns_400_for_technique_missing_action_template(self) -> None:
        """resolve_round returns HTTP 400 with safe user_message when a declared
        technique has no action_template (ActionDispatchError, not ValueError).

        The @transaction.atomic on resolve_round rolls back the RESOLVING status
        write, so the encounter remains DECLARING after the 400 response.
        """
        # Encounter must be in DECLARING state with round_number set
        fight = make_fight(pcs=[self.player_sheet], opponents=0, scene=self.scene)
        declaring_encounter, participant = fight.encounter, fight.participant
        # Technique with no action_template — triggers TECHNIQUE_NOT_COMBAT_READY
        technique = TechniqueFactory(action_template=None)
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_action=technique,
        )

        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            f"/api/combat/{declaring_encounter.pk}/resolve_round/",
        )

        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        expected_message = ActionDispatchError(
            ActionDispatchError.TECHNIQUE_NOT_COMBAT_READY
        ).user_message
        self.assertEqual(response.data["detail"], expected_message)


class CreateEncounterTest(CombatEncounterViewSetTestBase):
    """Tests for POST /api/combat/ — the web GM start-encounter flow (#3067)."""

    def test_create_as_gm_defaults_room_from_scene_location(self) -> None:
        """room is unset in the payload; perform_create fills it from scene.location."""
        room = ObjectDBFactory()
        scene = SceneFactory(room=room)
        SceneParticipationFactory(scene=scene, account=self.gm_account, is_gm=True)
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post("/api/combat/", {"scene": scene.pk}, format="json")
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED)
        encounter = CombatEncounter.objects.get(pk=response.data["id"])
        self.assertEqual(encounter.room_id, room.pk)

    def test_create_as_gm_allowed(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post("/api/combat/", {"scene": self.scene.pk}, format="json")
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED)

    def test_create_as_staff_allowed(self) -> None:
        staff_account = AccountFactory(username="teststaff", is_staff=True)
        client = APIClient()
        client.force_authenticate(user=staff_account)
        response = client.post("/api/combat/", {"scene": self.scene.pk}, format="json")
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED)

    def test_create_as_scene_owner_without_gm_flag_allowed(self) -> None:
        """A scene owner not separately flagged is_gm can still start combat (#3067).

        Matches Scene.get_viewer_can_gm / IsSceneGMOrOwnerOrStaff's
        staff-or-GM-or-owner predicate — the frontend's "Start encounter"
        button reads viewer_can_gm, so the create gate must agree with it.
        """
        owner_account = AccountFactory(username="testowner")
        SceneParticipationFactory(
            scene=self.scene, account=owner_account, is_owner=True, is_gm=False
        )
        client = APIClient()
        client.force_authenticate(user=owner_account)
        response = client.post("/api/combat/", {"scene": self.scene.pk}, format="json")
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED)

    def test_create_non_gm_denied(self) -> None:
        """A non-GM player cannot POST an encounter into a scene they don't GM.

        Regression guard for the request-level gap this issue closed: create
        has no object yet, so has_object_permission alone never ran for it.
        """
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post("/api/combat/", {"scene": self.scene.pk}, format="json")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_create_unauthenticated_denied(self) -> None:
        client = APIClient()
        response = client.post("/api/combat/", {"scene": self.scene.pk}, format="json")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)


class EncounterRowWritesTest(CombatEncounterViewSetTestBase):
    """An encounter's row is written by its own actions, never through the display payload."""

    def setUp(self) -> None:
        seed_default_gm_level_caps()
        GMProfileFactory(account=self.gm_account, level=GMLevel.STARTING)
        self.client = APIClient()
        self.client.force_authenticate(user=self.gm_account)
        self.url = f"/api/combat/{self.encounter.pk}/"

    @tag("regression")
    def test_a_gm_cannot_write_the_row_past_the_risk_cap(self) -> None:
        """Regression for #5034. PATCH and PUT wrote the fields the settings action checks."""
        before = CombatEncounter.objects.get(pk=self.encounter.pk).risk_level
        body = {"risk_level": RiskLevel.LETHAL, "scene": self.scene.pk}
        for write in (self.client.patch, self.client.put):
            response = write(self.url, body, format="json")
            self.assertEqual(
                response.status_code, http_status.HTTP_405_METHOD_NOT_ALLOWED, response.data
            )
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.risk_level, before)

    @tag("regression")
    def test_a_gm_cannot_delete_an_encounter(self) -> None:
        """Regression for #5034. DELETE removed a fight and its history."""
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, http_status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertTrue(CombatEncounter.objects.filter(pk=self.encounter.pk).exists())

    @tag("regression")
    def test_a_new_encounter_is_held_to_the_risk_cap(self) -> None:
        """Regression for #5034. The cap was read when the settings changed, never at the start."""
        response = self.client.post(
            "/api/combat/",
            {"scene": self.scene.pk, "risk_level": RiskLevel.LETHAL},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn("risk_level", response.data)

    @tag("regression")
    def test_a_new_encounter_ignores_the_fields_the_fight_keeps(self) -> None:
        """Regression for #5034. A new encounter could be given a round and a status."""
        response = self.client.post(
            "/api/combat/",
            {
                "scene": self.scene.pk,
                "round_number": 9,
                "status": RoundStatus.COMPLETED,
                "is_paused": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED, response.data)
        created = CombatEncounter.objects.get(pk=response.data["id"])
        self.assertEqual(created.round_number, 0)
        self.assertNotEqual(created.status, RoundStatus.COMPLETED)
        self.assertFalse(created.is_paused)

    def test_a_gm_starts_an_encounter_with_the_choices_the_page_sends(self) -> None:
        response = self.client.post(
            "/api/combat/",
            {
                "scene": self.scene.pk,
                "pace_mode": PaceMode.MANUAL,
                "encounter_type": EncounterType.OPEN_ENCOUNTER,
                "risk_level": RiskLevel.LOW,
            },
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["pace_mode"], PaceMode.MANUAL)
        self.assertEqual(response.data["encounter_type"], EncounterType.OPEN_ENCOUNTER)
        self.assertEqual(response.data["risk_level"], RiskLevel.LOW)


class ProposeLethalDuelTest(CombatEncounterViewSetTestBase):
    """Tests for POST /api/combat/duel-challenges/propose_lethal_duel/ (#3068).

    Mirrors CreateEncounterTest's GM-gate coverage (same IsEncounterGMOrStaff
    class, widened to this action) plus the lethal-duel-specific contract: no
    CombatEncounter exists until the targeted PC accepts.
    """

    def _payload(self, **overrides: object) -> dict:
        payload = {
            "scene": self.lethal_scene.pk,
            "challenged_sheet_id": self.player_sheet.pk,
            "opponent_name": "The Widow Ashgrave",
            "tier": OpponentTier.ELITE,
            "threat_pool_id": self.threat_pool.pk,
        }
        payload.update(overrides)
        return payload

    def setUp(self) -> None:
        super().setUp()
        # Fresh scene/room per test — ObjectDB is not deepcopy-safe, so this stays
        # out of setUpTestData; mirrors CreateEncounterTest's own-scene pattern
        # rather than mutating the shared class-level self.scene.
        room = ObjectDBFactory()
        self.lethal_scene = SceneFactory(room=room)
        SceneParticipationFactory(scene=self.lethal_scene, account=self.gm_account, is_gm=True)
        seed_default_gm_level_caps()
        GMProfileFactory(account=self.gm_account, level=GMLevel.SENIOR)
        self.threat_pool = ThreatPoolFactory()

    @tag("regression")
    def test_a_lethal_duel_needs_an_experienced_gm(self) -> None:
        """Regression for #5729. A lethal duel is extreme danger; a GM's limit stops at high."""
        for level, status in (
            (GMLevel.STARTING, http_status.HTTP_400_BAD_REQUEST),
            (GMLevel.JUNIOR, http_status.HTTP_400_BAD_REQUEST),
            (GMLevel.GM, http_status.HTTP_400_BAD_REQUEST),
            (GMLevel.EXPERIENCED, http_status.HTTP_201_CREATED),
        ):
            with self.subTest(level=level):
                account = GMProfileFactory(level=level).account
                SceneParticipationFactory(scene=self.lethal_scene, account=account, is_gm=True)
                client = APIClient()
                client.force_authenticate(user=account)
                response = client.post(
                    "/api/combat/duel-challenges/propose_lethal_duel/",
                    self._payload(),
                    format="json",
                )
                self.assertEqual(response.status_code, status, response.data)
                self.assertEqual(
                    DuelChallenge.objects.filter(is_lethal=True).exists(),
                    status == http_status.HTTP_201_CREATED,
                )

    def test_gm_proposes_creates_pending_lethal_challenge_no_encounter(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/", self._payload(), format="json"
        )
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED, response.data)
        challenge = DuelChallenge.objects.get(pk=response.data["id"])
        self.assertTrue(challenge.is_lethal)
        self.assertIsNone(challenge.challenger_sheet_id)
        self.assertEqual(challenge.challenged_sheet_id, self.player_sheet.pk)
        self.assertEqual(challenge.status, DuelChallengeStatus.PENDING)
        self.assertIsNone(challenge.resulting_encounter_id)
        # No CombatEncounter was created — only the pre-existing fixture encounter exists.
        self.assertEqual(CombatEncounter.objects.filter(pk=self.encounter.pk).count(), 1)
        self.assertEqual(CombatEncounter.objects.count(), 1)

    def test_staff_allowed(self) -> None:
        staff_account = AccountFactory(username="proposestaff", is_staff=True)
        client = APIClient()
        client.force_authenticate(user=staff_account)
        response = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/", self._payload(), format="json"
        )
        self.assertEqual(response.status_code, http_status.HTTP_201_CREATED)

    def test_non_gm_denied(self) -> None:
        other_account = AccountFactory(username="proposeoutsider")
        client = APIClient()
        client.force_authenticate(user=other_account)
        response = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/", self._payload(), format="json"
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)
        self.assertFalse(DuelChallenge.objects.filter(is_lethal=True).exists())

    def test_unauthenticated_denied(self) -> None:
        client = APIClient()
        response = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/", self._payload(), format="json"
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_non_significant_tier_rejected(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/",
            self._payload(tier=OpponentTier.MOOK),
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertFalse(DuelChallenge.objects.filter(is_lethal=True).exists())

    def test_multiple_simultaneous_lethal_challenges_in_one_scene_coexist(self) -> None:
        """Two players, two separate lethal-duel proposals in the same scene."""
        second_character = CharacterFactory(db_key="secondplayerchar")
        second_sheet = CharacterSheetFactory(character=second_character)
        RosterTenureFactory(
            roster_entry__character_sheet__character=second_character,
        )
        client = APIClient()
        client.force_authenticate(user=self.gm_account)

        first = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/", self._payload(), format="json"
        )
        second = client.post(
            "/api/combat/duel-challenges/propose_lethal_duel/",
            self._payload(
                challenged_sheet_id=second_sheet.pk,
                opponent_name="The Gravel King",
            ),
            format="json",
        )
        self.assertEqual(first.status_code, http_status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, http_status.HTTP_201_CREATED)
        pending_lethal = DuelChallenge.objects.filter(
            is_lethal=True, status=DuelChallengeStatus.PENDING
        )
        self.assertEqual(pending_lethal.count(), 2)


class ThreatPoolViewSetTest(CombatEncounterViewSetTestBase):
    """Tests for GET /api/combat/threat-pools/ — the GM add-opponent picker (#3067)."""

    def test_list_requires_auth(self) -> None:
        client = APIClient()
        response = client.get("/api/combat/threat-pools/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_list_returns_catalog(self) -> None:
        pool = ThreatPoolFactory(name="Goblin Raiders")
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.get("/api/combat/threat-pools/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        names = [row["name"] for row in response.data["results"]]
        self.assertIn(pool.name, names)

    def test_search_filters_by_name(self) -> None:
        ThreatPoolFactory(name="Goblin Raiders")
        wolves = ThreatPoolFactory(name="Wolf Pack")
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.get("/api/combat/threat-pools/?search=Wolf")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        names = [row["name"] for row in response.data["results"]]
        self.assertEqual(names, [wolves.name])


class PlayerActionTest(CombatEncounterViewSetTestBase):
    """Tests for player action endpoints."""

    def test_my_action_no_action_declared(self) -> None:
        """Returns null when no action has been declared."""
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.get(
            f"/api/combat/{self.encounter.pk}/my_action/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertIsNone(response.data)

    def test_ready_toggle(self) -> None:
        """Participant can toggle ready on their action if one exists."""
        # First we need an action — create one directly
        CombatRoundAction.objects.create(
            participant=self.participant,
            round_number=self.encounter.round_number,
            effort_level="medium",
        )
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/ready/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)

    def test_join_requires_an_acting_character(self) -> None:
        """POST /join as an account with no acting character returns 403."""
        # Use a fresh account with no existing participation
        joiner_account = AccountFactory(username="joiner_no_id")
        joiner_character = CharacterFactory(db_key="joiner_no_id_char")
        CharacterSheetFactory(character=joiner_character)
        RosterTenureFactory(
            roster_entry__character_sheet__character=joiner_character,
            player_data__account=joiner_account,
        )
        # Encounter must accept a same-room join — easiest: use the scene one,
        # which IsInEncounterRoom is bypassed for staff... use staff to skip
        # the room check and isolate the validation behavior.
        staff = AccountFactory(username="join_check_staff", is_staff=True)
        client = APIClient()
        client.force_authenticate(user=staff)
        response = client.post(f"/api/combat/{self.encounter.pk}/join/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_join_rejects_other_users_character(self) -> None:
        """POST /join with a character the user does not play returns 403."""
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        # Name the GM's sheet pk as the tab's character — the player doesn't play it.
        response = client.post(
            f"/api/combat/{self.encounter.pk}/join/",
            HTTP_X_CHARACTER_ID=str(self.gm_sheet.pk),
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_flee_declares_maneuver_participant_stays_active(self) -> None:
        """Flee endpoint declares the FLEE maneuver; participant stays ACTIVE until resolution."""
        from world.combat.constants import CombatManeuver
        from world.combat.models import CombatRoundAction

        # Use a separate encounter in DECLARING status for the flee test
        fight = make_fight(
            pcs=[self.player_sheet], opponents=0, scene=self.scene, pc_health=50, pc_max_health=100
        )
        flee_encounter, flee_participant = fight.encounter, fight.participant
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{flee_encounter.pk}/flee/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        flee_participant.refresh_from_db()
        # Participant stays ACTIVE — flee resolves at round resolution (#878)
        self.assertEqual(flee_participant.status, ParticipantStatus.ACTIVE)
        action = CombatRoundAction.objects.get(
            participant=flee_participant, round_number=flee_encounter.round_number
        )
        self.assertEqual(action.maneuver, CombatManeuver.FLEE)

    def test_flee_rejects_non_participant(self) -> None:
        """POST /flee from a non-participant returns 403."""
        other_account = AccountFactory(username="flee_outsider")
        other_char = CharacterFactory(db_key="flee_outsider_char")
        CharacterSheetFactory(character=other_char)
        RosterTenureFactory(
            roster_entry__character_sheet__character=other_char,
            player_data__account=other_account,
        )
        flee_encounter = CombatEncounterFactory(
            scene=self.scene,
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        client = APIClient()
        client.force_authenticate(user=other_account)
        response = client.post(f"/api/combat/{flee_encounter.pk}/flee/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_flee_rejects_when_not_declaring(self) -> None:
        """POST /flee returns 400 with _ERR_DECLARE_FAILED when not in DECLARING status."""
        from world.combat.views import _ERR_DECLARE_FAILED

        # Encounter is BETWEEN_ROUNDS — declare_flee raises ValueError
        non_declaring_encounter = CombatEncounterFactory(
            scene=self.scene,
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
        )
        CombatParticipantFactory(
            encounter=non_declaring_encounter,
            character_sheet=self.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(f"/api/combat/{non_declaring_encounter.pk}/flee/")
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], _ERR_DECLARE_FAILED)

    def test_cover_declares_for_ally(self) -> None:
        """POST /cover creates a COVER action with focused_ally_target; participant stays ACTIVE."""
        from world.combat.constants import CombatManeuver
        from world.combat.models import CombatRoundAction

        fight = make_fight(
            pcs=[self.player_sheet, CharacterSheetFactory()],
            opponents=0,
            scene=self.scene,
            pc_health=50,
            pc_max_health=100,
        )
        cover_encounter, cover_participant, ally_participant = (
            fight.encounter,
            fight.participant,
            fight.participants[1],
        )
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{cover_encounter.pk}/cover/",
            {"ally_participant_id": ally_participant.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        cover_participant.refresh_from_db()
        self.assertEqual(cover_participant.status, ParticipantStatus.ACTIVE)
        action = CombatRoundAction.objects.get(
            participant=cover_participant, round_number=cover_encounter.round_number
        )
        self.assertEqual(action.maneuver, CombatManeuver.COVER)
        self.assertEqual(action.focused_ally_target, ally_participant)
        # Response payload includes the round action with maneuver == "cover"
        round_actions = response.data["current_round_actions"]
        cover_entry = next(
            (a for a in round_actions if a["participant"] == cover_participant.pk),
            None,
        )
        self.assertIsNotNone(cover_entry)
        self.assertEqual(cover_entry["maneuver"], "cover")

    def test_cover_rejects_non_participant_viewer(self) -> None:
        """POST /cover from an account with no participant in the encounter returns 403."""
        other_account = AccountFactory(username="cover_outsider")
        other_char = CharacterFactory(db_key="cover_outsider_char")
        CharacterSheetFactory(character=other_char)
        RosterTenureFactory(
            roster_entry__character_sheet__character=other_char,
            player_data__account=other_account,
        )
        cover_encounter = CombatEncounterFactory(
            scene=self.scene,
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        client = APIClient()
        client.force_authenticate(user=other_account)
        response = client.post(
            f"/api/combat/{cover_encounter.pk}/cover/",
            {"ally_participant_id": 9999},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_cover_rejects_foreign_ally(self) -> None:
        """POST /cover with an ally from a different encounter returns 404."""
        cover_encounter = make_fight(
            pcs=[self.player_sheet], opponents=0, scene=self.scene, pc_health=50, pc_max_health=100
        ).encounter
        # Create a participant in a different encounter
        other_encounter = CombatEncounterFactory(scene=self.scene)
        foreign_ally = CombatParticipantFactory(
            encounter=other_encounter,
            status=ParticipantStatus.ACTIVE,
        )
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{cover_encounter.pk}/cover/",
            {"ally_participant_id": foreign_ally.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_404_NOT_FOUND)

    def test_cover_rejects_self(self) -> None:
        """POST /cover where ally_participant_id is the actor's own participant returns 400."""
        from world.combat.views import _ERR_DECLARE_FAILED

        fight = make_fight(
            pcs=[self.player_sheet], opponents=0, scene=self.scene, pc_health=50, pc_max_health=100
        )
        cover_encounter, self_participant = fight.encounter, fight.participant
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{cover_encounter.pk}/cover/",
            {"ally_participant_id": self_participant.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], _ERR_DECLARE_FAILED)

    def _held_item(self, actor_character, key: str = "healing draught"):
        from evennia_extensions.factories import ObjectDBFactory
        from world.items.factories import ItemInstanceFactory, ItemTemplateFactory

        item_obj = ObjectDBFactory(db_key=key, location=actor_character)
        return ItemInstanceFactory(template=ItemTemplateFactory(), game_object=item_obj)

    def test_use_item_declares_use_item_maneuver(self) -> None:
        """POST /use_item creates a USE_ITEM action with item_instance set (#2120)."""
        from world.combat.constants import CombatManeuver
        from world.combat.models import CombatRoundAction

        fight = make_fight(
            pcs=[self.player_sheet], opponents=0, scene=self.scene, pc_health=50, pc_max_health=100
        )
        use_encounter, use_participant = fight.encounter, fight.participant
        item = self._held_item(self.player_character)
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{use_encounter.pk}/use_item/",
            {"item_instance_id": item.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        action = CombatRoundAction.objects.get(
            participant=use_participant, round_number=use_encounter.round_number
        )
        self.assertEqual(action.maneuver, CombatManeuver.USE_ITEM)
        self.assertEqual(action.item_instance_id, item.pk)

    def test_use_item_with_ally_target(self) -> None:
        """POST /use_item with target_participant_id sets focused_ally_target."""
        fight = make_fight(
            pcs=[self.player_sheet, CharacterSheetFactory()],
            opponents=0,
            scene=self.scene,
            pc_health=50,
            pc_max_health=100,
        )
        use_encounter, use_participant, ally_participant = (
            fight.encounter,
            fight.participant,
            fight.participants[1],
        )
        item = self._held_item(self.player_character)
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{use_encounter.pk}/use_item/",
            {"item_instance_id": item.pk, "target_participant_id": ally_participant.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        action = CombatRoundAction.objects.get(
            participant=use_participant, round_number=use_encounter.round_number
        )
        self.assertEqual(action.focused_ally_target, ally_participant)

    def test_use_item_rejects_unheld_item(self) -> None:
        """POST /use_item with an unheld item returns 400 with _ERR_DECLARE_FAILED."""
        from world.combat.views import _ERR_DECLARE_FAILED
        from world.items.factories import ItemInstanceFactory, ItemTemplateFactory

        use_encounter = make_fight(
            pcs=[self.player_sheet], opponents=0, scene=self.scene, pc_health=50, pc_max_health=100
        ).encounter
        loose_item = ItemInstanceFactory(template=ItemTemplateFactory())  # no game_object
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.post(
            f"/api/combat/{use_encounter.pk}/use_item/",
            {"item_instance_id": loose_item.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], _ERR_DECLARE_FAILED)

    def test_use_item_rejects_non_participant_viewer(self) -> None:
        """POST /use_item from an account with no participant in the encounter returns 403."""
        other_account = AccountFactory(username="use_item_outsider")
        other_char = CharacterFactory(db_key="use_item_outsider_char")
        CharacterSheetFactory(character=other_char)
        RosterTenureFactory(
            roster_entry__character_sheet__character=other_char,
            player_data__account=other_account,
        )
        use_encounter = CombatEncounterFactory(
            scene=self.scene,
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        item = self._held_item(other_char)
        client = APIClient()
        client.force_authenticate(user=other_account)
        response = client.post(
            f"/api/combat/{use_encounter.pk}/use_item/",
            {"item_instance_id": item.pk},
            format="json",
        )
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)


class StaffAccessTest(TestCase):
    """Staff can access GM endpoints without being scene GM.

    Uses setUp (not setUpTestData) because CombatOpponentFactory creates a CombatNPC
    ObjectDB at the encounter's room, which would break setUpTestData deepcopy.
    """

    def setUp(self) -> None:
        self.staff = AccountFactory(username="staffuser", is_staff=True)
        self.encounter = CombatEncounterFactory(scene=SceneFactory())
        CombatOpponentFactory(encounter=self.encounter)

    def test_staff_begin_round(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.staff)
        response = client.post(
            f"/api/combat/{self.encounter.pk}/begin_round/",
        )
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)


class DeclareAndResolveE2ETest(TestCase):
    """End-to-end API regression: declared damaging+condition spell takes the real
    declare→resolve_round path and asserts damage AND a condition were applied.

    Uses setUp (not setUpTestData) because CombatOpponentFactory creates a
    CombatNPC ObjectDB, which breaks setUpTestData deepcopy.

    This test would have caught the original "spells do nothing in combat" sever
    (resolve_round called without offense_check_type, silently no-op'd).
    """

    def setUp(self) -> None:
        # The level tables a hit's damage is read from (#5424); a test database lacks them.
        seed_damage_levels()
        # GM account / scene
        self.gm_account = AccountFactory()
        self.gm_character = CharacterFactory()
        self.gm_sheet = CharacterSheetFactory(character=self.gm_character)
        self.gm_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=self.gm_character,
            player_data__account=self.gm_account,
        )

        # Player account / character
        self.player_account = AccountFactory()
        self.player_character = CharacterFactory()
        self.player_sheet = CharacterSheetFactory(character=self.player_character)
        self.player_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=self.player_character,
            player_data__account=self.player_account,
        )

        # Scene with GM participation
        self.scene = SceneFactory()
        SceneParticipationFactory(
            scene=self.scene,
            account=self.gm_account,
            is_gm=True,
        )

        # Pre-create a CheckOutcome with success_level=2 for forcing the check result.
        # force_check_outcome sets a thread-local that perform_check reads on first call.
        self.success_outcome = CheckOutcomeFactory(name="E2E Success", success_level=2)

    def test_declared_spell_deals_damage_and_applies_condition_via_api(self) -> None:
        """POST declare then POST resolve_round: opponent takes damage AND gains a condition.

        This is the regression test for the "spells do nothing in combat" sever.
        The original defect: resolve_round was called without offense_check_type,
        causing _resolve_pc_action to skip technique resolution entirely.
        All Phase-1 fixes must be in place for this test to pass.
        """
        # --- Build encounter infrastructure ---
        encounter = CombatEncounterFactory(
            scene=self.scene,
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            health=100,
            max_health=100,
            threat_pool=pool,
        )

        # Participant uses the player's sheet so player_account's auth resolves it
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=self.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )

        # Vitals, anima, engagement — required by the real magic pipeline
        CharacterVitals.objects.create(
            character_sheet=self.player_sheet, health=100, max_health=100
        )
        CharacterAnimaFactory(
            character=self.player_character.sheet_data,
            current=50,
            maximum=50,
        )
        CharacterEngagementFactory(character=self.player_character.sheet_data)

        # Room location for the caster character (required by use_technique)
        room = ObjectDBFactory(
            db_key="E2ETestRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.player_character.location = room
        self.player_character.save()

        # NPC action so the orchestrator has a complete round (opponent must act too)
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=ThreatPoolEntryFactory(pool=pool),
        )
        npc_action.targets.add(participant)

        # Technique: deals damage (via EffectTypeFactory sequence default, base_power=20)
        # AND applies a condition to the enemy target
        effect_type = EffectTypeFactory(base_power=20)
        technique = TechniqueFactory(
            effect_type=effect_type,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        applied_condition_row = TechniqueAppliedConditionFactory(
            technique=technique,
            target_kind="enemy",
            minimum_success_level=1,
        )
        expected_condition_template = applied_condition_row.condition

        # --- Step 1: Player declares the technique targeting the opponent ---
        # CharacterTechniqueFactory links the technique to the player's sheet so the
        # COMBAT backend ref resolves (dispatch validates against current availability).
        CharacterTechniqueFactory(character=self.player_sheet, technique=technique)

        client = APIClient()
        client.force_authenticate(user=self.player_account)
        declare_response = client.post(
            f"/api/actions/characters/{self.player_character.pk}/dispatch/",
            {
                "ref": {
                    "backend": ActionBackend.COMBAT,
                    "technique_id": technique.pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": "medium",
                    "focused_opponent_target_id": opponent.pk,
                },
            },
            format="json",
        )
        self.assertEqual(declare_response.status_code, http_status.HTTP_200_OK)

        # Confirm the action was persisted with the correct target
        action = CombatRoundAction.objects.get(
            participant=participant,
            round_number=encounter.round_number,
        )
        self.assertEqual(action.focused_opponent_target, opponent)
        self.assertEqual(action.focused_action, technique)

        # --- Step 2: GM resolves the round via the real endpoint ---
        # force_check_outcome injects a thread-local that perform_check reads on
        # first call. This guarantees success_level=2 (full damage + condition
        # minimum_success_level=1 satisfied) without needing an offense_check_fn
        # injection (not available through the API endpoint).
        gm_client = APIClient()
        gm_client.force_authenticate(user=self.gm_account)
        with force_check_outcome(self.success_outcome):
            resolve_response = gm_client.post(
                f"/api/combat/{encounter.pk}/resolve_round/",
            )
        self.assertEqual(resolve_response.status_code, http_status.HTTP_200_OK)

        # --- Step 3: Assert exact damage was applied to the opponent ---
        # Damage is read from levels (#5424), so the exact figure is the damage tables' to
        # name: the spell must have taken health off, and no more than the opponent had.
        opponent.refresh_from_db()
        self.assertLess(
            opponent.health,
            100,
            msg=(
                f"Opponent health should be below 100 but got {opponent.health}. "
                "The 'spells do nothing in combat' regression may have returned, "
                "or the damage calculation has changed."
            ),
        )
        self.assertGreaterEqual(opponent.health, 0)

        # --- Step 4: Assert the condition was applied to the opponent's ObjectDB ---
        opponent_objectdb = opponent.objectdb
        self.assertIsNotNone(
            opponent_objectdb,
            msg="Opponent must have an ObjectDB for condition application.",
        )
        condition_exists = ConditionInstance.objects.filter(
            target=opponent_objectdb,
            condition=expected_condition_template,
        ).exists()
        self.assertTrue(
            condition_exists,
            msg=(
                f"Expected ConditionInstance with template '{expected_condition_template}' "
                f"to exist on opponent ObjectDB {opponent_objectdb.pk}, but none was found. "
                "Condition application via the API resolve path may be broken."
            ),
        )


class LeaveViewTest(CombatEncounterViewSetTestBase):
    """Tests for POST /api/combat/{id}/leave/."""

    def setUp(self) -> None:
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.encounter_type = EncounterType.OPEN_ENCOUNTER
        self.encounter.save(update_fields=["status", "encounter_type"])
        self.client = APIClient()
        self.client.force_authenticate(user=self.player_account)

    def test_leave_removes_participant(self) -> None:
        response = self.client.post(f"/api/combat/{self.encounter.pk}/leave/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.participant.refresh_from_db()
        self.assertEqual(self.participant.status, ParticipantStatus.REMOVED)

    def test_leave_returns_encounter_json(self) -> None:
        response = self.client.post(f"/api/combat/{self.encounter.pk}/leave/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertIn("id", response.data)

    def test_leave_blocked_for_non_participant(self) -> None:
        outsider = AccountFactory(username="outsider_leave")
        non_participant_client = APIClient()
        non_participant_client.force_authenticate(user=outsider)
        response = non_participant_client.post(f"/api/combat/{self.encounter.pk}/leave/")
        self.assertEqual(response.status_code, http_status.HTTP_403_FORBIDDEN)

    def test_leave_returns_400_when_not_between_rounds(self) -> None:
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.round_number = 1
        self.encounter.save(update_fields=["status", "round_number"])
        response = self.client.post(f"/api/combat/{self.encounter.pk}/leave/")
        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)


class ResolveRoundRestViewClimacticMomentBlockTests(CombatEncounterViewSetTestBase):
    """Regression (#1899 spec review): the REST resolve_round endpoint is a
    SECOND, independent manual-resolve entry point — it must be blocked too,
    proving the guard lives in the shared resolve_round() service function,
    not only in the Action-layer wrapper."""

    def test_rest_resolve_round_returns_400_when_mid_crossing(self) -> None:
        from world.magic.factories import wire_audere_power_multipliers
        from world.magic.tests.majora_fixtures import build_crossing_world

        wire_audere_power_multipliers()
        (_character, mid_crossing_sheet, _threshold, _prospect, _puissant, _offer) = (
            build_crossing_world(5, "_restblock")
        )
        declaring_encounter = CombatEncounterFactory(
            scene=self.scene, status=RoundStatus.DECLARING, round_number=1
        )
        CombatParticipantFactory(
            encounter=declaring_encounter,
            character_sheet=mid_crossing_sheet,
            status=ParticipantStatus.ACTIVE,
        )

        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.post(f"/api/combat/{declaring_encounter.pk}/resolve_round/")

        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)


class AvailableCombosPayloadTest(CombatEncounterViewSetTestBase):
    """GET /available_combos/ carries slot composition and the rider (#3553)."""

    def test_payload_lists_every_slot_and_the_rider(self) -> None:
        attack = EffectTypeFactory(name="Attack-Payload")
        defense = EffectTypeFactory(name="Defense-Payload")
        technique = TechniqueFactory(effect_type=attack, name="Firebolt-Payload")
        combo = ComboDefinitionFactory(
            name="Pincer-Payload",
            discoverable_via_combat=False,
            bonus_damage=7,
            bypass_soak=False,
        )
        ComboSlotFactory(combo=combo, slot_number=1, required_action_type=attack)
        ComboSlotFactory(
            combo=combo,
            slot_number=2,
            required_action_type=defense,
            required_archetype=RoleArchetype.SHIELD,
        )
        ComboLearningFactory(combo=combo, character_sheet=self.player_sheet)
        CombatRoundAction.objects.create(
            participant=self.participant,
            round_number=self.encounter.round_number,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
        )

        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.get(f"/api/combat/{self.encounter.pk}/available_combos/")

        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        self.assertEqual(
            response.data,
            [
                {
                    "combo_id": combo.pk,
                    "combo_name": "Pincer-Payload",
                    "known_by_participant": True,
                    "slot_count": 2,
                    "filled_count": 1,
                    "complete": False,
                    "bonus_damage": 7,
                    "bypass_soak": False,
                    "slots": [
                        {
                            "slot_number": 1,
                            "effect_type": "Attack-Payload",
                            "resonance": None,
                            "archetype": "",
                            "participant_id": self.participant.pk,
                            "character_name": "playerchar",
                            "technique_name": "Firebolt-Payload",
                        },
                        {
                            "slot_number": 2,
                            "effect_type": "Defense-Payload",
                            "resonance": None,
                            "archetype": RoleArchetype.SHIELD.value,
                            "participant_id": None,
                            "character_name": None,
                            "technique_name": None,
                        },
                    ],
                }
            ],
        )
