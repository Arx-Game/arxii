"""Tests for goals service functions."""

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.factories import CharacterGoalFactory
from world.goals.models import CharacterGoal, GoalJournal
from world.goals.services import (
    log_goal_progress,
)
from world.goals.types import GoalError
from world.progression.models.rewards import ExperiencePointsData
from world.stories.tests.played_by import play_as


class LogGoalProgressXPTests(TestCase):
    """log_goal_progress grants real account XP, capped per game week (#3004)."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)

    def _log(self, title: str, goal: CharacterGoal | None = None) -> GoalJournal:
        return log_goal_progress(
            character=self.sheet,
            goal=goal,
            title=title,
            content="Progress notes.",
        )

    @tag("regression")
    def test_first_log_grants_xp_to_the_account(self) -> None:
        """Regression for #5288. The writer's account comes from the roster tenure, so a
        goal journal written by a character nobody is logged in as still earns XP."""
        assert self.sheet.character.db_account is None
        journal = self._log("First")
        assert journal.xp_awarded == 1
        tracker = ExperiencePointsData.objects.get(account=self.account)
        assert tracker.total_earned == 1

    def test_progress_on_another_characters_goal_is_refused(self) -> None:
        with self.assertRaises(GoalError):
            self._log("Not mine", CharacterGoalFactory())
        assert not GoalJournal.objects.exists()
