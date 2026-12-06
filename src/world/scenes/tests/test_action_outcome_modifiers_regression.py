"""Regression test: a resolved scene action records the modifiers its roll used."""

from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.checks.factories import create_consent_tagged_social_action_templates
from world.checks.models import ConsequenceOutcome
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.progression.seeds import seed_social_engagement_kudos_category
from world.scenes.action_constants import ConsentDecision
from world.scenes.action_services import create_action_request, respond_to_action_request
from world.scenes.factories import PersonaFactory, SceneFactory
from world.traits.factories import CheckSystemSetupFactory
from world.traits.services import ensure_canonical_check_outcome


class SceneActionOutcomeModifiersRegressionTest(TestCase):
    """A template-driven scene action stores the modifier rows of the roll it resolved."""

    @classmethod
    def setUpTestData(cls) -> None:
        CheckSystemSetupFactory.create()
        templates = create_consent_tagged_social_action_templates()
        cls.template = next(t for t in templates if t.name == "Intimidate")
        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        cls.target = PersonaFactory()
        # Both sides are held by players, so the request waits for the target's answer.
        for persona in (cls.initiator, cls.target):
            character = persona.character_sheet.character
            character.db_account = AccountFactory()
            character.save(update_fields=["db_account"])

        cls.condition = ConditionTemplateFactory(name="<Test condition>")
        ConditionCheckModifierFactory(
            condition=cls.condition,
            check_type=cls.template.check_type,
            modifier_value=10,
        )
        ConditionInstanceFactory(
            target=cls.initiator.character_sheet.character,
            condition=cls.condition,
        )

    def setUp(self) -> None:
        accrue_patcher = patch("world.scenes.action_services.accrue")
        accrue_patcher.start()
        self.addCleanup(accrue_patcher.stop)
        # A player-to-player accept credits good-sport kudos, which reads this row.
        seed_social_engagement_kudos_category()

    @tag("regression")
    def test_outcome_modifier_rows_include_the_initiators_condition(self) -> None:
        """Regression for #5373.

        A scene action built from a template rolls its check type with the initiator's
        condition modifier counted. The stored outcome linked by ``action_interaction``
        has a modifier row labelled with that condition.
        """
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="intimidate",
        )
        request.action_template = self.template
        request.save(update_fields=["action_template"])

        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            respond_to_action_request(
                action_request=request,
                decision=ConsentDecision.ACCEPT,
            )

        request.refresh_from_db()
        outcome = ConsequenceOutcome.objects.get(action_interaction=request.result_interaction)
        labels = list(outcome.modifiers.values_list("source_label", flat=True))
        self.assertIn(self.condition.name, labels)
