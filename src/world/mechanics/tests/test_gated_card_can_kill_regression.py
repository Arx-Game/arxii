"""A card says a result can kill when only a gate of its gated template can (#5373)."""

from django.test import TestCase, tag

from actions.constants import GateRole, Pipeline
from actions.factories import (
    ActionTemplateFactory,
    ActionTemplateGateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.text import card_text
from world.conditions.factories import CapabilityTypeFactory
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance
from world.mechanics.services import get_available_actions
from world.mechanics.types import CapabilitySource
from world.scenes.action_serializers import _initiator_check_card
from world.scenes.factories import SceneActionRequestFactory
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


@tag("regression")
class GatedCardCanKillRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        seed_check_resolution_tables()
        cls.sheet = CharacterSheetFactory()
        cls.botch = CheckOutcomeFactory(name="<Gate botch>", success_level=-7)
        check_type = CheckTypeFactory(name="<Gated climb>")
        gate_pool = ConsequencePoolFactory(name="<gate pool>")
        ConsequencePoolEntryFactory(
            pool=gate_pool,
            consequence=ConsequenceFactory(outcome_tier=cls.botch, character_loss=True),
        )
        cls.template = ActionTemplateFactory(
            check_type=check_type,
            consequence_pool=ConsequencePoolFactory(name="<main pool>"),
            pipeline=Pipeline.GATED,
        )
        ActionTemplateGateFactory(
            action_template=cls.template,
            gate_role=GateRole.ACTIVATION,
            check_type=check_type,
            consequence_pool=gate_pool,
        )

    def _assert_warns(self, card) -> None:
        self.assertTrue(card.can_kill)
        self.assertIn("A <Gate botch> can kill.", card_text(card))
        (row,) = [result for result in card.results if result.success_level == -7]
        self.assertTrue(row.can_kill)
        self.assertIsNone(row.chance_percent)

    def test_a_listed_challenge_approach_warns(self) -> None:
        """Regression for #5373."""
        capability = CapabilityTypeFactory(name="gated_cap")
        prop = PropertyFactory(name="gated_prop")
        challenge = ChallengeTemplateFactory(name="<Gated face>", severity_level=1)
        challenge.properties.add(prop)
        ChallengeApproachFactory(
            challenge_template=challenge,
            application=ApplicationFactory(capability=capability, target_property=prop),
            action_template=self.template,
        )
        room = self.sheet.character
        ChallengeInstance.objects.create(
            template=challenge,
            location=room,
            target_object=room,
            is_active=True,
            is_revealed=True,
        )
        source = CapabilitySource(
            capability_name="gated_cap",
            capability_id=capability.pk,
            value=1,
            source_type=CapabilitySourceType.TRAIT,
            source_name="",
            source_id=1,
        )

        (action,) = get_available_actions(
            self.sheet.character, room, capability_sources=[source], with_cards=True
        )

        self._assert_warns(action.check_card)

    def test_a_scene_action_request_warns(self) -> None:
        """Regression for #5373."""
        request = SceneActionRequestFactory(action_template=self.template, target_persona=None)

        card = _initiator_check_card(request, viewer_is_staff=False)

        self._assert_warns(card)
