"""Only staff may have an invite mailed again (#3054)."""

from django.core import mail
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.registration.factories import AccountInviteFactory

SITE = "https://arx2.example"


@override_settings(SITE_URL=SITE)
class InviteResendEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = AccountFactory(username="invite_resend_staff", is_staff=True)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.staff)
        self.list_url = "/api/staff/invites/"

    def test_resend_is_staff_only(self):
        invite = AccountInviteFactory(invited_by=self.staff, email="guarded@example.com")
        player = AccountFactory(username="invite_resend_player", is_staff=False)
        self.client.force_authenticate(player)
        mail.outbox.clear()

        response = self.client.post(f"{self.list_url}{invite.pk}/resend/")

        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        self.assertEqual(len(mail.outbox), 0)
