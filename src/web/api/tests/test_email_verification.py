"""Tests for email verification endpoints."""

import json

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings, tag
from rest_framework import status
from rest_framework.test import APIClient

User = get_user_model()


@tag("regression")
class AccountLookupsBeforeSignInTests(TestCase):
    """Regression for #5692. The lookups had no uniform answer and no rate limit."""

    AVAILABILITY = "/api/register/availability/"
    RESEND = "/api/auth/browser/v1/auth/email/request"

    def setUp(self):
        self.client = APIClient()
        self.addCleanup(cache.clear)
        cache.clear()
        for name, verified in (("verified", True), ("unverified", False)):
            user = User.objects.create_user(
                username=name, email=f"{name}@example.com", password="testpass123"
            )
            EmailAddress.objects.create(
                user=user, email=user.email, primary=True, verified=verified
            )
        self.addresses = [f"{who}@example.com" for who in ("verified", "unverified", "nobody")]

    def test_every_address_gets_the_same_answer(self):
        """Regression for #5692. Only the account waiting to be verified is mailed."""
        mail.outbox = []
        answers = [
            self.client.post(self.RESEND, {"email": email}, format="json")
            for email in self.addresses
        ]
        self.assertEqual({answer.status_code for answer in answers}, {status.HTTP_200_OK})
        self.assertEqual(len({answer.content for answer in answers}), 1)
        self.assertEqual([message.to for message in mail.outbox], [["unverified@example.com"]])

    def test_text_no_name_or_address_can_hold_is_refused(self):
        """Regression for a crash of both lookups (HTTP 500) on text the database refuses.

        The sign-up form answers 400 for the same text. One sentence serves every address,
        so the refusal tells nothing about the ones we hold.
        """
        with self.subTest("username"):
            name = self.client.get(self.AVAILABILITY, {"username": "wren\x00"})
            self.assertEqual(name.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(name.json(), {"detail": "username parameter required"})
        for typed in ("wren\x00@example.com", "wren\ud800@example.com", {"wren": 1}):
            with self.subTest(typed=ascii(typed)):
                body = json.dumps({"email": typed})
                mailed = self.client.post(self.RESEND, body, content_type="application/json")
                self.assertEqual(mailed.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(mailed.json(), {"detail": "Email address is required"})

    @override_settings(ACCOUNT_LOOKUP_RATE="2/min")
    def test_repeated_lookups_have_to_wait(self):
        """Regression for #5692. The two lookups share one allowance for each caller."""
        first = {"REMOTE_ADDR": "192.0.2.1"}
        self.assertEqual(
            self.client.get(self.AVAILABILITY, {"username": "a"}, **first).status_code, 200
        )
        body = {"email": "nobody@example.com"}
        self.assertEqual(
            self.client.post(self.RESEND, body, format="json", **first).status_code, 200
        )
        refused = self.client.get(self.AVAILABILITY, {"username": "a"}, **first)
        self.assertEqual(refused.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertGreater(int(refused["Retry-After"]), 0)
        other = self.client.get(self.AVAILABILITY, {"username": "a"}, REMOTE_ADDR="192.0.2.2")
        self.assertEqual(other.status_code, 200)


class ResendEmailVerificationTestCase(TestCase):
    """Test cases for the resend email verification endpoint."""

    def setUp(self):
        """Set up test fixtures."""
        self.client = APIClient()
        self.url = "/api/auth/browser/v1/auth/email/request"
        cache.clear()  # the caller's allowance (AccountLookupThrottle)

        # Create a test user with unverified email
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123"
        )
        self.email_address = EmailAddress.objects.create(
            user=self.user, email="test@example.com", primary=True, verified=False
        )

        # Clear the test email outbox
        mail.outbox = []

    def test_resend_unauthenticated_with_valid_email(self):
        """Test resending verification email for unauthenticated user with valid email."""
        response = self.client.post(self.url, {"email": "test@example.com"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("If an unverified account exists", response.data["detail"])

        # Verify that an email was sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["test@example.com"])

    def test_resend_unauthenticated_with_nonexistent_email(self):
        """Test resending verification for email that doesn't exist."""
        response = self.client.post(self.url, {"email": "nonexistent@example.com"}, format="json")

        # Should return success to prevent enumeration
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("If an unverified account exists", response.data["detail"])

        # Verify that NO email was sent (anti-enumeration)
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_unauthenticated_with_verified_email(self):
        """Test resending verification for already verified email."""
        # Mark email as verified
        self.email_address.verified = True
        self.email_address.save()

        response = self.client.post(self.url, {"email": "test@example.com"}, format="json")

        # Should return success to prevent enumeration (email is verified, not unverified)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("If an unverified account exists", response.data["detail"])

        # Verify that NO email was sent (already verified)
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_unauthenticated_without_email(self):
        """Test resending verification without providing email."""
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "Email address is required")

    def test_resend_authenticated_user(self):
        """Test resending verification email for authenticated user."""
        self.client.force_authenticate(user=self.user)
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["detail"], "Verification email sent")

        # Verify that an email was sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["test@example.com"])

    def test_resend_authenticated_already_verified(self):
        """Test resending verification for authenticated user with verified email."""
        self.email_address.verified = True
        self.email_address.save()

        self.client.force_authenticate(user=self.user)
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "Email already verified")

    def test_case_insensitive_email_lookup(self):
        """Test that email lookup is case-insensitive."""
        response = self.client.post(self.url, {"email": "TEST@EXAMPLE.COM"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("If an unverified account exists", response.data["detail"])

        # Verify that an email was sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["test@example.com"])


class EmailVerificationTestCase(TestCase):
    """Test cases for the email verification endpoint."""

    def setUp(self):
        """Set up test fixtures."""
        self.client = APIClient()
        self.verify_url = "/api/auth/browser/v1/auth/email/verify"

        # Create a test user with unverified email
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123"
        )
        self.email_address = EmailAddress.objects.create(
            user=self.user, email="test@example.com", primary=True, verified=False
        )

        # Generate a verification key
        confirmation = self.email_address.send_confirmation(signup=True)
        self.verification_key = confirmation.key

    def test_verify_with_valid_key(self):
        """Test verifying email with a valid key."""
        response = self.client.post(self.verify_url, {"key": self.verification_key}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["detail"], "Email successfully verified")

        # Verify that email is now marked as verified
        self.email_address.refresh_from_db()
        self.assertTrue(self.email_address.verified)

    def test_verify_with_invalid_key(self):
        """Test verifying email with an invalid key."""
        response = self.client.post(self.verify_url, {"key": "invalid-key-12345"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Invalid or expired", response.data["detail"])

        # Verify that email is still unverified
        self.email_address.refresh_from_db()
        self.assertFalse(self.email_address.verified)

    def test_verify_without_key(self):
        """Test verifying email without providing a key."""
        response = self.client.post(self.verify_url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "Email confirmation key is required")
