"""Tests for achievements API views."""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.achievements.factories import (
    AchievementFactory,
)


class AchievementViewSetTests(TestCase):
    """Tests for AchievementViewSet."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Set up test data."""
        cls.user = AccountFactory()
        # Hidden achievement (not earned by user)
        AchievementFactory(name="Hidden", hidden=True)

    def setUp(self) -> None:
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_list_hides_unearned_hidden_achievements(self) -> None:
        """List endpoint does not return hidden achievements the user hasn't earned."""
        response = self.client.get("/api/achievements/achievements/")
        names = [a["name"] for a in response.data]
        assert "Hidden" not in names

    def test_list_rejects_unauthenticated(self) -> None:
        """Unauthenticated users cannot list achievements."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/achievements/achievements/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class CharacterAchievementViewSetTests(TestCase):
    """Tests for CharacterAchievementViewSet."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Set up test data."""
        cls.user = AccountFactory()

    def setUp(self) -> None:
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_rejects_unauthenticated(self) -> None:
        """Unauthenticated users cannot list character achievements."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/achievements/character-achievements/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
