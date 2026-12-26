"""Journeys for the two lookups a visitor makes before they can sign in.

The register page asks whether a name is free, and a new player who never got the
verification mail asks for it again. Both take text a person typed, so both read it the
way sign-up does: spaces around it do not count.
"""

from __future__ import annotations

from django.core import mail
from django.core.cache import cache

from integration_tests.harness import JourneyCase
from world.registration.models import get_registration_config

SIGNUP = "/api/auth/browser/v1/auth/signup"
AVAILABILITY = "/api/register/availability/"
RESEND = "/api/auth/browser/v1/auth/email/request"
ADDRESS = "wren@example.com"


class AVisitorLooksThemselvesUp(JourneyCase):
    """Wren signs up, then asks after the name and the mail."""

    def setUp(self) -> None:
        super().setUp()
        config = get_registration_config()
        config.registration_open = True
        config.save(update_fields=["registration_open"])
        # The lookups and sign-up are limited per caller, and the count outlives a test.
        cache.clear()
        self.addCleanup(cache.clear)

    def _sign_up(self, username: str, email: str) -> None:
        body = {"username": username, "email": email, "password": "LanternMeadow!853"}
        answer = self.api().post(SIGNUP, body, format="json")
        # 401 is allauth's "now verify your address".
        self.assertEqual(answer.status_code, 401, answer.content)

    def _ask_name(self, username: str) -> tuple[int, dict]:
        answer = self.api().get(AVAILABILITY, {"username": username})
        return answer.status_code, answer.json()

    def _ask_mail(self, email: str) -> tuple[int, dict, list[list[str]]]:
        """The answer to a resend, and who was mailed by it."""
        cache.clear()  # both allowances: the lookups' and the mail's
        mail.outbox.clear()
        answer = self.api().post(RESEND, {"email": email}, format="json")
        return answer.status_code, answer.json(), [sent.to for sent in mail.outbox]

    def test_spaces_around_a_name_or_an_address_do_not_count(self) -> None:
        """Regression for a padded name being called free when sign-up would refuse it."""
        self._sign_up("  wren  ", f"  {ADDRESS}  ")

        self.assertEqual(self._ask_name("wren"), (200, {"username": False}))
        self.assertEqual(self._ask_name("  wren  "), (200, {"username": False}))
        plain = self._ask_mail(ADDRESS)
        self.assertEqual((plain[0], plain[2]), (200, [[ADDRESS]]))
        self.assertEqual(self._ask_mail(f"  {ADDRESS}  "), plain)

    def test_blank_input_is_answered_as_it_always_was(self) -> None:
        """Regression for a blank name or a blank address being turned away with a 400."""
        for blank in ("", "   "):
            with self.subTest(username=blank):
                self.assertEqual(self._ask_name(blank), (200, {"username": True}))

        # An address of nothing but spaces reads like any address we do not hold.
        unknown = self._ask_mail("nobody@example.com")
        self.assertEqual((unknown[0], unknown[2]), (200, []))
        self.assertEqual(self._ask_mail("   "), unknown)
        # A box left empty, or nothing sent at all, is still asked to fill it in.
        required = (400, {"detail": "Email address is required"}, [])
        self.assertEqual(self._ask_mail(""), required)
        missing = self.api().get(AVAILABILITY)
        self.assertEqual(
            (missing.status_code, missing.json()),
            (400, {"detail": "username parameter required"}),
        )
