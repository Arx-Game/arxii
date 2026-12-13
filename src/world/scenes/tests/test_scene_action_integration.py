"""Integration tests for the full scene action flow.

Exercises the complete pipeline: create request → consent → check resolution →
interaction creation, using real factories (no mocks) for the check system.
"""

from unittest.mock import patch

from django.test import TestCase

from actions.models import ActionEnhancement
from evennia_extensions.factories import AccountFactory
from world.checks.factories import create_consent_tagged_social_action_templates
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueFactory,
)
from world.npc_services.models import NPCStanding
from world.progression.seeds import seed_social_engagement_kudos_category
from world.scenes.action_constants import (
    ActionRequestStatus,
    ConsentDecision,
    DifficultyChoice,
)
from world.scenes.action_services import create_action_request, respond_to_action_request
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.models import InteractionTargetPersona
from world.scenes.place_models import InteractionReceiver
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckSystemSetupFactory,
    ensure_level_ladder,
)
from world.traits.models import CharacterTraitValue, Trait


def _make_pc(persona) -> None:
    """Wire an existing PersonaFactory-built persona to a real player account.

    ``PersonaFactory`` leaves the underlying character without ``db_account``,
    which ``_persona_is_npc`` reads as NPC — since #2214, that makes
    ``create_action_request`` auto-resolve the request immediately instead of
    leaving it PENDING. These tests exercise the explicit consent (accept/deny)
    flow via a manual ``respond_to_action_request`` call, so the target must be
    a genuine PC to stay PENDING until the test responds itself. The initiator is
    wired the same way: these tests model PC-on-PC play, and an unheld initiator
    reads as a story NPC acting on a PC (#4418). Mirrors
    ``test_action_services.py``'s ``_make_pc_persona()`` pattern, applied to an
    already-built persona rather than a fresh one.
    """
    character = persona.character_sheet.character
    character.db_account = AccountFactory()
    character.save(update_fields=["db_account"])


class _BaseActionIntegrationTest(TestCase):
    """Base class that mocks accrue for all action integration tests."""

    def setUp(self) -> None:
        """Mock accrue for all tests in this class."""
        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.mock_accrue = self.accrue_patcher.start()
        # A PC-on-PC accept accrues good-sport credit, which reads this row (#4418).
        seed_social_engagement_kudos_category()

    def tearDown(self) -> None:
        """Stop mocking accrue."""
        self.accrue_patcher.stop()


