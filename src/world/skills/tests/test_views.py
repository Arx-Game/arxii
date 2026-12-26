"""
Tests for Skills API views.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from world.skills.factories import (
    PathSkillSuggestionFactory,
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

    def test_filter_skills_by_is_active(self):
        """Can explicitly filter skills by is_active status."""
        SkillFactory(is_active=True)
        SkillFactory(is_active=False)

        # Filter for inactive skills
        response = self.client.get("/api/skills/skills/?is_active=false")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

        # Filter for all skills (including inactive)
        response = self.client.get("/api/skills/skills/?is_active=true")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_with_specializations_action(self):
        """with_specializations action returns all skills with specializations."""
        skill = SkillFactory()
        SpecializationFactory(parent_skill=skill)

        response = self.client.get("/api/skills/skills/with_specializations/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertIn("specializations", response.data[0])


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


class PathSkillSuggestionViewSetTests(SkillAPITestCase):
    """Tests for PathSkillSuggestionViewSet."""

    def test_list_suggestions(self):
        """List endpoint returns path skill suggestions."""
        suggestion = PathSkillSuggestionFactory()
        response = self.client.get("/api/skills/path-skill-suggestions/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["suggested_value"], suggestion.suggested_value)

    def test_filter_by_character_path(self):
        """Can filter suggestions by character path."""
        suggestion1 = PathSkillSuggestionFactory()
        PathSkillSuggestionFactory()  # Different path

        path_id = suggestion1.character_path.id
        response = self.client.get(f"/api/skills/path-skill-suggestions/?character_path={path_id}")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["path_id"], path_id)
