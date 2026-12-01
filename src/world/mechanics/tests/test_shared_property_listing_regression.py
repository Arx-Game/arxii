"""Regression test: challenges in one room that share a property each list their approaches."""

from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.checks.display import CheckCard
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
from world.traits.factories import ensure_level_ladder

_CARD = CheckCard(
    check_name="<Test check>",
    difficulty_word="<Test word>",
    rank_gap=0,
    can_kill=False,
    results=[],
    modifiers=[],
)


@tag("regression")
class SharedPropertyListingTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.character = ObjectDBFactory(db_key="<sharing char>")
        cls.location = ObjectDBFactory(db_key="<sharing room>")
        cls.capability = CapabilityTypeFactory(name="<sharing capability>")
        shared = PropertyFactory(name="<shared property>")
        cls.approaches = []
        for name in ("<door>", "<gate>"):
            application = ApplicationFactory(
                name=f"<burn {name}>", capability=cls.capability, target_property=shared
            )
            template = ChallengeTemplateFactory(name=f"<template {name}>", severity_level=0)
            template.properties.add(shared)
            cls.approaches.append(
                ChallengeApproachFactory(
                    challenge_template=template,
                    application=application,
                    display_name=f"<approach {name}>",
                )
            )
            ChallengeInstance.objects.create(
                template=template,
                location=cls.location,
                target_object=cls.location,
                is_active=True,
                is_revealed=True,
            )

    @patch(
        "world.mechanics.services.describe_challenge_check",
        autospec=True,
        return_value=_CARD,
    )
    def test_both_challenges_list_their_approach(self, _mock: object) -> None:  # noqa: PT019
        """Regression for #5373. Two challenges sharing one property both list their approach."""
        source = CapabilitySource(
            capability_name="<sharing capability>",
            capability_id=self.capability.id,
            value=10,
            source_type=CapabilitySourceType.TECHNIQUE,
            source_name="<source>",
            source_id=1,
            effect_property_ids=[],
        )
        actions = get_available_actions(self.character, self.location, capability_sources=[source])
        self.assertEqual(
            sorted(action.display_name for action in actions),
            ["<approach <door>>", "<approach <gate>>"],
        )
