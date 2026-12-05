"""Tests for goals models."""

from django.db import IntegrityError
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GoalHorizon, GoalStatus
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal, GoalJournal


class CharacterGoalModelTests(TestCase):
    """Tests for CharacterGoal model."""

    @classmethod
    def setUpTestData(cls):
        cls.character = CharacterSheetFactory()

    def test_a_new_goal_is_active_and_not_completed(self):
        goal = CharacterGoal.objects.create(character=self.character, title="Win", points=10)
        assert goal.status == GoalStatus.ACTIVE
        assert goal.completed_at is None

    def test_str_names_the_title_and_points(self):
        goal = CharacterGoalFactory(
            character=self.character, title="Win the summer tourney", points=15
        )
        assert "Win the summer tourney" in str(goal)
        assert "15" in str(goal)

    def test_ordinal_is_unique_within_a_horizon(self):
        CharacterGoalFactory(character=self.character, ordinal=1)
        with self.assertRaises(IntegrityError):
            CharacterGoalFactory(character=self.character, ordinal=1)

    def test_the_same_ordinal_may_sit_in_each_horizon(self):
        CharacterGoalFactory(character=self.character, ordinal=1)
        CharacterGoalFactory(character=self.character, ordinal=1, horizon=GoalHorizon.LONG_TERM)
        assert CharacterGoal.objects.filter(character=self.character).count() == 2


class GoalJournalModelTests(TestCase):
    """Tests for GoalJournal model."""

    @classmethod
    def setUpTestData(cls):
        cls.character = CharacterSheetFactory()

    def test_an_entry_names_one_goal_and_outlives_it(self):
        goal = CharacterGoalFactory(character=self.character)
        journal = GoalJournalFactory(character=self.character, goal=goal)
        assert list(goal.journal_entries.all()) == [journal]

        goal.delete()

        journal = GoalJournal.objects.get(pk=journal.pk)
        assert journal.goal_id is None

    def test_an_entry_may_name_no_goal(self):
        journal = GoalJournal.objects.create(
            character=self.character, title="Idle thoughts", content="Nothing today."
        )
        assert journal.goal is None
        assert journal.xp_awarded == 0
        assert journal.is_public is False
