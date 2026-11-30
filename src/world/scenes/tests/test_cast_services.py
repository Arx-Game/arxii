"""Tests for cast_services: derive_cast_difficulty and request_technique_cast."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, tag
from django.utils import timezone
from evennia import create_object

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import (
    EncounterType,
    OpponentStatus,
    ParticipantStatus,
    RiskLevel,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    EncounterRiskAcknowledgement,
)
from world.combat.services import acknowledge_encounter_risk
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.magic.constants import (
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    EffectKind,
    LedgerOp,
    PowerStage,
    RegardPolarity,
    ResonanceValence,
    TargetKind,
)
from world.magic.factories import (
    AffinityFactory,
    AffinityInteractionFactory,
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.cast_observation import CastAudience
from world.magic.services.gain import tag_room_resonance
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.magic.types.power_ledger import PowerLedgerBuilder
from world.magic.types.pull import CastPullDeclaration
from world.npc_services.factories import NpcRegardFactory
from world.scenes.action_constants import ActionRequestStatus, ConsentDecision
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import respond_to_action_request
from world.scenes.cast_services import (
    create_cast_outcome_pose,
    derive_cast_difficulty,
    request_technique_cast,
    resolve_accepted_cast,
)
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.models import Interaction, Persona, Scene
from world.scenes.services import active_persona_for_sheet
from world.scenes.tests.cast_test_helpers import (
    CastScenarioMixin,
    attach_behavior_altering_condition,
    grant_technique,
    make_benign_castable_technique,
    make_cast_pull_fixture,
    make_hostile_castable_technique,
)
from world.scenes.types import CastResult, EnhancedSceneActionResult
from world.traits.factories import CheckSystemSetupFactory
from world.vitals.models import CharacterVitals


class TestDeriveCastDifficulty(TestCase):
    """derive_cast_difficulty maps technique intensity to the authored band scale (0-75)."""

    def test_low_intensity_lower_than_high_intensity(self) -> None:
        """A low-intensity technique must yield a lower difficulty than a high-intensity one."""
        low = TechniqueFactory(intensity=1, damage_profile=False)
        high = TechniqueFactory(intensity=9, damage_profile=False)
        assert derive_cast_difficulty(low) < derive_cast_difficulty(high)

    def test_result_in_expected_range(self) -> None:
        """The returned difficulty must be on the 0-100 scale (in practice a band value)."""
        for intensity in range(1, 10):
            technique = TechniqueFactory(intensity=intensity, damage_profile=False)
            difficulty = derive_cast_difficulty(technique)
            assert 0 <= difficulty <= 100, (
                f"difficulty={difficulty} out of range for intensity={intensity}"
            )

    def test_intensity_1_maps_to_band_15(self) -> None:
        """Intensity 1 should land in the first band (ceiling 2 → difficulty 15 = TRIVIAL)."""
        technique = TechniqueFactory(intensity=1, damage_profile=False)
        assert derive_cast_difficulty(technique) == 15

    def test_intensity_2_maps_to_band_15(self) -> None:
        """Intensity 2 is still ≤ ceiling 2, so difficulty is 15."""
        technique = TechniqueFactory(intensity=2, damage_profile=False)
        assert derive_cast_difficulty(technique) == 15

    def test_intensity_3_maps_to_band_30(self) -> None:
        """Intensity 3 is in the second band (ceiling 4 → difficulty 30 = EASY)."""
        technique = TechniqueFactory(intensity=3, damage_profile=False)
        assert derive_cast_difficulty(technique) == 30

    def test_intensity_5_maps_to_band_45(self) -> None:
        """Intensity 5 is in the third band (ceiling 6 → difficulty 45 = NORMAL)."""
        technique = TechniqueFactory(intensity=5, damage_profile=False)
        assert derive_cast_difficulty(technique) == 45

    def test_intensity_7_maps_to_band_60(self) -> None:
        """Intensity 7 is in the fourth band (ceiling 8 → difficulty 60 = HARD)."""
        technique = TechniqueFactory(intensity=7, damage_profile=False)
        assert derive_cast_difficulty(technique) == 60

    def test_intensity_9_maps_to_band_75(self) -> None:
        """Intensity 9 is in the final band (ceiling 9999 → difficulty 75 = DAUNTING)."""
        technique = TechniqueFactory(intensity=9, damage_profile=False)
        assert derive_cast_difficulty(technique) == 75

    def test_intensity_none_defaults_safely(self) -> None:
        """A technique with intensity=None (or 0) must not crash; treat as intensity 1."""
        technique = TechniqueFactory(intensity=1, damage_profile=False)
        # Force intensity to None to simulate a None value at runtime.
        technique.intensity = None
        assert derive_cast_difficulty(technique) == 15

    def test_intensity_zero_defaults_safely(self) -> None:
        """Intensity 0 must be treated as 1 (no negative/zero-difficulty exploits)."""
        technique = TechniqueFactory(intensity=1, damage_profile=False)
        technique.intensity = 0
        assert derive_cast_difficulty(technique) == 15


class TestRequestTechniqueCastValidation(TestCase):
    """request_technique_cast guards: must know the technique and it must be castable."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()

    def test_unknown_technique_raises(self) -> None:
        technique = make_benign_castable_technique()  # not granted to the initiator
        with self.assertRaises(ValidationError):
            request_technique_cast(
                scene=self.scene,
                initiator_persona=self.initiator,
                technique=technique,
            )

    def test_technique_without_action_template_raises(self) -> None:
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
        )
        grant_technique(self.initiator, technique)
        with self.assertRaises(ValidationError):
            request_technique_cast(
                scene=self.scene,
                initiator_persona=self.initiator,
                technique=technique,
            )


