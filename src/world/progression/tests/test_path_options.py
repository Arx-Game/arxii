"""GET /api/progression/path-options/ (#954) is closed to a signed-out client.

What it lists is ``integration_tests/test_choosing_a_path_journeys``.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

URL = "/api/progression/path-options/"


class PathOptionsTests(TestCase):
    def test_unauthenticated_returns_403(self) -> None:
        response = APIClient().get(URL)
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
