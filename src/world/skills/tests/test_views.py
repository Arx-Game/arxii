"""
Tests for Skills API views.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from world.skills.factories import (
    SkillFactory,
    SpecializationFactory,
)
from world.skills.models import SkillPointBudget


class SkillAPITestCase(TestCase):
    """Base test case with authenticated API client."""

    @classmethod
    def setUpTestData(cls):
        from evennia.accounts.models import AccountDB

        # Create a test user
        cls.user = AccountDB.objects.create_user(
            username="testuser",
            email="test@test.com",
            password="testpass123",
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)


class SkillViewSetTests(SkillAPITestCase):
    """Tests for SkillViewSet."""

    def test_list_skills_only_active(self):
        """List endpoint only returns active skills by default."""
        SkillFactory(is_active=True)
        SkillFactory(is_active=False)
        response = self.client.get("/api/skills/skills/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)


class SpecializationViewSetTests(SkillAPITestCase):
    """Tests for SpecializationViewSet."""

    def test_filter_by_is_active(self):
        """Can filter specializations by is_active status."""
        skill = SkillFactory()
        SpecializationFactory(parent_skill=skill, is_active=True)
        SpecializationFactory(parent_skill=skill, is_active=False)

        # Default returns only active
        response = self.client.get("/api/skills/specializations/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

        # Filter for inactive
        response = self.client.get("/api/skills/specializations/?is_active=false")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)


class SkillPointBudgetViewSetTests(SkillAPITestCase):
    """Tests for SkillPointBudgetViewSet."""

    def test_budget_defaults_created_automatically(self):
        """Budget is created with defaults if none exists."""
        SkillPointBudget.objects.all().delete()
        response = self.client.get("/api/skills/skill-budget/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["path_points"], 50)
        self.assertEqual(response.data["free_points"], 60)
        self.assertEqual(response.data["total_points"], 110)