class TestSceneActionIntegration(_BaseActionIntegrationTest):
    """Full pipeline: request → consent → real check → interaction."""

    @classmethod
    def setUpTestData(cls) -> None:
        # Check system: outcomes, charts, ranks
        CheckSystemSetupFactory.create()
        ensure_level_ladder()

        # Social action templates + check types + trait weights (creates stat traits too)
        templates = create_consent_tagged_social_action_templates()
        cls.intimidate_template = next(t for t in templates if t.name == "Intimidate")
        cls.persuade_template = next(t for t in templates if t.name == "Persuade")
        cls.perform_template = next(t for t in templates if t.name == "Perform")

        # Scene + personas with characters
        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        _make_pc(cls.initiator)
        cls.target = PersonaFactory()

        # Give the initiator character some presence so checks aren't all zero
        presence_trait = Trait.objects.get(name="presence")
        CharacterTraitValue.objects.create(
            character=cls.initiator.character_sheet,
            trait=presence_trait,
            value=30,
        )

    def _persuade(self, aim="open the gate"):
        return create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="persuade",
            aim=aim,
        )

    def test_persuasion_preserves_consent_and_closes_without_payout_on_denial(self):
        from world.scenes.action_models import PersuasionContest

        _make_pc(self.target)
        opening = self._persuade()
        with force_check_outcome(CheckOutcomeFactory(success_level=1)):
            result = respond_to_action_request(
                action_request=opening, decision=ConsentDecision.ACCEPT
            )
        self.assertEqual(result.progress["value"], 1)
        self.assertIsNone(result.disposition_message)
        self.assertIsNone(
            respond_to_action_request(action_request=opening, decision=ConsentDecision.ACCEPT)
        )
        continued = self._persuade()
        self.assertEqual(continued.pk, opening.pk)
        respond_to_action_request(action_request=continued, decision=ConsentDecision.DENY)
        self.assertIsNotNone(PersuasionContest.objects.get(opening_request=opening).closed_at)

    def test_changed_aim_requires_a_new_answer(self):
        from world.scenes.action_models import PersuasionContest

        _make_pc(self.target)
        opening = self._persuade()
        with force_check_outcome(CheckOutcomeFactory(success_level=1)):
            respond_to_action_request(action_request=opening, decision=ConsentDecision.ACCEPT)
        changed = self._persuade("leave town")
        self.assertNotEqual(changed.pk, opening.pk)
        self.assertEqual(changed.status, ActionRequestStatus.PENDING)
        self.assertIsNotNone(PersuasionContest.objects.get(opening_request=opening).closed_at)

    def test_persuasion_only_pays_at_the_edge(self):
        from datetime import timedelta

        from django.core.exceptions import ValidationError
        from django.utils import timezone

        # Both attempts roll: force_check_outcome forces only the first, and a dice roll
        # on the second would sometimes move the contest back.
        with (
            force_every_check_outcome(CheckOutcomeFactory(success_level=1)),
            patch("world.scenes.action_services._maybe_fire_decisive") as decisive,
        ):
            opening = self._persuade()
            self.assertFalse(NPCStanding.objects.filter(npc_persona=self.target).exists())
            decisive.assert_not_called()
            with self.assertRaises(ValidationError):
                self._persuade()
            with patch(
                "django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=61)
            ):
                continued = self._persuade()
            self.assertEqual(continued.pk, opening.pk)
            self.assertEqual(continued._auto_resolve_result.progress["stage"], "Acceptance")
            decisive.assert_called_once()

    def test_deny_flow(self) -> None:
        """Deny produces no result and no interaction."""
        _make_pc(self.target)  # PC target: exercises the explicit deny path.
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="intimidate",
        )
        request.action_template = self.intimidate_template
        request.save(update_fields=["action_template"])

        result = respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.DENY,
        )

        assert result is None
        request.refresh_from_db()
        assert request.status == ActionRequestStatus.DENIED
        assert request.result_interaction is None

    def test_accept_resolves_with_real_check(self) -> None:
        """Accept runs perform_check against real traits and produces an interaction."""
        _make_pc(self.target)  # PC target: exercises the explicit accept path.
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="intimidate",
        )
        request.action_template = self.intimidate_template
        request.save(update_fields=["action_template"])

        result = respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
        )

        assert result is not None
        assert result.action_key == "intimidate"
        # full pipeline ran — action_resolution is populated
        assert result.action_resolution is not None
        assert result.action_resolution.main_result is not None
        assert result.technique_result is None  # no technique

        # Interaction was created
        request.refresh_from_db()
        assert request.status == ActionRequestStatus.RESOLVED
        assert request.result_interaction is not None

        # The room heard the row: its target is a target persona, and no receiver row makes
        # the feed treat it as directed.
        interaction = request.result_interaction
        targets = InteractionTargetPersona.objects.filter(interaction=interaction)
        assert targets.filter(persona=self.target).exists()
        assert not InteractionReceiver.objects.filter(interaction=interaction).exists()

    def test_hard_difficulty_affects_check(self) -> None:
        """The defender's plausibility band at consent maps to a higher target difficulty."""
        # PC target: the defender authors difficulty at consent, which requires
        # the request to still be PENDING when this test calls respond_to_action_request.
        _make_pc(self.target)
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="persuade",
        )
        request.action_template = self.persuade_template
        request.save(update_fields=["action_template"])

        # Difficulty is authored by the DEFENDER at consent, not the initiator at dispatch.
        result = respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
            difficulty=DifficultyChoice.HARD,
        )

        assert result is not None
        request.refresh_from_db()
        # Hard at level 1 on the standard ladder is 26 points.
        assert request.resolved_difficulty == 26

    def test_accept_resolves_with_disposition_message_for_npc_target(self) -> None:
        """Accepting against a persona-bearing NPC target moves real disposition.

        Forces the check outcome to a deterministic success_level=5 (mirroring
        ``SocialAffectionDeltaTest.test_persuade_success_moves_durable_affection``
        in ``world/npc_services/tests/test_social_affection_delta.py``) so the
        assertions below are genuinely load-bearing on the #2158 wiring
        (``_resolve_action_against_persona`` actually calling
        ``apply_social_disposition_delta``) — unlike a bare ``hasattr`` check,
        which would pass identically even if that wiring were deleted, since
        ``disposition_message`` is a dataclass field with ``default=None``.
        """
        pc_persona = self.initiator.character_sheet.primary_persona
        self.assertFalse(
            NPCStanding.objects.filter(persona=pc_persona, npc_persona=self.target).exists()
        )

        # #2214: target_persona is an NPC (PersonaFactory default has no account), so
        # create_action_request now auto-resolves it immediately at creation time —
        # there is no later PENDING->accept step to force the outcome on. Wrap the
        # creation call itself in force_check_outcome, and read the result from the
        # transient _auto_resolve_result attribute create_action_request stashes.
        success = CheckOutcomeFactory(name="Social Success", success_level=5)
        with force_check_outcome(success):
            request = create_action_request(
                scene=self.scene,
                initiator_persona=self.initiator,
                target_persona=self.target,  # PersonaFactory default has no account -> NPC
                action_key="persuade",
            )

        result = request._auto_resolve_result

        assert result is not None
        assert result.disposition_message is not None
        assert "warms considerably" in result.disposition_message

        standing = NPCStanding.objects.get(persona=pc_persona, npc_persona=self.target)
        assert standing.affection == 5

    def test_request_without_template_raises(self) -> None:
        """A request whose action_key resolves no ActionTemplate still raises ValueError.

        ``create_action_request`` now auto-resolves ``action_template`` from a
        registry social action's ``template_name`` (#1172), so a registered key
        like ``intimidate`` is no longer template-less. An unregistered key has no
        template, so the consent resolution guard must still reject it.
        """
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="unregistered_action",
        )
        self.assertIsNone(request.action_template_id)

        with self.assertRaises(ValueError):
            respond_to_action_request(
                action_request=request,
                decision=ConsentDecision.ACCEPT,
            )


