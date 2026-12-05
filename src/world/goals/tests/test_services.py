"""Tests for goals service functions."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase, tag
from django.utils import timezone

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import (
    GoalHorizon,
    GoalStatus,
)
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal, GoalApplication, GoalJournal
from world.goals.services import (
    apply_goal,
    complete_goal,
    get_daily_application_budget,
    get_goal_bonus,
    get_goal_point_limit,
    get_total_goal_points,
    log_goal_progress,
    set_character_goals,
)
from world.goals.types import GoalError
from world.mechanics.constants import (
    GOAL_PERCENT_ALL_TARGET_NAME,
    GOAL_PERCENT_CATEGORY_NAME,
    GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_FLAT_BONUS_TARGET_NAME,
    GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
    GOAL_POINTS_TOTAL_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.progression.models.rewards import ExperiencePointsData
from world.quirks.models import SINGLETON_PK, QuirkConfig, ReverieEarning, ReveriePool
from world.quirks.services import reveries_held, spend_reverie
from world.stories.tests.played_by import play_as


class GoalBonusTests(TestCase):
    """A goal's bonus: its own points, plus the flat lever, times the percent lever."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)

    def test_with_no_lever_the_bonus_is_the_goals_points(self) -> None:
        assert get_goal_bonus(self.goal) == 10

    def test_goals_never_add_together(self) -> None:
        CharacterGoalFactory(character=self.sheet, points=7)
        assert get_goal_bonus(self.goal) == 10

    def test_the_flat_lever_adds(self) -> None:
        grant_lever(self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_FLAT_BONUS_TARGET_NAME, 5)
        assert get_goal_bonus(self.goal) == 15

    def test_the_percent_lever_scales(self) -> None:
        grant_lever(self.sheet, GOAL_PERCENT_CATEGORY_NAME, GOAL_PERCENT_ALL_TARGET_NAME, 50)
        assert get_goal_bonus(self.goal) == 15

    def test_the_flat_lever_is_added_before_the_percent(self) -> None:
        grant_lever(self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_FLAT_BONUS_TARGET_NAME, 5)
        grant_lever(self.sheet, GOAL_PERCENT_CATEGORY_NAME, GOAL_PERCENT_ALL_TARGET_NAME, 50)
        # (10 + 5) * 1.5 = 22.5, in whole points.
        assert get_goal_bonus(self.goal) == 22

    def test_a_goal_that_is_not_active_gives_nothing(self) -> None:
        self.goal.status = GoalStatus.COMPLETED
        self.goal.save()
        assert get_goal_bonus(self.goal) == 0


