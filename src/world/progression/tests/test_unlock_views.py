"""The unlock shop is closed to a signed-out client.

What it lists and sells is ``integration_tests/test_unlock_shop_journeys``.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient


class UnlockShopViewTests(TestCase):
    def test_unauthenticated_requests_are_denied(self) -> None:
        response = APIClient().get("/api/progression/unlocks/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
