"""Unit tests for the goal Actions (#1350)."""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.goals import (
    CompleteGoalAction,
    LogGoalProgressAction,
    SetCharacterGoalsAction,
)
from actions.registry import get_action
from actions.types import ActionResult
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GOAL_COMPLETION_XP_MESSAGE, GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.goals.models import CharacterGoal, GoalJournal
from world.stories.tests.played_by import play_as


class SetCharacterGoalsActionTests(TestCase):
    def setUp(self) -> None:
        self.actor = CharacterSheetFactory().character

    def test_registry_key_present(self) -> None:
        assert get_action("set_character_goals") == SetCharacterGoalsAction()

    def test_sets_goals(self) -> None:
        result: ActionResult = SetCharacterGoalsAction().execute(
            actor=self.actor,
            goals=[{"title": "Win", "points": 10, "description": "x"}],
        )
        assert result.success
        assert CharacterGoal.objects.filter(character=self.actor.sheet_data, points=10).exists()

    def test_over_cap_fails(self) -> None:
        result = SetCharacterGoalsAction().execute(
            actor=self.actor,
            goals=[{"title": "Win", "points": 999}],
        )
        assert not result.success
        assert "exceed" in (result.message or "").lower()


class LogGoalProgressActionTests(TestCase):
    def setUp(self) -> None:
        sheet = CharacterSheetFactory()
        play_as(AccountFactory(), sheet)
        self.actor = sheet.character

    def test_logs_progress(self) -> None:
        result = LogGoalProgressAction().execute(
            actor=self.actor, title="A step", content="Did a thing", is_public=False
        )
        assert result.success
        journal = GoalJournal.objects.get(character=self.actor.sheet_data, title="A step")
        assert journal.xp_awarded == 1


class CompleteGoalActionTests(TestCase):
    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        play_as(AccountFactory(), self.sheet)
        self.actor = self.sheet.character

    def test_registry_key_present(self) -> None:
        assert get_action("complete_goal") == CompleteGoalAction()

    def test_the_months_first_completion_reads_the_owners_line(self) -> None:
        first = CharacterGoalFactory(character=self.sheet)
        second = CharacterGoalFactory(character=self.sheet, title="Pay the debt")

        result = CompleteGoalAction().run(actor=self.actor, goal_id=first.pk)

        assert result.success
        assert result.message == GOAL_COMPLETION_XP_MESSAGE.format(xp=10)
        assert result.message == "You completed a goal for the month. Hurray! 10 xp awarded."
        assert result.data == {"goal_id": first.pk, "xp_awarded": 10}

        result = CompleteGoalAction().run(actor=self.actor, goal_id=second.pk)

        assert result.success
        assert result.message == "You complete a goal: Pay the debt."
        assert result.data == {"goal_id": second.pk, "xp_awarded": 0}

    def test_another_characters_goal_is_refused(self) -> None:
        other = CharacterGoalFactory()
        result = CompleteGoalAction().run(actor=self.actor, goal_id=other.pk)
        assert not result.success
        assert result.message == f"'{other.pk}' not found."
        assert CharacterGoal.objects.get(pk=other.pk).status == GoalStatus.ACTIVE