class TestRequestTechniqueCastRouting(CastScenarioMixin):
    """request_technique_cast routes self / benign-other / hostile-other correctly."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # Alias so test bodies read naturally (caster = initiator in routing tests).
        cls.initiator = cls.caster

    def test_self_cast_resolves_and_creates_outcome_pose(self) -> None:
        """No target → RESOLVED request with a Narrator OUTCOME pose."""
        technique = make_benign_castable_technique()
        grant_technique(self.initiator, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.initiator,
            technique=technique,
        )

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        self.assertIsNotNone(cast.result)
        self.assertIsNone(cast.encounter)
        pose = cast.outcome_interaction
        self.assertIsNotNone(pose)
        self.assertEqual(pose.mode, InteractionMode.OUTCOME)
        self.assertTrue(pose.persona.is_system)
        self.assertEqual(cast.request.result_interaction, pose)

    def test_self_cast_creates_action_interaction_with_ledger(self) -> None:
        """The cast creates an ACTION interaction for the caster carrying ledger rows."""
        technique = make_benign_castable_technique()
        grant_technique(self.initiator, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.initiator,
            technique=technique,
        )

        request = cast.request
        request.refresh_from_db()
        assert request.action_interaction_id is not None
        action_int = request.action_interaction
        assert action_int.mode == InteractionMode.ACTION
        assert action_int.persona_id == self.initiator.pk
        assert list(action_int.power_ledger_entries.all()), "ledger persisted on cast ACTION"

    def test_self_cast_persists_strain_commitment(self) -> None:
        """strain_commitment forwarded on the immediate path is stored on the request."""
        technique = make_benign_castable_technique()
        grant_technique(self.initiator, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.initiator,
            technique=technique,
            strain_commitment=3,
        )

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        self.assertEqual(cast.request.strain_commitment, 3)

    def test_benign_cast_at_other_pc_is_pending(self) -> None:
        """Benign behavior-altering technique aimed at another PC → PENDING consent request."""
        technique = make_benign_castable_technique()
        attach_behavior_altering_condition(technique)
        grant_technique(self.initiator, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            technique=technique,
        )

        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)
        self.assertIsNone(cast.result)
        self.assertIsNone(cast.encounter)

    def test_hostile_cast_at_other_pc_seeds_encounter(self) -> None:
        """Hostile technique aimed at another PC → combat encounter seeded (DECLARING)."""
        technique = make_hostile_castable_technique()
        grant_technique(self.initiator, technique)

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            technique=technique,
        )

        self.assertIsNotNone(cast.encounter)
        cast.encounter.refresh_from_db()
        self.assertEqual(cast.encounter.status, RoundStatus.DECLARING)
        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)


class TestImmediateCastSurfacesEnvironmentLedger(ResonanceCacheIsolationMixin, TestCase):
    """A self-cast in an amplifying resonant room surfaces the environment clause.

    Real integration: the caster's character stands in a room tagged with a
    Celestial resonance whose AffinityInteraction with the working affinity is
    AMPLIFY. ``use_technique`` evaluates the resonance environment, the
    ENVIRONMENT power-shift stage adds a positive entry to the cast-level
    ``PowerLedger``, and ``_route_immediate_cast`` threads that ledger into the
    OUTCOME pose narration — so the pose ends with the environment clause.
    """

    def test_self_cast_outcome_pose_has_environment_clause(self) -> None:
        CheckSystemSetupFactory.create()

        # Amplifying place: a room tagged with a Celestial resonance whose
        # self-interaction (Celestial × Celestial) is ALIGNED / AMPLIFY.
        room_profile = RoomProfileFactory()
        room = room_profile.objectdb
        celestial = AffinityFactory(name="Celestial")
        resonance = ResonanceFactory(affinity=celestial)
        mod = tag_room_resonance(room_profile, resonance)
        mod.value = 40
        mod.save(update_fields=["value"])
        AffinityInteractionFactory(
            source_affinity=celestial,
            environment_affinity=celestial,
            valence=ResonanceValence.ALIGNED,
            kind=AffinityInteractionKind.AMPLIFY,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
            severity_multiplier=Decimal("1.00"),
        )

        # Caster: a persona whose character is highly Celestial-aligned and is
        # physically standing in the resonant room.
        initiator = PersonaFactory()
        caster_char = initiator.character_sheet.character
        caster_char.location = room
        CharacterAuraFactory(
            character=caster_char.sheet_data,
            celestial=Decimal("80.00"),
            primal=Decimal("10.00"),
            abyssal=Decimal("10.00"),
        )
        CharacterAnimaFactory(character=caster_char.sheet_data, current=20, maximum=30)

        # Benign, standalone-castable technique whose gift channels the resonance
        # so the cast-time working affinity resolves to Celestial.
        gift = GiftFactory()
        gift.resonances.add(resonance)
        technique = TechniqueFactory(
            gift=gift,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        CharacterTechniqueFactory(character=initiator.character_sheet, technique=technique)

        scene = SceneFactory(room=room)

        with patch("world.scenes.action_services.accrue"):
            cast = request_technique_cast(
                scene=scene,
                initiator_persona=initiator,
                technique=technique,
            )

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        pose = cast.outcome_interaction
        self.assertIsNotNone(pose)
        self.assertTrue(
            pose.content.endswith("— the place's resonance swells the working."),
            f"OUTCOME pose missing environment clause (integration): {pose.content!r}",
        )


class TestCreateCastOutcomePoseLedgerClause(TestCase):
    """Direct unit test: a hand-built amplification ledger yields the env clause.

    Narrower companion to the integration test above. It bypasses the magic
    pipeline and feeds ``create_cast_outcome_pose`` a PowerLedger with a positive
    ENVIRONMENT ADD entry, proving the param is threaded into the narration.
    """

    def test_environment_add_ledger_appends_clause(self) -> None:
        scene = SceneFactory()
        caster = PersonaFactory()
        technique = TechniqueFactory(intensity=1, damage_profile=False)

        ledger = (
            PowerLedgerBuilder(base=5)
            .add(PowerStage.ENVIRONMENT, "resonance environment", 7)
            .build()
        )
        # Sanity: the builder produced the entry the clause logic looks for.
        self.assertTrue(
            any(
                e.stage == PowerStage.ENVIRONMENT and e.op == LedgerOp.ADD and e.amount > 0
                for e in ledger.entries
            )
        )

        # Minimal stub for the outcome-label extraction (main_result is None →
        # outcome defaults to "Unknown"); the clause comes solely from the ledger.
        action_resolution = SimpleNamespace(main_result=None)
        result = EnhancedSceneActionResult(
            action_resolution=action_resolution,  # type: ignore[arg-type]
            action_key="cast",
            technique_result=None,
        )

        pose = create_cast_outcome_pose(
            scene=scene,
            caster_persona=caster,
            target_persona=None,
            technique=technique,
            result=result,
            power_ledger=ledger,
            audience=CastAudience(concealed=False, full=[], vague=[], effect_only=[]),
        )
        self.assertTrue(
            pose.content.endswith("— the place's resonance swells the working."),
            f"OUTCOME pose missing environment clause: {pose.content!r}",
        )


class TestRespondToActionRequestStandaloneCast(CastScenarioMixin):
    """respond_to_action_request accept/deny paths for a PENDING standalone technique cast.

    A benign technique aimed at another PC creates a PENDING SceneActionRequest
    (no action_template, no action_key). Accepting it should resolve the cast
    pipeline, set status=RESOLVED, and author a Narrator OUTCOME pose.
    Denying it should set status=DENIED with no OUTCOME pose created.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.initiator = cls.caster

    def _make_pending_standalone_request(self) -> SceneActionRequest:
        """Create a PENDING standalone cast request via request_technique_cast.

        Uses a behavior-altering condition so the technique requires consent, routing
        to PENDING rather than immediate resolution.
        """
        technique = make_benign_castable_technique()
        attach_behavior_altering_condition(technique)
        grant_technique(self.initiator, technique)
        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            technique=technique,
        )
        return cast.request

    def test_accept_standalone_cast_returns_result(self) -> None:
        """ACCEPT on a pending standalone cast returns an EnhancedSceneActionResult."""
        req = self._make_pending_standalone_request()

        result = respond_to_action_request(
            action_request=req,
            decision=ConsentDecision.ACCEPT,
        )

        self.assertIsNotNone(result)
        self.assertIsInstance(result, EnhancedSceneActionResult)

    def test_accept_standalone_cast_sets_resolved(self) -> None:
        """ACCEPT sets request status to RESOLVED and populates resolved fields."""
        req = self._make_pending_standalone_request()

        respond_to_action_request(
            action_request=req,
            decision=ConsentDecision.ACCEPT,
        )

        req.refresh_from_db()
        self.assertEqual(req.status, ActionRequestStatus.RESOLVED)
        self.assertIsNotNone(req.resolved_at)
        self.assertIsNotNone(req.resolved_difficulty)

    def test_accept_standalone_cast_creates_outcome_pose(self) -> None:
        """ACCEPT creates a Narrator OUTCOME pose and links it on result_interaction."""
        req = self._make_pending_standalone_request()

        respond_to_action_request(
            action_request=req,
            decision=ConsentDecision.ACCEPT,
        )

        req.refresh_from_db()
        self.assertIsNotNone(req.result_interaction)
        pose = req.result_interaction
        self.assertEqual(pose.mode, InteractionMode.OUTCOME)
        self.assertTrue(pose.persona.is_system)

        # An OUTCOME interaction by a system persona must exist in the scene.
        outcome_poses = Interaction.objects.filter(
            scene=self.scene,
            mode=InteractionMode.OUTCOME,
            persona__is_system=True,
        )
        self.assertTrue(outcome_poses.exists())

    def test_deny_standalone_cast_returns_none(self) -> None:
        """DENY returns None and sets status to DENIED."""
        req = self._make_pending_standalone_request()

        result = respond_to_action_request(
            action_request=req,
            decision=ConsentDecision.DENY,
        )

        self.assertIsNone(result)
        req.refresh_from_db()
        self.assertEqual(req.status, ActionRequestStatus.DENIED)

    def test_deny_standalone_cast_creates_no_outcome_pose(self) -> None:
        """DENY must not create any OUTCOME pose for the scene."""
        req = self._make_pending_standalone_request()
        scene = req.scene

        respond_to_action_request(
            action_request=req,
            decision=ConsentDecision.DENY,
        )

        outcome_poses = Interaction.objects.filter(
            scene=scene,
            mode=InteractionMode.OUTCOME,
        )
        self.assertFalse(outcome_poses.exists())

    def test_accept_standalone_cast_does_not_stamp_soulfray_consent(self) -> None:
        """The consent-accept path's confirm_soulfray_risk=True only bypasses the
        re-halt on a cast the caster already got past - it is not the caster's
        Soulfray consent, which the pending request does not persist (#3573).

        Focused unit test on the derivation: drives the real consent-accept
        resolution but patches ``apply_technique_conditions`` at the point
        ``_resolve_and_pose_cast`` calls it, to read the ``soulfray_consented``
        it was actually handed without depending on a real check roll clearing
        the condition row's ``minimum_success_level`` gate.
        """
        req = self._make_pending_standalone_request()

        with patch("world.scenes.cast_services.apply_technique_conditions") as mock_apply:
            mock_apply.return_value = []
            respond_to_action_request(
                action_request=req,
                decision=ConsentDecision.ACCEPT,
            )

        mock_apply.assert_called_once()
        self.assertFalse(mock_apply.call_args.kwargs["soulfray_consented"])


