"""Tests for goals models."""

from django.db.models import RestrictedError
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal, GoalJournal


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
