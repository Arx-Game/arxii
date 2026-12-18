"""Tests for goals API views."""

from unittest.mock import MagicMock, PropertyMock, patch

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GOAL_COMPLETION_XP_MESSAGE, GoalStatus
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal
from world.goals.views import CharacterContextMixin
from world.mechanics.constants import (
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
    GOAL_POINTS_TOTAL_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.scenes.services import active_persona_for_sheet
from world.stories.tests.played_by import play_as


def _persona_of(character):
    """What ``acting_persona`` answers for a character: the face it presents now."""
    return None if character is None else active_persona_for_sheet(character.sheet_data)


class CharacterContextMixinTests(TestCase):
    """Tests for CharacterContextMixin header-based character retrieval."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        cls.user = AccountFactory()
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.other_character = CharacterFactory()

    def setUp(self):
        """Set up mixin instance and mock request."""
        self.mixin = CharacterContextMixin()
        self.request = MagicMock()
        self.request.user = self.user

    def test_missing_header_returns_none(self):
        """Returns None when X-Character-ID header is missing."""
        self.request.headers = {}
        result = self.mixin._get_character(self.request)
        assert result is None

    def test_invalid_header_returns_none(self):
        """Returns None when X-Character-ID is not a valid integer."""
        self.request.headers = {"X-Character-ID": "not-a-number"}
        self.request.user.get_available_characters = MagicMock(return_value=[])
        result = self.mixin._get_character(self.request)
        assert result is None

    def test_empty_header_returns_none(self):
        """Returns None when X-Character-ID is empty string."""
        self.request.headers = {"X-Character-ID": ""}
        result = self.mixin._get_character(self.request)
        assert result is None

    def test_character_not_owned_returns_none(self):
        """Returns None when character is not in user's available characters."""
        self.request.headers = {"X-Character-ID": str(self.other_character.id)}
        # User only has access to self.character, not other_character
        self.request.user.get_available_characters = MagicMock(return_value=[self.character])
        result = self.mixin._get_character(self.request)
        assert result is None

    def test_owned_character_returned(self):
        """Returns character when ID matches an owned character."""
        self.request.headers = {"X-Character-ID": str(self.character.id)}
        self.request.user.get_available_characters = MagicMock(return_value=[self.character])
        result = self.mixin._get_character(self.request)
        assert result == self.character

    def test_multiple_characters_finds_correct_one(self):
        """Returns correct character from multiple available characters."""
        third_character = CharacterFactory()
        self.request.headers = {"X-Character-ID": str(self.other_character.id)}
        self.request.user.get_available_characters = MagicMock(
            return_value=[self.character, self.other_character, third_character]
        )
        result = self.mixin._get_character(self.request)
        assert result == self.other_character


class CharacterGoalViewSetTests(TestCase):
    """Tests for CharacterGoalViewSet."""

    def setUp(self):
        self.user = AccountFactory()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        play_as(self.user, self.sheet)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        patcher = patch(
            "world.goals.views.CharacterGoalViewSet.acting_persona",
            new_callable=PropertyMock,
            return_value=_persona_of(self.character),
        )
        self.acting_persona_mock = patcher.start()
        self.addCleanup(patcher.stop)

    def _update(self, goals: list[dict]):
        return self.client.post("/api/goals/my-goals/update/", {"goals": goals}, format="json")

    def test_list_counts_active_goals_against_the_characters_numbers(self):
        """Used points are the active goals'; the total and the limit are the character's."""
        CharacterGoalFactory(character=self.sheet, points=15)
        CharacterGoalFactory(character=self.sheet, points=20, status=GoalStatus.COMPLETED)
        grant_lever(self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME, 30)
        grant_lever(
            self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME, -10
        )

        response = self.client.get("/api/goals/my-goals/")

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["goals"]) == 2
        assert response.data["points_used"] == 15
        assert response.data["points_total"] == 60
        assert response.data["points_remaining"] == 45
        assert response.data["point_limit"] == 20
        assert "revision" not in response.data

    def test_list_goals_no_character(self):
        """Returns 404 when user has no character."""
        self.acting_persona_mock.return_value = None
        response = self.client.get("/api/goals/my-goals/")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "No character found" in response.data["detail"]

    def test_update_all_creates_goals(self):
        response = self._update(
            [
                {"title": "Become Count", "description": "By honest means.", "points": 15},
                {"title": "Protect my family", "points": 10},
            ]
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["points_used"] == 25
        assert response.data["points_remaining"] == 5
        assert sorted(
            CharacterGoal.objects.filter(character=self.sheet).values_list("title", "points")
        ) == [("Become Count", 15), ("Protect my family", 10)]

    def test_goals_can_be_changed_again_at_once(self):
        """No weekly limit: a second save a moment later is taken."""
        first = self._update([{"title": "First", "points": 20}])
        goal_id = first.data["goals"][0]["id"]

        second = self._update(
            [
                {"id": goal_id, "title": "First, reworded", "points": 5},
                {"title": "Second", "points": 25},
            ]
        )

        assert second.status_code == status.HTTP_200_OK, second.data
        assert CharacterGoal.objects.get(pk=goal_id).title == "First, reworded"
        assert second.data["points_used"] == 30

    def test_update_all_refuses_more_than_the_total(self):
        response = self._update([{"title": "One", "points": 25}, {"title": "Two", "points": 6}])

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "Total goal points exceed the maximum of 30."
        assert not CharacterGoal.objects.filter(character=self.sheet).exists()

    def test_update_all_refuses_a_goal_with_no_points(self):
        response = self._update([{"title": "Idle", "points": 0}])

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not CharacterGoal.objects.filter(character=self.sheet).exists()

    def test_completing_a_goal_pays_once_a_month(self):
        first = CharacterGoalFactory(character=self.sheet, points=10)
        second = CharacterGoalFactory(character=self.sheet, points=10)

        response = self.client.post(f"/api/goals/my-goals/{first.pk}/complete/")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["detail"] == GOAL_COMPLETION_XP_MESSAGE.format(xp=10)
        assert response.data["xp_awarded"] == 10
        assert response.data["points_used"] == 10

        response = self.client.post(f"/api/goals/my-goals/{second.pk}/complete/")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["xp_awarded"] == 0
        assert "xp awarded" not in response.data["detail"]

    def test_another_characters_goal_cannot_be_completed(self):
        other = CharacterGoalFactory()

        response = self.client.post(f"/api/goals/my-goals/{other.pk}/complete/")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert CharacterGoal.objects.get(pk=other.pk).status == GoalStatus.ACTIVE

    def test_unauthenticated_access_denied(self):
        """Unauthenticated users cannot access character goals."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/goals/my-goals/")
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

    @patch("world.goals.views.GoalJournalViewSet.acting_persona", new_callable=PropertyMock)
    def test_list_journals(self, mock_persona):
        """Can list character's journal entries."""
        mock_persona.return_value = _persona_of(self.character)
        GoalJournalFactory(character=self.sheet, title="My Journal")
        GoalJournalFactory(character=self.other_sheet, title="Other Journal")

        response = self.client.get("/api/goals/journals/")

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["title"] == "My Journal"

    @patch("world.goals.views.GoalJournalViewSet.acting_persona", new_callable=PropertyMock)
    def test_create_journal(self, mock_persona):
        """Can create a new journal entry."""
        mock_persona.return_value = _persona_of(self.character)
        data = {
            "goal": self.goal.id,
            "title": "New Entry",
            "content": "Today I made progress...",
            "is_public": False,
        }
        response = self.client.post(
            "/api/goals/journals/",
            data,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["title"] == "New Entry"
        assert response.data["goal"] == self.goal.id
        assert response.data["goal_title"] == "Become Count"
        assert response.data["xp_awarded"] == 1

    @patch("world.goals.views.GoalJournalViewSet.acting_persona", new_callable=PropertyMock)
    def test_create_journal_on_another_characters_goal_is_refused(self, mock_persona):
        mock_persona.return_value = _persona_of(self.character)
        other_goal = CharacterGoalFactory(character=self.other_sheet)
        response = self.client.post(
            "/api/goals/journals/",
            {"goal": other_goal.id, "title": "Not mine", "content": "..."},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @patch("world.goals.views.GoalJournalViewSet.acting_persona", new_callable=PropertyMock)
    def test_create_journal_without_goal(self, mock_persona):
        """Can create journal without naming a goal."""
        mock_persona.return_value = _persona_of(self.character)
        data = {
            "title": "General Thoughts",
            "content": "Some reflections",
        }
        response = self.client.post(
            "/api/goals/journals/",
            data,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["goal"] is None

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

    def test_public_journals_filter_by_character(self):
        """Public endpoint can filter by character_id."""
        GoalJournalFactory(character=self.sheet, is_public=True, title="Mine")
        GoalJournalFactory(character=self.other_sheet, is_public=True, title="Theirs")

        response = self.client.get(f"/api/goals/journals/public/?character_id={self.character.id}")

        assert response.status_code == status.HTTP_200_OK
        # Paginated response
        results = response.data.get("results", response.data)
        assert len(results) == 1
        assert results[0]["title"] == "Mine"

    @patch("world.goals.views.GoalJournalViewSet.acting_persona", new_callable=PropertyMock)
    def test_list_journals_no_character(self, mock_persona):
        """Returns 404 when user has no character."""
        mock_persona.return_value = None
        response = self.client.get("/api/goals/journals/")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unauthenticated_access_denied(self):
        """Unauthenticated users cannot access journals."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/goals/journals/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