class TestTechniqueEnhancementValidation(_BaseActionIntegrationTest):
    """Validate technique attachment to action requests."""

    @classmethod
    def setUpTestData(cls) -> None:
        CheckSystemSetupFactory.create()
        templates = create_consent_tagged_social_action_templates()
        cls.flirt_template = next(t for t in templates if t.name == "Flirt")

        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        _make_pc(cls.initiator)
        cls.target = PersonaFactory()
        # PC target: these tests validate technique attachment/rejection at creation
        # time, not resolution — an NPC target would auto-resolve at creation (#2214)
        # and attempt to actually run the (here unconfigured) technique pipeline.
        _make_pc(cls.target)

        # PersonaFactory ensures a CharacterSheet exists for its character.
        cls.initiator_sheet = cls.initiator.character_sheet
        cls.technique = TechniqueFactory(name="Mesmerizing Gaze")
        CharacterTechniqueFactory(
            character=cls.initiator_sheet,
            technique=cls.technique,
        )

    def test_create_request_with_valid_technique(self) -> None:
        """Technique is stored when ActionEnhancement exists and character knows it."""

        ActionEnhancement.objects.create(
            base_action_key="flirt",
            variant_name="Enchanted Flirt",
            source_type="technique",
            technique=self.technique,
        )
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="flirt",
            technique=self.technique,
        )
        assert request.technique == self.technique

    def test_create_request_rejects_technique_without_enhancement(self) -> None:
        """Technique rejected when no ActionEnhancement record exists."""
        from django.core.exceptions import ValidationError

        rogue_technique = TechniqueFactory(name="Teleportation")
        CharacterTechniqueFactory(character=self.initiator_sheet, technique=rogue_technique)
        with self.assertRaises(ValidationError):
            create_action_request(
                scene=self.scene,
                initiator_persona=self.initiator,
                target_persona=self.target,
                action_key="flirt",
                technique=rogue_technique,
            )

    def test_create_request_rejects_unknown_technique(self) -> None:
        """Technique rejected when character doesn't know it."""
        from django.core.exceptions import ValidationError

        from world.magic.factories import TechniqueFactory

        unknown_technique = TechniqueFactory(name="Unknown Spell")
        ActionEnhancement.objects.create(
            base_action_key="flirt",
            variant_name="Unknown Flirt",
            source_type="technique",
            technique=unknown_technique,
        )
        with self.assertRaises(ValidationError):
            create_action_request(
                scene=self.scene,
                initiator_persona=self.initiator,
                target_persona=self.target,
                action_key="flirt",
                technique=unknown_technique,
            )