class GoalPointNumbersTests(TestCase):
    """The total of goal points and the limit for one goal, each with its lever."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()

    def test_both_are_30_with_no_lever(self) -> None:
        assert get_total_goal_points(self.sheet) == 30
        assert get_goal_point_limit(self.sheet) == 30

    def test_a_card_raises_the_total(self) -> None:
        grant_lever(self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME, 30)
        assert get_total_goal_points(self.sheet) == 60
        assert get_goal_point_limit(self.sheet) == 30

    def test_a_card_lowers_the_limit(self) -> None:
        grant_lever(
            self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME, -25
        )
        assert get_goal_point_limit(self.sheet) == 5
        assert get_total_goal_points(self.sheet) == 30

    def test_the_limit_never_falls_below_one_point(self) -> None:
        grant_lever(
            self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME, -100
        )
        assert get_goal_point_limit(self.sheet) == 1


class SetCharacterGoalsTests(TestCase):
    """Setting the active goals: in place by id, records kept, points checked."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()

    def _active(self) -> list[tuple[str, int, str, int]]:
        return [
            (goal.title, goal.points, goal.horizon, goal.ordinal)
            for goal in CharacterGoal.objects.filter(
                character=self.sheet, status=GoalStatus.ACTIVE
            ).order_by("horizon", "ordinal")
        ]

    def test_new_goals_are_numbered_within_their_horizon(self) -> None:
        set_character_goals(
            character=self.sheet,
            goals=[
                {"title": "Win the tourney", "points": 10},
                {"title": "Found a house", "points": 15, "horizon": GoalHorizon.LONG_TERM},
                {"title": "Pay the debt", "points": 5, "description": "All of it."},
            ],
        )
        assert self._active() == [
            ("Found a house", 15, GoalHorizon.LONG_TERM, 1),
            ("Win the tourney", 10, GoalHorizon.SHORT_TERM, 1),
            ("Pay the debt", 5, GoalHorizon.SHORT_TERM, 2),
        ]

    def test_goals_can_be_set_again_at_once(self) -> None:
        set_character_goals(character=self.sheet, goals=[{"title": "First", "points": 10}])
        set_character_goals(character=self.sheet, goals=[{"title": "Second", "points": 20}])
        assert [row[0] for row in self._active()] == ["Second"]

    def test_a_named_goal_is_changed_in_place_and_keeps_its_journal(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet, title="Old", points=5, ordinal=1)
        journal = GoalJournalFactory(character=self.sheet, goal=goal)

        set_character_goals(
            character=self.sheet, goals=[{"id": goal.pk, "title": "New", "points": 12}]
        )

        goal = CharacterGoal.objects.get(pk=goal.pk)
        assert (goal.title, goal.points, goal.ordinal) == ("New", 12, 1)
        assert GoalJournal.objects.get(pk=journal.pk).goal_id == goal.pk

    def test_a_goal_left_out_is_deleted_when_it_has_no_record(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet, points=5)
        set_character_goals(character=self.sheet, goals=[])
        assert not CharacterGoal.objects.filter(pk=goal.pk).exists()

    def test_a_goal_left_out_is_made_inactive_when_it_has_a_record(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet, points=5)
        GoalJournalFactory(character=self.sheet, goal=goal)

        set_character_goals(character=self.sheet, goals=[{"title": "Other", "points": 30}])

        assert CharacterGoal.objects.get(pk=goal.pk).status == GoalStatus.INACTIVE
        # The inactive goal's 5 points count toward nothing: 30 on the new goal passed.
        assert [row[0] for row in self._active()] == ["Other"]

    def test_an_inactive_goal_named_in_the_list_is_taken_up_again(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet, points=5, status=GoalStatus.INACTIVE)
        set_character_goals(
            character=self.sheet, goals=[{"id": goal.pk, "title": goal.title, "points": 8}]
        )
        goal = CharacterGoal.objects.get(pk=goal.pk)
        assert (goal.status, goal.points) == (GoalStatus.ACTIVE, 8)

    def test_a_completed_goal_is_never_touched_and_never_counts(self) -> None:
        done = CharacterGoalFactory(
            character=self.sheet, points=30, status=GoalStatus.COMPLETED, ordinal=1
        )
        set_character_goals(character=self.sheet, goals=[{"title": "Next", "points": 30}])

        assert CharacterGoal.objects.get(pk=done.pk).status == GoalStatus.COMPLETED
        # The new goal takes the next number; the record keeps its own.
        assert self._active() == [("Next", 30, GoalHorizon.SHORT_TERM, 2)]

        with self.assertRaises(GoalError):
            set_character_goals(
                character=self.sheet, goals=[{"id": done.pk, "title": "Again", "points": 1}]
            )

    def test_a_goal_moved_to_the_other_horizon_takes_the_next_number_there(self) -> None:
        short = CharacterGoalFactory(character=self.sheet, points=5, ordinal=1)
        long = CharacterGoalFactory(
            character=self.sheet, points=5, ordinal=1, horizon=GoalHorizon.LONG_TERM
        )
        set_character_goals(
            character=self.sheet,
            goals=[
                {"id": short.pk, "title": "A", "points": 5, "horizon": GoalHorizon.LONG_TERM},
                {"id": long.pk, "title": "B", "points": 5, "horizon": GoalHorizon.SHORT_TERM},
            ],
        )
        assert self._active() == [
            ("A", 5, GoalHorizon.LONG_TERM, 2),
            ("B", 5, GoalHorizon.SHORT_TERM, 2),
        ]

    def test_another_characters_goal_is_refused(self) -> None:
        other = CharacterGoalFactory(points=5)
        with self.assertRaises(GoalError):
            set_character_goals(
                character=self.sheet, goals=[{"id": other.pk, "title": "Mine now", "points": 5}]
            )
        assert CharacterGoal.objects.get(pk=other.pk).character_id != self.sheet.pk

    def test_a_refused_save_changes_nothing(self) -> None:
        kept = CharacterGoalFactory(character=self.sheet, title="Kept", points=10, ordinal=1)
        with self.assertRaises(GoalError) as caught:
            set_character_goals(
                character=self.sheet,
                goals=[{"title": "One", "points": 20}, {"title": "Two", "points": 11}],
            )
        assert caught.exception.user_message == "Total goal points exceed the maximum of 30."
        assert self._active() == [("Kept", 10, GoalHorizon.SHORT_TERM, kept.ordinal)]

    def test_the_total_and_the_limit_follow_the_characters_levers(self) -> None:
        grant_lever(self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME, 30)
        grant_lever(
            self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME, -10
        )
        with self.assertRaises(GoalError) as caught:
            set_character_goals(character=self.sheet, goals=[{"title": "Big", "points": 21}])
        assert caught.exception.user_message == "Points on one goal exceed the maximum of 20."

        set_character_goals(
            character=self.sheet,
            goals=[{"title": f"Goal {n}", "points": 20} for n in range(3)],
        )
        assert sum(row[1] for row in self._active()) == 60