class TestImmediateCastSoulfrayConsentDerivation(CastScenarioMixin):
    """The immediate (self-cast) path derives soulfray_consented from the caller's
    real confirm_soulfray_risk flag, unlike the consent-accept path (#3573).

    Focused unit test on the derivation (see the class docstring above for why):
    patches ``apply_technique_conditions`` to read the ``soulfray_consented`` it
    was actually handed, rather than depending on a real check roll clearing a
    condition row's ``minimum_success_level`` gate.
    """

    def test_immediate_cast_stamps_consent_from_confirm_soulfray_risk(self) -> None:
        technique = make_benign_castable_technique()
        grant_technique(self.caster, technique)

        with patch("world.scenes.cast_services.apply_technique_conditions") as mock_apply:
            mock_apply.return_value = []
            request_technique_cast(
                scene=self.scene,
                initiator_persona=self.caster,
                target_persona=None,
                technique=technique,
                confirm_soulfray_risk=True,
            )

        mock_apply.assert_called_once()
        self.assertTrue(mock_apply.call_args.kwargs["soulfray_consented"])


class TestImmediateCastThreadRaisesPower(ResonanceCacheIsolationMixin, TestCase):
    """A passive tier-0 INTENSITY_BUMP thread anchored to the cast technique
    raises the cast-level power ledger (#768 Task 7 wiring).

    Real integration: ``request_technique_cast`` (self-cast → immediate path →
    ``_resolve_cast``) builds applicable threads from the caster's sheet and
    feeds them into ``use_technique``. A TECHNIQUE-kind thread targeting the cast
    technique with a tier-0 INTENSITY_BUMP effect must increase the returned
    ``power_ledger.total`` by the scaled bump amount versus an identical cast
    with no thread present.
    """

    def _make_caster_and_technique(self, room_key: str):
        """Return (initiator_persona, technique, scene) ready for a self-cast.

        Caller is responsible for the one-time ``CheckSystemSetupFactory.create()``.
        """
        room = create_object("typeclasses.rooms.Room", key=room_key, nohome=True)
        scene = SceneFactory(room=room)

        initiator = PersonaFactory()
        caster_char = initiator.character_sheet.character
        caster_char.location = room
        CharacterAnimaFactory(character=caster_char.sheet_data, current=20, maximum=30)

        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        CharacterTechniqueFactory(character=initiator.character_sheet, technique=technique)
        return initiator, technique, scene

    def _cast(self, initiator, technique, scene):
        with patch("world.scenes.action_services.accrue"):
            return request_technique_cast(
                scene=scene,
                initiator_persona=initiator,
                technique=technique,
            )

    def test_thread_intensity_bump_raises_power_ledger_total(self) -> None:
        bump = 5
        CheckSystemSetupFactory.create()

        # Baseline caster — no thread.
        base_initiator, base_technique, base_scene = self._make_caster_and_technique(
            "Baseline Cast Room"
        )
        base_cast = self._cast(base_initiator, base_technique, base_scene)
        self.assertIsNotNone(base_cast.power_ledger)
        baseline_total = base_cast.power_ledger.total

        # Threaded caster — a tier-0 INTENSITY_BUMP thread on the cast technique.
        initiator, technique, scene = self._make_caster_and_technique("Threaded Cast Room")
        resonance = ResonanceFactory()
        ThreadFactory(
            owner=initiator.character_sheet,
            resonance=resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=technique,
            level=0,
        )
        ThreadPullEffectFactory(
            as_intensity_bump=True,
            target_kind=TargetKind.TECHNIQUE,
            resonance=resonance,
            tier=0,
            intensity_bump_amount=bump,
        )

        threaded_cast = self._cast(initiator, technique, scene)
        self.assertIsNotNone(threaded_cast.power_ledger)
        threaded_total = threaded_cast.power_ledger.total

        self.assertEqual(
            threaded_total,
            baseline_total + bump,
            "Passive tier-0 INTENSITY_BUMP thread should raise cast power by its bump amount.",
        )


