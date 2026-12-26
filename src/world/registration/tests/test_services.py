"""Tests for registration service functions: issue/revoke/redeem/signup_allowed."""

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from world.registration import services
from world.registration.factories import AccountInviteFactory


class RedeemInviteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = AccountFactory(username="redeem_invite_staff", is_staff=True)
        cls.invitee = AccountFactory(username="redeem_invite_invitee")

    def test_redeem_invite_second_use_rejected(self):
        invite = AccountInviteFactory(invited_by=self.staff, email="redeem2@example.com")
        services.redeem_invite(invite.token, "redeem2@example.com", self.invitee)
        second_invitee = AccountFactory(username="redeem_invite_second_user")
        result = services.redeem_invite(invite.token, "redeem2@example.com", second_invitee)
        self.assertIsNone(result)

    def test_redeem_invite_wrong_email_rejected(self):
        invite = AccountInviteFactory(invited_by=self.staff, email="redeem3@example.com")
        result = services.redeem_invite(invite.token, "someone-else@example.com", self.invitee)
        self.assertIsNone(result)
        invite.refresh_from_db()
        self.assertIsNone(invite.redeemed_at)

    def test_redeem_invite_no_token_returns_none(self):
        self.assertIsNone(services.redeem_invite("", "redeem@example.com", self.invitee))

    def test_redeem_invite_unknown_token_returns_none(self):
        self.assertIsNone(
            services.redeem_invite("not-a-real-token", "redeem@example.com", self.invitee)
        )
