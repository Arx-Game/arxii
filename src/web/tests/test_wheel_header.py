"""A response lists the wheels its request sent to the requesting account (#5373)."""

from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, tag

from actions.types import WeightedConsequence
from evennia_extensions.factories import AccountFactory, CharacterFactory
from web.wheel_header import WheelHeaderMiddleware
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import ConsequenceFactory
from world.checks.theater import WHEELS_HEADER, deliver_wheel
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome


@tag("regression")
class WheelHeaderMiddlewareTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        cls.account = AccountFactory()
        cls.character = CharacterFactory(db_key="<roller>")
        cls.character.db_account = cls.account
        cls.character.save(update_fields=["db_account"])
        CharacterSheetFactory(character=cls.character)

    def _view(self, _request) -> HttpResponse:
        """A view that rolls a result that can kill, so a wheel is sent to the roller."""
        success = CheckOutcome.objects.get(name="Success")
        consequence = ConsequenceFactory(outcome_tier=success, weight=1, character_loss=True)
        row = WeightedConsequence(consequence=consequence, weight=1, character_loss=True)
        with self.captureOnCommitCallbacks(execute=True):
            deliver_wheel(
                title="<wheel>",
                check_result=None,
                rows=[row],
                selected=row,
                landed_outcome=success,
                roller=self.character,
            )
        return HttpResponse("ok")

    def _call(self, user):
        request = RequestFactory().get("/api/anything/")
        request.user = user
        return WheelHeaderMiddleware(self._view)(request)

    def test_a_signed_in_response_lists_the_wheel_the_request_sent(self) -> None:
        """Regression for #5373."""
        with patch.object(self.character, "msg") as msg:
            response = self._call(self.account)

        roll_id = msg.call_args.kwargs["roulette_result"][1]["roll_id"]
        self.assertEqual(response[WHEELS_HEADER], f"{roll_id}:")

    def test_a_response_for_someone_else_lists_nothing(self) -> None:
        """Regression for #5373."""
        with patch.object(self.character, "msg"):
            response = self._call(AccountFactory())

        self.assertNotIn(WHEELS_HEADER, response)

    def test_an_anonymous_request_passes_through(self) -> None:
        """Regression for #5373."""
        with patch.object(self.character, "msg"):
            response = self._call(AnonymousUser())

        self.assertNotIn(WHEELS_HEADER, response)