class TestCastPullThroughCastServices(CastScenarioMixin):
    """cast_pull threading (#854): immediate charge, benign persistence, consent fizzle.

    A declared pull on an immediate cast charges resonance in-line through
    ``use_technique``. On a benign (consent-gated) cast the declaration is
    persisted as a ``SceneActionPullDeclaration`` and only charged when the
    target accepts; if the committed resonance is no longer payable at accept
    time, the cast still resolves but the pull fizzles with a narration note.
    """

    PULL_TIER = 2
    PULL_RESONANCE_COST = 3
    STARTING_BALANCE = 10

    def _make_pull_fixture(self, *, hostile: bool = False):
        """Build technique + TECHNIQUE-anchored thread + balance + tier cost + pull.

        Returns (technique, character_resonance, pull). Fresh rows per test so
        balance mutations cannot leak across tests via the identity map.
        """
        technique, character_resonance, _resonance, thread = make_cast_pull_fixture(
            self.caster.character_sheet,
            hostile=hostile,
            tier=self.PULL_TIER,
            resonance_cost=self.PULL_RESONANCE_COST,
            starting_balance=self.STARTING_BALANCE,
        )
        grant_technique(self.caster, technique)
        pull = CastPullDeclaration(tier=self.PULL_TIER, threads=(thread,))
        return technique, character_resonance, pull

    def test_immediate_cast_with_pull_charges_resonance(self) -> None:
        """A self-cast with a declared pull debits the resonance balance in-line."""
        technique, character_resonance, pull = self._make_pull_fixture()

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            technique=technique,
            cast_pull=pull,
        )

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        character_resonance.refresh_from_db()
        self.assertEqual(
            character_resonance.balance,
            self.STARTING_BALANCE - self.PULL_RESONANCE_COST,
        )

    def test_benign_cast_with_pull_persists_declaration(self) -> None:
        """A benign cast at another PC persists the declaration without charging."""
        technique, character_resonance, pull = self._make_pull_fixture()

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            cast_pull=pull,
        )

        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)
        declaration = cast.request.pull_declaration
        self.assertEqual(declaration.tier, self.PULL_TIER)
        self.assertEqual(list(declaration.threads.all()), list(pull.threads))
        character_resonance.refresh_from_db()
        self.assertEqual(character_resonance.balance, self.STARTING_BALANCE)

    def test_consent_accept_honors_persisted_pull(self) -> None:
        """Accepting a benign cast charges the persisted pull and resolves the request."""
        technique, character_resonance, pull = self._make_pull_fixture()
        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            cast_pull=pull,
        )

        resolve_accepted_cast(cast.request)

        cast.request.refresh_from_db()
        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        character_resonance.refresh_from_db()
        self.assertEqual(
            character_resonance.balance,
            self.STARTING_BALANCE - self.PULL_RESONANCE_COST,
        )

    def test_consent_accept_charges_the_stored_non_leading_payer(self) -> None:
        """A cast request stores the picked payer; accepting debits that resonance (#5123)."""
        technique, character_resonance, pull = self._make_pull_fixture()
        other = ResonanceFactory()
        paying = CharacterResonanceFactory(
            character_sheet=self.caster.character_sheet,
            resonance=other,
            balance=self.STARTING_BALANCE,
            lifetime_earned=self.STARTING_BALANCE,
        )
        pull = CastPullDeclaration(
            tier=pull.tier, threads=pull.threads, payers={pull.threads[0].pk: other}
        )
        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            cast_pull=pull,
        )

        resolve_accepted_cast(cast.request)

        character_resonance.refresh_from_db()
        paying.refresh_from_db()
        self.assertEqual(character_resonance.balance, self.STARTING_BALANCE)
        self.assertEqual(paying.balance, self.STARTING_BALANCE - self.PULL_RESONANCE_COST)

    def test_consent_accept_fizzles_unaffordable_pull(self) -> None:
        """If the committed resonance is gone at accept time, the cast resolves pull-less."""
        technique, character_resonance, pull = self._make_pull_fixture()
        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            cast_pull=pull,
        )

        character_resonance.balance = 0
        character_resonance.save(update_fields=["balance"])

        resolve_accepted_cast(cast.request)

        cast.request.refresh_from_db()
        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        character_resonance.refresh_from_db()
        self.assertEqual(character_resonance.balance, 0)
        self.assertIn("fizzles", cast.request.result_interaction.content)

    def test_consent_accept_fizzles_when_all_threads_retired(self) -> None:
        """If the pulled thread is retired before accept, the cast resolves pull-less."""
        technique, character_resonance, pull = self._make_pull_fixture()
        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            cast_pull=pull,
        )

        # Retire the thread so it is excluded from re-check at accept time.
        thread = pull.threads[0]
        thread.retired_at = timezone.now()
        thread.save(update_fields=["retired_at"])

        resolve_accepted_cast(cast.request)

        cast.request.refresh_from_db()
        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        character_resonance.refresh_from_db()
        self.assertEqual(character_resonance.balance, self.STARTING_BALANCE)
        self.assertIn("fizzles", cast.request.result_interaction.content)

    @tag("regression")
    def test_consent_accept_fizzles_on_charge_time_magic_error(self) -> None:
        """Regression for #5363. A pull that passes the preview but fails at charge time
        fizzles, never errors, and the note names the refusal's own reason (it used to say
        the pull's resonance was spent, which was false).

        A TRAIT-anchored thread passes declaration-time validation (owned, active,
        resonance-matched) and the affordability preview, but the cast's
        PullActionContext carries only involved_techniques, so the anchor-in-action
        check inside spend_resonance_for_pull raises a MagicError at charge time.
        The consent accept must degrade to the fizzle path, not surface the error.
        """
        technique, character_resonance, pull = self._make_pull_fixture()
        trait_thread = ThreadFactory(
            owner=self.caster.character_sheet,
            resonance=pull.resonances[0],
            level=0,
        )
        trait_pull = CastPullDeclaration(
            tier=self.PULL_TIER,
            threads=(trait_thread,),
        )
        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=technique,
            cast_pull=trait_pull,
        )

        resolve_accepted_cast(cast.request)

        cast.request.refresh_from_db()
        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        character_resonance.refresh_from_db()
        self.assertEqual(character_resonance.balance, self.STARTING_BALANCE)
        self.assertIn(
            "This thread is tied to a skill or stat this roll does not use.",
            cast.request.result_interaction.content,
        )
        self.assertNotIn("spent", cast.request.result_interaction.content)

    def test_hostile_cast_with_pull_raises(self) -> None:
        """Declaring a pull on a hostile cast is rejected before any row is written."""
        technique, _character_resonance, pull = self._make_pull_fixture(hostile=True)

        with self.assertRaises(ValidationError):
            request_technique_cast(
                scene=self.scene,
                initiator_persona=self.caster,
                target_persona=self.target,
                technique=technique,
                cast_pull=pull,
            )

        self.assertFalse(SceneActionRequest.objects.exists())


