"""Tests for registration service functions: issue/revoke/redeem/signup_allowed."""

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from world.registration import services
from world.registration.factories import AccountInviteFactory


class RedeemInviteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = AccountFactory(username="redeem_invite_staff", is_staff=True)

    def test_redeem_invite_second_use_rejected(self):
        invite = AccountInviteFactory(invited_by=self.staff, email="redeem2@example.com")
        self.assertEqual(services.redeem_invite(invite.token, "redeem2@example.com"), invite)
        self.assertIsNone(services.redeem_invite(invite.token, "redeem2@example.com"))

    def test_redeem_invite_wrong_email_rejected(self):
        invite = AccountInviteFactory(invited_by=self.staff, email="redeem3@example.com")
        self.assertIsNone(services.redeem_invite(invite.token, "someone-else@example.com"))
        invite.refresh_from_db()
        self.assertIsNone(invite.redeemed_at)

    def test_redeem_invite_no_token_returns_none(self):
        self.assertIsNone(services.redeem_invite("", "redeem@example.com"))

    def test_redeem_invite_unknown_token_returns_none(self):
        self.assertIsNone(services.redeem_invite("not-a-real-token", "redeem@example.com"))
