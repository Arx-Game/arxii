"""Tests for staff_inbox API endpoints."""

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.player_submissions.factories import PlayerFeedbackFactory


class StaffInboxViewPermissionTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="inboxstaff1", is_staff=True)
        cls.regular = AccountFactory(username="inboxregular1")
        PlayerFeedbackFactory.create_batch(3)

    def test_unauthenticated_denied(self) -> None:
        client = APIClient()
        response = client.get("/api/staff-inbox/")
        self.assertIn(response.status_code, (401, 403))

    def test_regular_user_denied(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get("/api/staff-inbox/")
        self.assertEqual(response.status_code, 403)


class AccountHistoryViewPermissionTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="inboxstaff2", is_staff=True)
        cls.regular = AccountFactory(username="inboxregular2")

    def test_regular_user_denied(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get(
            f"/api/staff-inbox/accounts/{self.regular.pk}/history/",
        )
        self.assertEqual(response.status_code, 403)