class ApplyGoalTests(TestCase):
    """Owner-claimed goal application with a per-cron-day budget (#940)."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)

    def test_apply_returns_the_goals_bonus_and_records_it(self) -> None:
        bonus = apply_goal(self.goal, context="Facing the man who burned Duskshire")

        assert bonus == 10
        application = GoalApplication.objects.get()
        assert application.bonus_granted == 10
        assert application.goal == self.goal

    def test_second_application_same_day_rejected(self) -> None:
        apply_goal(self.goal)
        with self.assertRaises(ValidationError):
            apply_goal(self.goal)

    def test_budget_is_per_character_across_goals(self) -> None:
        other_goal = CharacterGoalFactory(character=self.sheet, points=5)
        apply_goal(self.goal)
        with self.assertRaises(ValidationError):
            apply_goal(other_goal)  # one budget per character, not per goal

    def test_a_card_raises_the_budget(self) -> None:
        grant_lever(
            self.sheet,
            GOAL_POINTS_CATEGORY_NAME,
            GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
            1,
        )
        assert get_daily_application_budget(self.sheet) == 2
        apply_goal(self.goal)
        apply_goal(self.goal)  # second use allowed by the card

    def test_a_goal_that_is_not_active_spends_nothing(self) -> None:
        self.goal.status = GoalStatus.INACTIVE
        self.goal.save()
        with self.assertRaises(GoalError):
            apply_goal(self.goal)
        assert not GoalApplication.objects.exists()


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

    def test_fourth_log_in_the_same_week_grants_nothing(self) -> None:
        for i in range(3):
            self._log(f"Entry {i}")
        fourth = self._log("Fourth")

        assert fourth.xp_awarded == 0
        tracker = ExperiencePointsData.objects.get(account=self.account)
        assert tracker.total_earned == 3

    def test_entry_records_the_game_week_it_counted_against(self) -> None:
        journal = self._log("First")
        assert journal.game_week is not None

    def test_cap_resets_on_a_new_game_week(self) -> None:
        """The ladder is per game week, so a rollover restores the grant."""
        from world.game_clock.week_services import advance_game_week

        for i in range(3):
            self._log(f"Entry {i}")
        advance_game_week()

        fresh = self._log("New week")

        assert fresh.xp_awarded == 1
        tracker = ExperiencePointsData.objects.get(account=self.account)
        assert tracker.total_earned == 4

    def test_progress_is_recorded_against_one_goal(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet)
        journal = self._log("A step", goal)
        assert journal.goal == goal

    def test_progress_on_another_characters_goal_is_refused(self) -> None:
        with self.assertRaises(GoalError):
            self._log("Not mine", CharacterGoalFactory())
        assert not GoalJournal.objects.exists()


class WrittenProgressEarnsAReverieTests(TestCase):
    """#5381 ruling 38: a character earns one reverie a week "for the first written
    progress on a goal", and ruling 41: "While a character holds 7, an earning is not used
    up. It waits until the character holds fewer than 7." """

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.goal = CharacterGoalFactory(character=self.sheet)

    def _log(self, goal: CharacterGoal | None) -> GoalJournal:
        return log_goal_progress(
            character=self.sheet, goal=goal, title="A step", content="Progress notes."
        )

    def test_the_weeks_first_entry_on_a_goal_pays_one_and_later_entries_none(self) -> None:
        self._log(self.goal)
        assert reveries_held(self.sheet) == 1

        self._log(self.goal)
        self._log(CharacterGoalFactory(character=self.sheet))
        assert reveries_held(self.sheet) == 1
        earning = ReverieEarning.objects.get(character=self.sheet)
        assert (earning.source, earning.count) == ("goal", 1)

    def test_a_reflection_that_names_no_goal_pays_none(self) -> None:
        self._log(None)
        assert reveries_held(self.sheet) == 0
        assert not ReverieEarning.objects.exists()

    def test_a_new_game_week_pays_again(self) -> None:
        from world.game_clock.week_services import advance_game_week

        self._log(self.goal)
        advance_game_week()
        self._log(self.goal)
        assert reveries_held(self.sheet) == 2

    def test_an_entry_written_while_holding_the_limit_leaves_the_week_open(self) -> None:
        ReveriePool.objects.create(character=self.sheet, held=7)

        self._log(self.goal)
        assert reveries_held(self.sheet) == 7
        assert not ReverieEarning.objects.exists()

        assert spend_reverie(self.sheet) is True
        self._log(self.goal)
        assert reveries_held(self.sheet) == 7
        assert ReverieEarning.objects.get(character=self.sheet).count == 1


