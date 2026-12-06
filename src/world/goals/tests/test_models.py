"""Tests for goals models."""

from django.db import IntegrityError
from django.db.models import RestrictedError
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GoalStatus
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

    def test_a_goals_number_is_unique_for_its_character(self):
        CharacterGoalFactory(character=self.character, ordinal=1)
        with self.assertRaises(IntegrityError):
            CharacterGoalFactory(character=self.character, ordinal=1)

    def test_an_active_goal_holds_at_least_a_point(self):
        with self.assertRaises(IntegrityError):
            CharacterGoal.objects.create(
                character=self.character, title="A note", points=0, status=GoalStatus.ACTIVE
            )

    def test_an_inactive_goal_may_hold_none(self):
        goal = CharacterGoal.objects.create(
            character=self.character, title="A note", points=0, status=GoalStatus.INACTIVE
        )
        assert goal.points == 0

    def test_two_characters_may_each_hold_a_goal_1(self):
        CharacterGoalFactory(character=self.character, ordinal=1)
        CharacterGoalFactory(ordinal=1)
        assert CharacterGoal.objects.filter(ordinal=1).count() == 2


class GoalJournalModelTests(TestCase):
    """Tests for GoalJournal model."""

    @classmethod
    def setUpTestData(cls):
        cls.character = CharacterSheetFactory()

    def test_a_goal_with_entries_is_never_deleted(self):
        goal = CharacterGoalFactory(character=self.character)
        journal = GoalJournalFactory(character=self.character, goal=goal)
        assert list(goal.journal_entries.all()) == [journal]

        with self.assertRaises(RestrictedError):
            goal.delete()

        assert GoalJournal.objects.get(pk=journal.pk).goal_id == goal.pk

    def test_deleting_the_character_takes_the_goal_and_its_entries_with_it(self):
        sheet = CharacterSheetFactory()
        goal = CharacterGoalFactory(character=sheet)
        GoalJournalFactory(character=sheet, goal=goal)

        sheet.delete()

        assert not CharacterGoal.objects.filter(pk=goal.pk).exists()
        assert not GoalJournal.objects.filter(character_id=sheet.pk).exists()

    def test_an_entry_may_name_no_goal(self):
        journal = GoalJournal.objects.create(
            character=self.character, title="Idle thoughts", content="Nothing today."
        )
        assert journal.goal is None
        assert journal.xp_awarded == 0
        assert journal.is_public is False