class TestMundaneActionConsequences(_BaseActionIntegrationTest):
    """Mundane social actions now apply consequences via full pipeline."""

    @classmethod
    def setUpTestData(cls) -> None:
        CheckSystemSetupFactory.create()
        templates = create_consent_tagged_social_action_templates()
        cls.flirt_template = next(t for t in templates if t.name == "Flirt")

        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        _make_pc(cls.initiator)
        cls.target = PersonaFactory()
        # PC target: this test drives the explicit accept flow, expecting the
        # request to still be PENDING after creation (#2214 — an NPC target would
        # auto-resolve at creation, and the later respond_to_action_request call
        # would just return None).
        _make_pc(cls.target)

        presence_trait = Trait.objects.get(name="presence")
        CharacterTraitValue.objects.create(
            character=cls.initiator.character_sheet,
            trait=presence_trait,
            value=30,
        )

    def test_mundane_flirt_uses_full_pipeline(self) -> None:
        """Full pipeline returns EnhancedSceneActionResult."""
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="flirt",
        )
        request.action_template = self.flirt_template
        request.save(update_fields=["action_template"])

        result = respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
        )

        assert result is not None
        assert result.action_resolution is not None
        assert result.technique_result is None  # no technique


class TestEnhancedActionResolution(_BaseActionIntegrationTest):
    """Technique-enhanced social actions run use_technique wrapping full pipeline."""

    @classmethod
    def setUpTestData(cls) -> None:
        CheckSystemSetupFactory.create()
        templates = create_consent_tagged_social_action_templates()
        cls.flirt_template = next(t for t in templates if t.name == "Flirt")

        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        _make_pc(cls.initiator)
        cls.target = PersonaFactory()
        # PC target: these tests drive the explicit accept flow, expecting the
        # request to still be PENDING after creation (#2214 — an NPC target would
        # auto-resolve at creation, and the later respond_to_action_request call
        # would just return None).
        _make_pc(cls.target)

        from world.magic.factories import (
            CharacterTechniqueFactory,
            TechniqueFactory,
        )

        # intensity=15 overrides the social safety bonus (10) so effective_cost > 0:
        # runtime_control = control(1) + social_safety(10) = 11
        # runtime_intensity = 15; control_delta = 11 - 15 = -4
        # effective_cost = max(anima_cost(5) - (-4), 0) = 9
        cls.technique = TechniqueFactory(
            name="Mesmerizing Gaze",
            intensity=15,
            control=1,
            anima_cost=5,
        )

        initiator_sheet = cls.initiator.character_sheet
        CharacterTechniqueFactory(
            character=initiator_sheet,
            technique=cls.technique,
        )
        CharacterAnimaFactory(
            character=cls.initiator.character_sheet,
            current=20,
            maximum=30,
        )

        ActionEnhancement.objects.create(
            base_action_key="flirt",
            variant_name="Enchanted Flirt",
            source_type="technique",
            technique=cls.technique,
        )

        presence_trait = Trait.objects.get(name="presence")
        CharacterTraitValue.objects.create(
            character=cls.initiator.character_sheet,
            trait=presence_trait,
            value=30,
        )

    def test_enhanced_action_deducts_anima(self) -> None:
        """Technique-enhanced action deducts anima cost."""
        from world.magic.models import CharacterAnima

        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="flirt",
            technique=self.technique,
        )
        request.action_template = self.flirt_template
        request.save(update_fields=["action_template"])

        result = respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
        )

        assert result is not None
        assert result.technique_result is not None
        assert result.technique_result.confirmed is True
        assert result.technique_result.anima_cost is not None

        anima = CharacterAnima.objects.get(character=self.initiator.character_sheet)
        assert anima.current < 20

    def test_enhanced_action_includes_action_resolution(self) -> None:
        """Enhanced action also resolves the social action."""
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="flirt",
            technique=self.technique,
        )
        request.action_template = self.flirt_template
        request.save(update_fields=["action_template"])

        result = respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
        )

        assert result is not None
        assert result.action_resolution is not None
        assert result.action_resolution.main_result is not None
        assert result.action_key == "flirt"

    def test_enhanced_action_creates_interaction_with_technique(self) -> None:
        """Enhanced action records interaction mentioning technique."""
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="flirt",
            technique=self.technique,
        )
        request.action_template = self.flirt_template
        request.save(update_fields=["action_template"])

        respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
        )

        request.refresh_from_db()
        assert request.result_interaction is not None
        assert request.status == ActionRequestStatus.RESOLVED
        assert self.technique.name in request.result_interaction.content
