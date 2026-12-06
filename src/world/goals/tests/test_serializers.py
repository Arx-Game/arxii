"""Tests for goals serializers."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal
from world.goals.serializers import (
    CharacterGoalSerializer,
    CharacterGoalUpdateSerializer,
    GoalJournalCreateSerializer,
    GoalJournalSerializer,
)


class CharacterGoalSerializerTests(TestCase):
    def test_a_goal_reads_with_its_title_description_and_status(self):
        goal = CharacterGoalFactory(
            title="Become Count", description="By any honest means.", points=15
        )
        data = CharacterGoalSerializer(goal).data
        assert data["id"] == goal.id
        assert data["title"] == "Become Count"
        assert data["description"] == "By any honest means."
        assert data["points"] == 15
        assert data["status"] == GoalStatus.ACTIVE
        assert data["ordinal"] == goal.ordinal
        assert "horizon" not in data
        assert "domain" not in data


class CharacterGoalUpdateSerializerTests(TestCase):
    def _valid(self, goals: list[dict]) -> bool:
        return CharacterGoalUpdateSerializer(data={"goals": goals}).is_valid()

    def test_a_new_goal_needs_a_title_and_points(self):
        serializer = CharacterGoalUpdateSerializer(
            data={"goals": [{"title": "Become Count", "points": 15}]}
        )
        assert serializer.is_valid(), serializer.errors
        goal = serializer.validated_data["goals"][0]
        assert goal["id"] is None
        assert goal["description"] == ""

    def test_a_goal_with_no_title_is_refused(self):
        assert not self._valid([{"points": 5}])
        assert not self._valid([{"title": "", "points": 5}])

    def test_an_active_goal_with_no_points_is_refused(self):
        assert not self._valid([{"title": "Idle", "points": 0}])
        assert not self._valid([{"title": "Idle", "points": -3}])

    def test_a_row_may_name_the_goal_it_changes(self):
        serializer = CharacterGoalUpdateSerializer(
            data={"goals": [{"id": 12, "title": "Become Count", "points": 15}]}
        )
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["goals"][0]["id"] == 12

    def test_a_row_carries_no_horizon(self):
        """Goals are one list (owner ruling 2026-12-06): a horizon a client still sends
        is dropped, not stored."""
        serializer = CharacterGoalUpdateSerializer(
            data={"goals": [{"title": "Win", "points": 5, "horizon": "long_term"}]}
        )
        assert serializer.is_valid(), serializer.errors
        assert "horizon" not in serializer.validated_data["goals"][0]


class GoalJournalSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.character = CharacterSheetFactory()
        cls.goal = CharacterGoalFactory(character=cls.character, title="Become Count")

    def test_an_entry_reads_with_its_goal(self):
        journal = GoalJournalFactory(character=self.character, goal=self.goal)
        data = GoalJournalSerializer(journal).data
        assert data["goal"] == self.goal.id
        assert data["goal_title"] == "Become Count"

    def test_an_entry_on_no_goal_reads_null(self):
        journal = GoalJournalFactory(character=self.character, goal=None)
        data = GoalJournalSerializer(journal).data
        assert data["goal"] is None
        assert data["goal_title"] is None

    def _create(self, goal_id: int | None) -> GoalJournalCreateSerializer:
        data = {"title": "A step", "content": "Curried favor."}
        if goal_id is not None:
            data["goal"] = goal_id
        return GoalJournalCreateSerializer(
            data=data,
            context={"goal_queryset": CharacterGoal.objects.filter(character=self.character)},
        )

    def test_an_entry_may_name_the_writers_own_goal(self):
        serializer = self._create(self.goal.id)
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["goal"] == self.goal

    def test_an_entry_may_name_no_goal(self):
        serializer = self._create(None)
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data.get("goal") is None

    def test_another_characters_goal_is_refused(self):
        other = CharacterGoalFactory()
        serializer = self._create(other.id)
        assert not serializer.is_valid()
        assert "goal" in serializer.errors
