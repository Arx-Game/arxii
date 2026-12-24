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


class StaffInboxQueryCountTest(TestCase):
    """Regression guard: staff inbox query count constant regardless of
    item count."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="si_querycount_staff", is_staff=True)

    def _count_queries_for_inbox(self, row_count: int) -> int:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.player_submissions.models import PlayerFeedback

        PlayerFeedback.objects.all().delete()
        for _ in range(row_count):
            PlayerFeedbackFactory()
        client = APIClient()
        client.force_authenticate(user=self.staff)
        with CaptureQueriesContext(connection) as ctx:
            response = client.get("/api/staff-inbox/")
        self.assertEqual(response.status_code, 200)
        return len(ctx.captured_queries)

    def test_inbox_queries_constant(self) -> None:
        small = self._count_queries_for_inbox(2)
        large = self._count_queries_for_inbox(10)
        self.assertLess(
            large - small,
            3,
            f"Query count grew from {small} to {large} — N+1 regression",
        )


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
