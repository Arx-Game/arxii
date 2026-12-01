"""Regression test: a challenge approach's listed difficulty matches the roll's difficulty."""

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.mechanics.challenge_resolution import resolve_challenge
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateConsequenceFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance
from world.mechanics.services import (
    difficulty_indicator_for_rank_difference,
    get_available_actions,
)
from world.mechanics.types import CapabilitySource
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


class ChallengeDifficultyWordRegressionTest(TestCase):
    """The difficulty word listed for an approach is the word its roll's rank gap earns."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        seed_check_resolution_tables()
        cls.character = CharacterSheetFactory(character__db_key="<Test character>").character
        cls.location = ObjectDBFactory(db_key="<Test room>")

        cls.capability = CapabilityTypeFactory(name="<Test capability>")
        prop = PropertyFactory(name="<Test property>")
        application = ApplicationFactory(
            name="<Test application>", capability=cls.capability, target_property=prop
        )
        template = ChallengeTemplateFactory(name="<Test challenge>", severity_level=2)
        ChallengeTemplatePropertyFactory(challenge_template=template, property=prop, value=5)
        cls.outcome = CheckOutcomeFactory(name="<Test outcome>", success_level=1)
        ChallengeTemplateConsequenceFactory(
            challenge_template=template,
            consequence=ConsequenceFactory(outcome_tier=cls.outcome, label="<Test consequence>"),
        )
        cls.approach = ChallengeApproachFactory(
            challenge_template=template,
            application=application,
            display_name="<Test approach>",
        )
        cls.challenge = ChallengeInstance.objects.create(
            template=template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )
        cls.source = CapabilitySource(
            capability_name=cls.capability.name,
            capability_id=cls.capability.id,
            value=0,
            source_type=CapabilitySourceType.TRAIT,
            source_name="<Test source>",
            source_id=1,
        )

        # A condition on the character that adds to the approach's check type, enough to
        # lift the roll by a whole rank.
        condition = ConditionTemplateFactory(name="<Test condition>")
        ConditionCheckModifierFactory(
            condition=condition,
            check_type=cls.approach.check_type,
            modifier_value=16,
        )
        ConditionInstanceFactory(target=cls.character, condition=condition)

    @tag("regression")
    def test_listed_difficulty_equals_the_rolls_difficulty(self) -> None:
        """Regression for #5373.

        A character carrying a condition modifier on the approach's check type sees the
        approach listed, then resolves it. The listed difficulty word is the one the
        resolved roll's rank difference earns.
        """
        listed = next(
            action
            for action in get_available_actions(
                self.character, self.location, capability_sources=[self.source]
            )
            if action.approach_id == self.approach.id
        )

        with force_check_outcome(self.outcome):
            result = resolve_challenge(self.character, self.challenge, self.approach, self.source)

        self.assertEqual(
            listed.difficulty_indicator,
            difficulty_indicator_for_rank_difference(result.check_result.rank_difference),
        )
