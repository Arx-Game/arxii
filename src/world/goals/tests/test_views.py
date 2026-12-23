"""Tests for goals API views."""

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal
from world.stories.tests.played_by import play_as


class CharacterGoalViewSetTests(TestCase):
    """Tests for CharacterGoalViewSet."""

    def setUp(self):
        self.user = AccountFactory()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        play_as(self.user, self.sheet)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.query = f"?character_sheet={self.sheet.pk}"

    def _update(self, goals: list[dict]):
        return self.client.post(
            f"/api/goals/my-goals/update/{self.query}", {"goals": goals}, format="json"
        )

    def test_list_goals_names_a_character_the_account_does_not_play(self):
        """A sheet the requester may not play reads as absent, not as someone's goals."""
        stranger = CharacterSheetFactory()

        response = self.client.get(f"/api/goals/my-goals/?character_sheet={stranger.pk}")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_list_goals_without_a_character_sheet_is_refused(self):
        response = self.client.get("/api/goals/my-goals/")

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_another_characters_goal_cannot_be_completed(self):
        other = CharacterGoalFactory()

        response = self.client.post(f"/api/goals/my-goals/{other.pk}/complete/{self.query}")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert CharacterGoal.objects.get(pk=other.pk).status == GoalStatus.ACTIVE

    def test_unauthenticated_access_denied(self):
        """Unauthenticated users cannot access character goals."""
        self.client.force_authenticate(user=None)
        response = self.client.get(f"/api/goals/my-goals/{self.query}")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class GoalJournalViewSetTests(TestCase):
    """Tests for GoalJournalViewSet."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        cls.user = AccountFactory()
        cls.other_user = AccountFactory()
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        play_as(cls.user, cls.sheet)
        cls.other_sheet = CharacterSheetFactory()
        cls.other_character = cls.other_sheet.character
        cls.goal = CharacterGoalFactory(character=cls.sheet, title="Become Count")

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.query = f"?character_sheet={self.sheet.pk}"

    def test_list_journals(self):
        """Can list character's journal entries."""
        GoalJournalFactory(character=self.sheet, title="My Journal")
        GoalJournalFactory(character=self.other_sheet, title="Other Journal")

        response = self.client.get(f"/api/goals/journals/{self.query}")

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["title"] == "My Journal"

    def test_public_journals_endpoint(self):
        """Public endpoint returns only public journals."""
        GoalJournalFactory(character=self.sheet, is_public=True, title="Public")
        GoalJournalFactory(character=self.sheet, is_public=False, title="Private")
        GoalJournalFactory(character=self.other_sheet, is_public=True, title="Other Public")

        response = self.client.get("/api/goals/journals/public/")

        assert response.status_code == status.HTTP_200_OK
        # Paginated response
        results = response.data.get("results", response.data)
        titles = [j["title"] for j in results]
        assert "Public" in titles
        assert "Other Public" in titles
        assert "Private" not in titles

    @tag("regression")
    def test_public_journals_never_name_a_private_goal(self):
        """Regression for #5381. A public entry about a private goal names no goal.

        A second account reads the public list; the entry's text is public because its
        writer chose that, but the goal it records progress on is private, so neither
        the goal's id nor its title may reach the reader.
        """
        private_goal = CharacterGoalFactory(character=self.sheet, title="Poison the Duke")
        GoalJournalFactory(
            character=self.sheet, goal=private_goal, is_public=True, title="A quiet week"
        )
        self.client.force_authenticate(user=self.other_user)

        response = self.client.get("/api/goals/journals/public/")

        assert response.status_code == status.HTTP_200_OK
        results = response.data.get("results", response.data)
        assert [row["title"] for row in results] == ["A quiet week"]
        assert "goal" not in results[0]
        assert "goal_title" not in results[0]
        assert "Poison the Duke" not in str(response.data)

    def test_list_journals_names_a_character_the_account_does_not_play(self):
        """A sheet the requester may not play reads as absent."""
        response = self.client.get(f"/api/goals/journals/?character_sheet={self.other_sheet.pk}")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unauthenticated_access_denied(self):
        """Unauthenticated users cannot access journals."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/goals/journals/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