class HostileCastRiskGateTests(CastScenarioMixin):
    """The #777 risk gate on hostile standalone casts.

    A hostile cast that would pull an unacknowledged target into a high-risk
    (EXTREME/LETHAL) encounter becomes a PENDING consent request instead of
    feeding combat immediately. Accepting seeds/feeds the encounter and records
    the target's risk acknowledgement; denying leaves them out of combat.
    """

    scene: Scene

    def _make_encounter(self, risk_level: str) -> CombatEncounter:
        """A feedable (BETWEEN_ROUNDS) encounter in the test scene at *risk_level*."""
        return CombatEncounter.objects.create(
            room=self.scene.room,
            scene=self.scene,
            status=RoundStatus.BETWEEN_ROUNDS,
            risk_level=risk_level,
            encounter_type=EncounterType.PARTY_COMBAT,
        )

    def _cast_hostile(self) -> CastResult:
        """Caster fires a known hostile (damage) technique at the target persona."""
        self.technique = make_hostile_castable_technique()
        grant_technique(self.caster, self.technique)
        return request_technique_cast(
            scene=self.scene,
            initiator_persona=self.caster,
            target_persona=self.target,
            technique=self.technique,
        )

    def test_hostile_cast_into_lethal_encounter_goes_pending(self) -> None:
        """LETHAL encounter + uninvolved target → PENDING request, combat untouched."""
        encounter = self._make_encounter(RiskLevel.LETHAL)

        cast = self._cast_hostile()

        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)
        self.assertIsNone(cast.encounter)
        self.assertFalse(
            CombatOpponent.objects.filter(
                encounter=encounter,
                objectdb=self.target.character_sheet.character,
            ).exists()
        )
        self.assertFalse(
            CombatParticipant.objects.filter(
                encounter=encounter,
                character_sheet=self.caster.character_sheet,
            ).exists()
        )
        self.assertFalse(EncounterRiskAcknowledgement.objects.filter(encounter=encounter).exists())
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, RoundStatus.BETWEEN_ROUNDS)

    def test_hostile_cast_into_extreme_encounter_goes_pending(self) -> None:
        """EXTREME gates too — the gate set is {EXTREME, LETHAL}."""
        self._make_encounter(RiskLevel.EXTREME)

        cast = self._cast_hostile()

        self.assertEqual(cast.request.status, ActionRequestStatus.PENDING)
        self.assertIsNone(cast.encounter)

    def test_hostile_cast_into_moderate_encounter_resolves_immediately(self) -> None:
        """MODERATE encounter requires no acknowledgement → immediate feed (#772 behavior)."""
        encounter = self._make_encounter(RiskLevel.MODERATE)

        cast = self._cast_hostile()

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        self.assertIsNotNone(cast.encounter)
        self.assertEqual(cast.encounter.pk, encounter.pk)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, RoundStatus.DECLARING)

    def test_accept_resolves_hostile_request_into_combat(self) -> None:
        """ACCEPT on the gated request seeds combat and records both acknowledgements."""
        encounter = self._make_encounter(RiskLevel.LETHAL)
        cast = self._cast_hostile()
        req = cast.request

        result = respond_to_action_request(
            action_request=req,
            decision=ConsentDecision.ACCEPT,
        )

        self.assertIsNone(result)
        req.refresh_from_db()
        self.assertEqual(req.status, ActionRequestStatus.RESOLVED)
        self.assertIsNotNone(req.resolved_at)

        participant = CombatParticipant.objects.get(
            encounter=encounter,
            character_sheet=self.caster.character_sheet,
        )
        self.assertEqual(participant.status, ParticipantStatus.ACTIVE)

        opponent = CombatOpponent.objects.get(
            encounter=encounter,
            objectdb=self.target.character_sheet.character,
        )
        self.assertEqual(opponent.status, OpponentStatus.ACTIVE)

        for sheet in (self.caster.character_sheet, self.target.character_sheet):
            self.assertTrue(
                EncounterRiskAcknowledgement.objects.filter(
                    encounter=encounter,
                    character_sheet=sheet,
                ).exists(),
                f"Missing risk acknowledgement for {sheet}",
            )

        encounter.refresh_from_db()
        action = CombatRoundAction.objects.get(
            participant=participant,
            round_number=encounter.round_number,
        )
        self.assertEqual(action.focused_action, self.technique)

    def test_deny_leaves_target_out_of_combat(self) -> None:
        """DENY marks the request DENIED; no opponent row, no acknowledgement."""
        encounter = self._make_encounter(RiskLevel.LETHAL)
        cast = self._cast_hostile()

        result = respond_to_action_request(
            action_request=cast.request,
            decision=ConsentDecision.DENY,
        )

        self.assertIsNone(result)
        cast.request.refresh_from_db()
        self.assertEqual(cast.request.status, ActionRequestStatus.DENIED)
        self.assertFalse(
            CombatOpponent.objects.filter(
                encounter=encounter,
                objectdb=self.target.character_sheet.character,
            ).exists()
        )
        self.assertFalse(
            EncounterRiskAcknowledgement.objects.filter(
                encounter=encounter,
                character_sheet=self.target.character_sheet,
            ).exists()
        )

    def test_repeat_hostile_cast_at_acknowledged_target_skips_gate(self) -> None:
        """A target with an acknowledgement on record is not gated again."""
        encounter = self._make_encounter(RiskLevel.LETHAL)
        acknowledge_encounter_risk(encounter, self.target.character_sheet)

        cast = self._cast_hostile()

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        self.assertIsNotNone(cast.encounter)
        self.assertEqual(cast.encounter.pk, encounter.pk)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, RoundStatus.DECLARING)


