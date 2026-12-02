"""A wheel names the feed row whose roll it decides (#5373)."""

from unittest.mock import Mock

from django.test import TestCase, tag

from actions.types import WeightedConsequence
from world.checks.factories import ConsequenceFactory
from world.checks.theater import build_wheel_payload
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome

ROW_ID = 4321


def _payload(interaction):
    success = CheckOutcome.objects.get(name="Success")
    consequence = ConsequenceFactory(outcome_tier=success, weight=1, character_loss=False)
    row = WeightedConsequence(consequence=consequence, weight=1, character_loss=False)
    return build_wheel_payload(
        title="<wheel>",
        check_result=None,
        rows=[row],
        selected=row,
        landed_outcome=success,
        hidden_ids=frozenset(),
        roller=None,
        interaction=interaction,
    )


@tag("regression")
class WheelIdentityRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()

    def test_the_wheel_carries_the_id_of_the_row_it_decides(self) -> None:
        """Regression for #5373."""
        self.assertEqual(_payload(Mock(pk=ROW_ID))["interaction_id"], ROW_ID)

    def test_a_wheel_with_no_row_carries_no_row_id(self) -> None:
        """Regression for #5373."""
        self.assertIsNone(_payload(None)["interaction_id"])
