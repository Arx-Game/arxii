"""A wheel names the feed row whose roll it decides (#5373)."""

from unittest.mock import Mock, patch

from django.test import TestCase, tag

from actions.types import WeightedConsequence
from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import ConsequenceFactory
from world.checks.theater import (
    SentWheel,
    build_wheel_payload,
    collecting_wheels,
    deliver_wheel,
    format_wheels_header,
)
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

    def test_each_wheel_carries_an_id_of_its_own(self) -> None:
        """Regression for #5373."""
        self.assertNotEqual(_payload(None)["roll_id"], _payload(None)["roll_id"])


def _deliver_a_wheel(roller) -> None:
    """A wheel that spins on a result that can kill, sent to ``roller`` alone."""
    success = CheckOutcome.objects.get(name="Success")
    consequence = ConsequenceFactory(outcome_tier=success, weight=1, character_loss=True)
    row = WeightedConsequence(consequence=consequence, weight=1, character_loss=True)
    deliver_wheel(
        title="<wheel>",
        check_result=None,
        rows=[row],
        selected=row,
        landed_outcome=success,
        roller=roller,
    )


@tag("regression")
class WheelsSentDuringARequestTests(TestCase):
    """The wheels a request sent to its own account are listed, so the page can wait for them."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        cls.account = AccountFactory()
        cls.character = CharacterFactory(db_key="<roller>")
        cls.character.db_account = cls.account
        cls.character.save(update_fields=["db_account"])
        CharacterSheetFactory(character=cls.character)

    def test_a_wheel_sent_to_the_requesting_account_is_listed_by_its_id(self) -> None:
        """Regression for #5373."""
        with (
            patch.object(self.character, "msg") as msg,
            collecting_wheels(self.account.pk) as sent,
            self.captureOnCommitCallbacks(execute=True),
        ):
            _deliver_a_wheel(self.character)

        frames = [call.kwargs["roulette_result"][1] for call in msg.call_args_list]
        self.assertEqual(len(frames), 1)
        self.assertEqual(sent, [SentWheel(roll_id=frames[0]["roll_id"], interaction_id=None)])

    def test_a_wheel_sent_to_another_account_is_not_listed(self) -> None:
        """Regression for #5373."""
        other = AccountFactory()
        with (
            patch.object(self.character, "msg"),
            collecting_wheels(other.pk) as sent,
            self.captureOnCommitCallbacks(execute=True),
        ):
            _deliver_a_wheel(self.character)

        self.assertEqual(sent, [])

    def test_the_header_lists_each_wheel_with_its_row(self) -> None:
        """Regression for #5373."""
        wheels = [SentWheel("aaa", None), SentWheel("bbb", 12)]

        self.assertEqual(format_wheels_header(wheels), "aaa:,bbb:12")