class CompleteGoalTests(TestCase):
    """The first goal completed in a calendar month pays 10 XP; later ones pay none."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)

    def _earned(self) -> int:
        tracker = ExperiencePointsData.objects.filter(account=self.account).first()
        return tracker.total_earned if tracker else 0

    def test_the_months_first_completion_pays_and_the_second_does_not(self) -> None:
        first = CharacterGoalFactory(character=self.sheet)
        second = CharacterGoalFactory(character=self.sheet)

        completion = complete_goal(first)

        assert completion.xp_awarded == 10
        first = CharacterGoal.objects.get(pk=first.pk)
        assert first.status == GoalStatus.COMPLETED
        assert first.completed_at is not None
        assert self._earned() == 10

        assert complete_goal(second).xp_awarded == 0
        assert CharacterGoal.objects.get(pk=second.pk).status == GoalStatus.COMPLETED
        assert self._earned() == 10

    def test_a_completion_in_an_earlier_month_does_not_use_this_months_award(self) -> None:
        last_month = timezone.localtime().replace(day=1) - timedelta(days=1)
        CharacterGoalFactory(
            character=self.sheet, status=GoalStatus.COMPLETED, completed_at=last_month
        )
        assert complete_goal(CharacterGoalFactory(character=self.sheet)).xp_awarded == 10

    def test_another_characters_completion_does_not_use_the_award(self) -> None:
        CharacterGoalFactory(status=GoalStatus.COMPLETED, completed_at=timezone.now())
        assert complete_goal(CharacterGoalFactory(character=self.sheet)).xp_awarded == 10

    def test_a_goal_that_is_not_active_cannot_be_completed(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet)
        complete_goal(goal)
        with self.assertRaises(GoalError):
            complete_goal(goal)
        assert self._earned() == 10

    def test_a_character_nobody_plays_completes_a_goal_for_no_award(self) -> None:
        goal = CharacterGoalFactory()
        assert complete_goal(goal).xp_awarded == 0
        assert CharacterGoal.objects.get(pk=goal.pk).status == GoalStatus.COMPLETED

    def test_the_award_is_the_settings_rows_amount(self) -> None:
        QuirkConfig.objects.create(pk=SINGLETON_PK, goal_completion_xp=4)

        assert complete_goal(CharacterGoalFactory(character=self.sheet)).xp_awarded == 4
        assert self._earned() == 4
