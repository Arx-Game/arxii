from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailConfirmationHMAC
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB

from evennia_extensions.factories import (
    CharacterFactory,
    EmailAddressFactory,
    EmailConfirmationFactory,
)
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    TenureDisplaySettingsFactory,
)


class WebAPITests(TestCase):
    def setUp(self):
        cache.clear()  # the caller's allowance (AccountLookupThrottle)
        self.account = AccountDB.objects.create_user(
            username="tester",
            email="tester@test.com",
            password="pass",
        )

    def test_register_availability_api_returns_flags(self):
        url = reverse("api-register-availability")
        response = self.client.get(
            url,
            {"username": "tester", "email": "tester@test.com"},
        )
        assert response.status_code == 200
        data = response.json()
        assert not data["username"]
        assert data["email"]  # every address gets one answer (#5692)

        response = self.client.get(
            url,
            {"username": "newuser", "email": "new@test.com"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["username"]
        assert data["email"]

    @patch("evennia.SESSION_HANDLER")
    def test_online_character_search_returns_results(self, handler):
        player_data = PlayerDataFactory(account=self.account)
        character = CharacterFactory(db_key="Bob")
        entry = RosterEntryFactory(character_sheet__character=character)
        tenure = RosterTenureFactory(roster_entry=entry, player_data=player_data)
        TenureDisplaySettingsFactory(tenure=tenure)
        handler.get_sessions.return_value = [
            SimpleNamespace(puppet=character, cmd_last_visible=None)
        ]
        self.client.force_login(self.account)
        url = reverse("api-online-characters")
        response = self.client.get(url, {"search": "Bob"})
        assert response.status_code == 200
        assert response.json() == [{"value": "Bob", "label": "Bob"}]


class EmailVerificationAPITests(TestCase):
    """Tests for custom email verification endpoint."""

    def setUp(self):
        self.url = reverse("api-email-verify")
        self.email_address = EmailAddressFactory(verified=False)

    def test_successful_email_verification(self):
        """Test that a valid confirmation key verifies the email."""
        # The view reads signed (HMAC) keys, allauth's default, not database rows.
        confirmation = EmailConfirmationHMAC(self.email_address)

        response = self.client.post(
            self.url,
            {"key": confirmation.key},
            content_type="application/json",
        )

        assert response.status_code == 200
        assert response.json()["detail"] == "Email successfully verified"

        self.email_address.refresh_from_db()
        assert self.email_address.verified

    def test_email_verification_missing_key(self):
        """Test that request without key returns 400."""
        response = self.client.post(
            self.url,
            {},
            content_type="application/json",
        )

        assert response.status_code == 400
        assert "required" in response.json()["detail"].lower()

    def test_email_verification_invalid_key(self):
        """Test that an invalid key returns 400."""
        response = self.client.post(
            self.url,
            {"key": "invalid-key-that-does-not-exist"},
            content_type="application/json",
        )

        assert response.status_code == 400
        assert "invalid" in response.json()["detail"].lower()

    def test_email_verification_already_verified(self):
        """Test that verifying an already-verified email returns 400."""
        verified_email = EmailAddressFactory(verified=True)
        confirmation = EmailConfirmationHMAC(verified_email)

        response = self.client.post(
            self.url,
            {"key": confirmation.key},
            content_type="application/json",
        )

        assert response.status_code == 400
        assert "already verified" in response.json()["detail"].lower()

    def test_email_verification_expired_key(self):
        """Test that an expired key returns 400."""
        old_time = timezone.now() - timezone.timedelta(days=4)
        confirmation = EmailConfirmationFactory(
            email_address=self.email_address,
            sent=old_time,
        )

        response = self.client.post(
            self.url,
            {"key": confirmation.key},
            content_type="application/json",
        )

        assert response.status_code == 400
        assert "expired" in response.json()["detail"].lower()

    def test_email_verification_expired_key_with_null_sent(self):
        """Test expiration check when sent field is None (uses created instead)."""
        old_time = timezone.now() - timezone.timedelta(days=4)
        confirmation = EmailConfirmationFactory(
            email_address=self.email_address,
            sent=timezone.now(),
        )
        confirmation.created = old_time
        confirmation.sent = None
        confirmation.save()

        response = self.client.post(
            self.url,
            {"key": confirmation.key},
            content_type="application/json",
        )

        assert response.status_code == 400
        assert "expired" in response.json()["detail"].lower()
