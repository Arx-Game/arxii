"""End-to-end pipeline tests for technique-enhanced social actions.

Test structure:
  SocialMagicConsequenceTests    — full pipeline: anima deducted, condition on target
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from integration_tests.game_content.characters import CharacterContent
from integration_tests.game_content.social import SocialContent
from world.conditions.services import has_condition
from world.progression.seeds import seed_social_engagement_kudos_category
from world.scenes.action_constants import ConsentDecision
from world.scenes.action_services import create_action_request, respond_to_action_request
from world.scenes.factories import SceneFactory
from world.seeds.game_content.magic import MagicContent


class SocialMagicConsequenceTests(TestCase):
    """Full pipeline: technique-enhanced action deducts anima and applies condition to target."""

    @classmethod
    def setUpTestData(cls) -> None:
        # A PC-on-PC accept accrues good-sport credit, which reads this row (#4418).
        seed_social_engagement_kudos_category()
        cls.content = SocialContent.create_all()
        cls.magic = MagicContent.create_all()
        cls.scene = SceneFactory()
        cls.initiator_char, cls.initiator_persona = CharacterContent.create_base_social_character(
            name="Corvus"
        )
        cls.target_char, cls.target_persona = CharacterContent.create_base_social_character(
            name="Wren"
        )
        # Wire a real controlling account so _persona_is_npc reads this as a PC
        # (#2214) — these tests drive an explicit create-then-accept flow via
        # respond_to_action_request and must stay PENDING until that call runs,
        # not auto-resolve inside create_action_request itself.
        cls.target_char.db_account = AccountFactory()
        cls.target_char.save(update_fields=["db_account"])
        # Corvus is a PC too: an unheld initiator reads as a story NPC acting on a PC,
        # which this PC-on-PC pipeline does not model (#4418).
        cls.initiator_char.db_account = AccountFactory()
        cls.initiator_char.save(update_fields=["db_account"])
        MagicContent.grant_techniques_to_character(
            cls.initiator_char, list(cls.magic.techniques.values())
        )

    def _accept_enhanced_action(self, action_key: str) -> None:
        """Create and accept a technique-enhanced action request."""
        template = self.content.templates[action_key]
        technique = self.magic.techniques[action_key]
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator_persona,
            target_persona=self.target_persona,
            action_key=action_key,
            technique=technique,
        )
        request.action_template = template
        request.save(update_fields=["action_template"])
        respond_to_action_request(
            action_request=request,
            decision=ConsentDecision.ACCEPT,
        )

    def test_enhanced_intimidate_applies_shaken_to_target(self) -> None:
        """Technique-enhanced Intimidate applies Shaken to TARGET, not initiator."""
        condition = self.content.conditions["Shaken"]
        # Roll 90 → Success on diff=1 chart (Success: 86-100)
        with patch("world.checks.services.random.randint", return_value=90):
            self._accept_enhanced_action("intimidate")

        assert has_condition(self.target_char, condition), "Target should have Shaken"
        assert not has_condition(self.initiator_char, condition), "Initiator should not have Shaken"

    def test_enhanced_action_deducts_anima_from_initiator(self) -> None:
        """Technique use deducts anima from the initiator's pool."""
        # Intensity at her control plus the unengaged social-safety bonus of 10, so the seeded
        # multiplier at gap 0 is 1 and the cast is not free.
        technique = self.magic.techniques["persuade"]
        technique.intensity = technique.control + 10
        technique.save(update_fields=["intensity"])
        anima_before = self.initiator_char.anima.current
        with patch("world.checks.services.random.randint", return_value=90):
            self._accept_enhanced_action("persuade")

        self.initiator_char.anima.refresh_from_db()
        assert self.initiator_char.anima.current < anima_before

    def test_enhanced_action_result_has_technique_result(self) -> None:
        """respond_to_action_request returns EnhancedSceneActionResult with technique_result."""
        template = self.content.templates["flirt"]
        technique = self.magic.techniques["flirt"]
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator_persona,
            target_persona=self.target_persona,
            action_key="flirt",
            technique=technique,
        )
        request.action_template = template
        request.save(update_fields=["action_template"])
        with patch("world.checks.services.random.randint", return_value=90):
            result = respond_to_action_request(
                action_request=request,
                decision=ConsentDecision.ACCEPT,
            )

        assert result is not None
        assert result.technique_result is not None
        assert result.technique_result.anima_cost.effective_cost >= 0