class TestCastPullCourtRegardModulationE2E(CastScenarioMixin):
    """#1831 Task 5b: Court regard pull-modulation activates on the real cast path.

    ``use_technique`` gained a ``pull_target`` param (decoupled from ``targets``, which
    also drives TECHNIQUE_AFFECTED reactive events). This proves the two production
    non-combat callers actually wire it: driving a real benign cast at another PC
    through ``request_technique_cast`` -> ``_resolve_cast`` -> ``use_technique`` with a
    COVENANT_ROLE pull declared, a Court leader's signed regard for the live cast
    target amplifies the NEUTRAL FLAT_BONUS pull-effect — not just when
    ``_charge_cast_pull`` is called directly (see ``test_pull_cast_target.py``).
    """

    PULL_TIER = 1

    def setUp(self) -> None:
        super().setUp()
        self.resonance = ResonanceFactory()
        self.leader_sheet = CharacterSheetFactory()
        self.covenant = CovenantFactory(
            covenant_type=CovenantType.COURT,
            leader=self.leader_sheet,
        )
        self.role = CovenantRoleFactory(covenant_type=CovenantType.COURT)
        ThreadPullCostFactory(tier=self.PULL_TIER, resonance_cost=1, anima_per_thread=0)
        ThreadPullEffectFactory(
            target_kind=TargetKind.COVENANT_ROLE,
            resonance=self.resonance,
            tier=self.PULL_TIER,
            min_thread_level=0,
            effect_kind=EffectKind.FLAT_BONUS,
            flat_bonus_amount=10,
            regard_polarity=RegardPolarity.NEUTRAL,
        )

    def _cast_against(self, target_persona: Persona) -> int:
        """Cast a benign technique from a fresh engaged Court servant at *target_persona*.

        Returns the resolved check's ``total_points`` — deterministic (unlike the
        graded outcome roll), it folds in the pull's FLAT_BONUS via ``extra_modifiers``,
        so a strictly higher value proves the amplified pull reached the check.
        """
        servant = PersonaFactory()
        CharacterAnimaFactory(character=servant.character_sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=servant.character_sheet,
            health=50,
            max_health=50,
            base_max_health=50,
        )
        CharacterCovenantRoleFactory(
            character_sheet=servant.character_sheet,
            covenant=self.covenant,
            covenant_role=self.role,
            engaged=True,
        )
        thread = ThreadFactory(
            owner=servant.character_sheet,
            resonance=self.resonance,
            target_kind=TargetKind.COVENANT_ROLE,
            target_covenant_role=self.role,
            target_trait=None,
        )
        CharacterResonanceFactory(
            character_sheet=servant.character_sheet, resonance=self.resonance, balance=20
        )
        technique = make_benign_castable_technique()
        # ALLY relationship (so it can target another PC at all — the SELF fallback
        # would otherwise reject an other-PC target) without alters_behavior, so
        # cast_requires_consent stays False and the cast resolves immediately
        # instead of routing to the PENDING consent path.
        TechniqueAppliedConditionFactory(
            technique=technique,
            target_kind=ConditionTargetKind.ALLY,
        )
        grant_technique(servant, technique)
        cast_pull = CastPullDeclaration(tier=self.PULL_TIER, threads=(thread,))

        cast = request_technique_cast(
            scene=self.scene,
            initiator_persona=servant,
            target_persona=target_persona,
            technique=technique,
            cast_pull=cast_pull,
        )

        self.assertEqual(cast.request.status, ActionRequestStatus.RESOLVED)
        assert cast.result is not None
        assert cast.result.action_resolution.main_result is not None
        return cast.result.action_resolution.main_result.check_result.total_points

    def test_regarded_target_amplifies_pull_through_real_cast_path(self) -> None:
        """A Court leader's regard for the live cast target amplifies the pull's
        FLAT_BONUS through request_technique_cast — the real production entrypoint —
        not merely when _charge_cast_pull is invoked directly."""
        indifferent_target = PersonaFactory()
        CharacterVitals.objects.create(
            character_sheet=indifferent_target.character_sheet,
            health=50,
            max_health=50,
            base_max_health=50,
        )
        baseline_points = self._cast_against(indifferent_target)

        regarded_target = PersonaFactory()
        CharacterVitals.objects.create(
            character_sheet=regarded_target.character_sheet,
            health=50,
            max_health=50,
            base_max_health=50,
        )
        NpcRegardFactory(
            holder_persona=active_persona_for_sheet(self.leader_sheet),
            target_persona=active_persona_for_sheet(regarded_target.character_sheet),
            value=500,
        )
        amplified_points = self._cast_against(regarded_target)

        self.assertGreater(
            amplified_points,
            baseline_points,
            "Court leader's regard for the live cast target must amplify the "
            "NEUTRAL COVENANT_ROLE pull's FLAT_BONUS through the production "
            "request_technique_cast -> _resolve_cast -> use_technique path.",
        )
