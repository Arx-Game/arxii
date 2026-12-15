"""Journeys for a capability that opens a challenge approach and nothing more (#5350).

The scene is a river crossing. Staff author one approach on the Rapids: "Swim across", which
needs the capability <swim>. Three people stand on the bank:

- **Weak** has one level of <swim> from a condition (10 tenths of a level).
- **Strong** has three levels of it (30 tenths).
- **Landlubber** has none.

A capability decides whether a character can attempt something; the check decides how hard
it is (owner ruling, #5350). So the source that opened the approach is a gate and adds nothing
to the roll. Only a ``CheckTypeCapabilityModifier`` row staff author for the check changes it.

Expected values are worked by hand on the doubling ladder (level 1 is 10 points, 2 is 30,
3 is 70, 4 is 150): Weak's source reads 10 and Strong's 70; a weight-1 row scores the points
between the innate level 0 and the level a character stands at from level 1, so 20 for Weak
(level 2's 30 less level 1's 10) and 140 for Strong (level 4's 150 less 10).

The assertions sit in a mixin so the SQLite fast tier runs them (``JourneyCase`` is skipped
there) and the Postgres tier runs the same ones through the journey class.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from evennia.objects.models import ObjectDB
from rest_framework.test import APIClient

from integration_tests.harness import JourneyCase
from world.checks.factories import (
    CheckTypeCapabilityModifierFactory,
    CheckTypeFactory,
    ConsequenceFactory,
)
from world.checks.services import _calculate_capability_points
from world.checks.test_helpers import seed_doubling_ladder
from world.checks.types import CheckResult
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition
from world.mechanics.constants import CapabilitySourceType, ResolutionType
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateConsequenceFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance
from world.mechanics.services import get_capability_sources_for_character
from world.mechanics.tests.test_action_generation import fake_check_card
from world.traits.factories import CheckOutcomeFactory

CHALLENGE_PERFORM_CHECK = "world.mechanics.challenge_resolution.perform_check"
DESCRIBE_CARD = "world.mechanics.services.describe_challenge_check"

WEAK_TENTHS = 10
STRONG_TENTHS = 30
WEAK_SOURCE_VALUE = 10
STRONG_SOURCE_VALUE = 70
WEAK_ROW_POINTS = 20
STRONG_ROW_POINTS = 140


class CapabilityGatesAssertions:
    """The river crossing and what a capability does and does not do to it."""

    def build_river(self) -> None:
        seed_doubling_ladder()
        self.room = JourneyCase.make_room("<The Rapids>")
        self.check_type = CheckTypeFactory()
        self.swim = CapabilityTypeFactory(name="<swim>", innate_level_tenths=0)
        rapids = PropertyFactory(name="<rapids>")
        application = ApplicationFactory(capability=self.swim, target_property=rapids)
        self.template = ChallengeTemplateFactory(name="<Rapids>", severity_level=0)
        self.template.properties.add(rapids)
        self.outcome = CheckOutcomeFactory(success_level=1)
        ChallengeTemplateConsequenceFactory(
            challenge_template=self.template,
            consequence=ConsequenceFactory(outcome_tier=self.outcome, label="<Across>"),
            resolution_type=ResolutionType.PERSONAL,
        )
        self.approach = ChallengeApproachFactory(
            challenge_template=self.template,
            application=application,
            check_type=self.check_type,
            display_name="<Swim across>",
            action_template=None,
        )
        self.weak = self.swimmer("Weak", WEAK_TENTHS)
        self.strong = self.swimmer("Strong", STRONG_TENTHS)
        self.landlubber = JourneyCase.make_player("Landlubber", room=self.room)
        self.instance = self.new_instance()

    def swimmer(self, name: str, tenths: int) -> ObjectDB:
        character = JourneyCase.make_player(name, room=self.room)
        strokes = ConditionTemplateFactory(name=f"<{name} strokes>")
        ConditionCapabilityEffectFactory(
            condition=strokes, capability=self.swim, level_tenths=tenths
        )
        apply_condition(character, strokes)
        return character

    def client_for(self, character: ObjectDB) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=character.db_account)
        return client

    def offered_approaches(self, character: ObjectDB) -> list[int]:
        """The approach ids the actions API lists for ``character`` on the live challenge."""
        with patch(DESCRIBE_CARD, autospec=True, return_value=fake_check_card(0)):
            response = self.client_for(character).get(
                f"/api/actions/characters/{character.pk}/available/"
            )
        self.assertEqual(response.status_code, 200, response.content)
        return [
            row["ref"]["approach_id"]
            for row in response.data["results"]
            if row["backend"] == "challenge"
        ]

    def new_instance(self) -> ChallengeInstance:
        return ChallengeInstance.objects.create(
            template=self.template,
            location=self.room,
            target_object=self.room,
            is_active=True,
            is_revealed=True,
        )

    def roll_modifiers(self, character: ObjectDB) -> int:
        """The ``extra_modifiers`` the challenge roll is made with, dispatched through the API."""
        instance = self.new_instance()
        rolled = CheckResult(
            check_type=self.check_type,
            outcome=self.outcome,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        with patch(CHALLENGE_PERFORM_CHECK, return_value=rolled) as check:
            response = self.client_for(character).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "challenge",
                        "challenge_instance_id": instance.pk,
                        "approach_id": self.approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        return check.call_args.kwargs["extra_modifiers"]

    def real_roll_capability_points(self, character: ObjectDB) -> tuple[int, int]:
        """``(capability_points, extra_modifiers)`` of the unmocked roll the API dispatches."""
        from world.checks.services import perform_check

        instance = self.new_instance()
        seen: list[CheckResult] = []

        def real(*args, **kwargs):
            seen.append(perform_check(*args, **kwargs))
            seen_modifiers.append(kwargs["extra_modifiers"])
            return seen[-1]

        seen_modifiers: list[int] = []
        with patch(CHALLENGE_PERFORM_CHECK, side_effect=real):
            response = self.client_for(character).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "challenge",
                        "challenge_instance_id": instance.pk,
                        "approach_id": self.approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        return seen[0].capability_points, seen_modifiers[0]

    def test_an_authored_row_is_counted_once_by_the_roll_itself(self) -> None:
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=self.swim, weight=Decimal(1)
        )

        weak = self.real_roll_capability_points(self.weak)
        strong = self.real_roll_capability_points(self.strong)

        # The roll counts the row's points itself and the caller's modifiers carry none of
        # them, so a capability is never counted twice (#4453).
        self.assertEqual(weak, (WEAK_ROW_POINTS, 0))
        self.assertEqual(strong, (STRONG_ROW_POINTS, 0))

    def source_value(self, character: ObjectDB) -> int:
        (source,) = [
            s
            for s in get_capability_sources_for_character(character)
            if s.source_type == CapabilitySourceType.CONDITION and s.capability_id == self.swim.pk
        ]
        return source.value

    def test_the_two_sources_are_valued_unlike(self) -> None:
        self.assertEqual(self.source_value(self.weak), WEAK_SOURCE_VALUE)
        self.assertEqual(self.source_value(self.strong), STRONG_SOURCE_VALUE)

    def test_a_stronger_source_adds_nothing_to_the_roll(self) -> None:
        weak_roll = self.roll_modifiers(self.weak)
        strong_roll = self.roll_modifiers(self.strong)

        self.assertEqual(weak_roll, strong_roll)
        self.assertEqual(strong_roll, 0)

    def test_an_authored_row_is_the_only_way_a_capability_moves_the_check(self) -> None:
        self.assertEqual(_calculate_capability_points(self.weak, self.check_type), 0)
        self.assertEqual(_calculate_capability_points(self.strong, self.check_type), 0)

        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=self.swim, weight=Decimal(1)
        )

        self.assertEqual(_calculate_capability_points(self.weak, self.check_type), WEAK_ROW_POINTS)
        self.assertEqual(
            _calculate_capability_points(self.strong, self.check_type), STRONG_ROW_POINTS
        )

    def test_a_character_with_none_of_it_is_not_offered_the_approach(self) -> None:
        self.assertEqual(self.offered_approaches(self.landlubber), [])
        self.assertEqual(self.offered_approaches(self.weak), [self.approach.pk])
        self.assertEqual(self.offered_approaches(self.strong), [self.approach.pk])


class CapabilityGatesTheAttemptCases(CapabilityGatesAssertions, TestCase):
    """The fast-tier run of the same assertions."""

    def setUp(self) -> None:
        super().setUp()
        self.build_river()


class CapabilityGatesTheAttempt(CapabilityGatesAssertions, JourneyCase):
    """The journey: the actions API lists and dispatches the approach."""

    def setUp(self) -> None:
        super().setUp()
        self.build_river()
