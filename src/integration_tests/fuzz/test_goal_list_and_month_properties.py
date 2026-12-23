"""Fuzz: what a goal gives a check, how a saved list of goals changes, and the month's award
(#5697).

The rules come from the docstrings of ``world.goals.services`` and ``docs/systems/goals.md``,
which carry the maintainer's rulings on #5381:

    44. "The goal's own points, plus the flat lever, then scaled by the percent lever, in
        whole points and never below 0. Goals are never added together. A goal that is not
        active gives nothing."
    ``set_character_goals``: "A row with an ``id`` changes that goal in place, so its journal
        entries and record stay with it, and makes an inactive goal active again. A row
        without one is a new goal. An active goal the list leaves out is deleted, or made
        inactive when it has a record on it. Completed, failed and abandoned goals are never
        touched." "A goal keeps its number; a new goal takes the number after the highest the
        character holds, records included." An unknown id, one named twice, a closed goal's id
        or a row with no title is refused, and a refused save changes nothing.
    48. "The first goal a character completes in a calendar month of real time pays"
        ``QuirkConfig.goal_completion_xp`` (10); "later completions that month pay none".

The model below is a plain dictionary walked beside the database.
"""

from __future__ import annotations

from datetime import timedelta
from fractions import Fraction
from math import floor

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import CharacterGoal, GoalJournal
from world.goals.services import complete_goal, get_goal_bonus, set_character_goals
from world.goals.types import GoalError
from world.mechanics.constants import (
    GOAL_PERCENT_ALL_TARGET_NAME,
    GOAL_PERCENT_CATEGORY_NAME,
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_FLAT_BONUS_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.progression.models.rewards import ExperiencePointsData
from world.quirks.models import SINGLETON_PK, QuirkConfig
from world.stories.tests.played_by import play_as

CLOSED = (GoalStatus.COMPLETED, GoalStatus.FAILED, GoalStatus.ABANDONED)
statuses = st.sampled_from(list(GoalStatus))


class WhatAGoalGivesACheck(HypothesisTestCase):
    @settings(max_examples=40)
    @given(
        points=st.integers(1, 60),
        status=statuses,
        flat=st.integers(-70, 40),
        percent=st.integers(-150, 200),
        others=st.lists(st.integers(1, 30), max_size=2),
    )
    @example(points=10, status=GoalStatus.ACTIVE, flat=5, percent=50, others=[7])
    @example(points=10, status=GoalStatus.COMPLETED, flat=5, percent=50, others=[])
    def test_it_is_its_own_points_moved_by_the_cards_and_no_other_goals(
        self, points: int, status: str, flat: int, percent: int, others: list[int]
    ) -> None:
        sheet = CharacterSheetFactory()
        goal = CharacterGoalFactory(character=sheet, points=points, status=status)
        for held in others:
            CharacterGoalFactory(character=sheet, points=held)
        if flat:
            grant_lever(sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_FLAT_BONUS_TARGET_NAME, flat)
        if percent:
            grant_lever(sheet, GOAL_PERCENT_CATEGORY_NAME, GOAL_PERCENT_ALL_TARGET_NAME, percent)

        scaled = floor(Fraction(max(0, points + flat) * (100 + percent), 100))
        assert get_goal_bonus(goal) == (max(0, scaled) if status == GoalStatus.ACTIVE else 0)


#: One row a save sends: which goal it names (an index into every goal ever made for her, a
#: stranger's goal, or none for a new one) and whether it has a title. Points are always 1, so
#: the total and the limit (``test_goal_point_properties``) never refuse a save here.
NEW, STRANGERS = "new", "a stranger's"
row = st.tuples(
    st.one_of(st.just(NEW), st.integers(0, 7), st.integers(0, 7), st.just(STRANGERS)),
    # A blank title now and then.
    st.sampled_from([True, True, True, True, False]),
)
saves = st.lists(
    st.tuples(st.lists(row, max_size=4), st.none() | st.integers(0, 7)), min_size=1, max_size=5
)


class AListSavedAgainAndAgain(HypothesisTestCase):
    @settings(max_examples=60)
    @given(held=st.lists(st.tuples(statuses, st.booleans()), max_size=4), saves=saves)
    # Reordered, with a new goal between: each keeps its number and the new one is third.
    @example(
        held=[(GoalStatus.ACTIVE, False)] * 2,
        saves=[([(1, True), (NEW, True), (0, True)], None)],
    )
    # Left out: one with an entry on it is kept inactive, one with none is gone; then the kept
    # one is taken up again.
    @example(
        held=[(GoalStatus.ACTIVE, True), (GoalStatus.ACTIVE, False)],
        saves=[([], None), ([(0, True)], None)],
    )
    # A completed goal keeps its number and cannot be named; nor can a stranger's.
    @example(
        held=[(GoalStatus.COMPLETED, False)],
        saves=[([(NEW, True)], None), ([(0, True)], None), ([(STRANGERS, True)], None)],
    )
    @example(held=[(GoalStatus.ACTIVE, False)], saves=[([(0, True), (0, True)], None)])
    @example(held=[(GoalStatus.ACTIVE, False)], saves=[([(NEW, True), (0, False)], None)])
    def test_each_save_leaves_exactly_what_the_rules_say(
        self,
        held: list[tuple[str, bool]],
        saves: list[tuple[list[tuple[int | str, bool]], int | None]],
    ) -> None:
        sheet = CharacterSheetFactory()
        stranger = CharacterGoalFactory(title="Hers alone")
        #: Every goal she has had, by pk: [title, status, number, has an entry on it].
        model: dict[int, list] = {}
        ever: list[int] = []
        for number, (status, has_entry) in enumerate(held, start=1):
            goal = CharacterGoalFactory(
                character=sheet, title=f"Held {number}", ordinal=number, points=1, status=status
            )
            if has_entry:
                GoalJournalFactory(character=sheet, goal=goal)
            model[goal.pk] = [goal.title, status, number, has_entry]
            ever.append(goal.pk)

        for turn, (rows, write_about) in enumerate(saves):
            data, allowed = self._sent(rows, turn, model, ever, stranger.pk)

            try:
                set_character_goals(character=sheet, goals=data)
            except GoalError:
                saved = False
            else:
                saved = True
            assert saved == allowed, data

            if saved:
                self._apply(model, data)
                new = CharacterGoal.objects.filter(character=sheet).exclude(pk__in=ever)
                for goal in new.order_by("ordinal"):
                    # A new goal was given the next free number, in the order listed.
                    model[goal.pk] = model.pop(f"new {goal.ordinal}")
                    ever.append(goal.pk)
            assert {
                goal.pk: [goal.title, goal.status, goal.ordinal]
                for goal in CharacterGoal.objects.filter(character=sheet)
            } == {pk: entry[:3] for pk, entry in model.items()}

            if write_about is not None and write_about < len(ever) and ever[write_about] in model:
                GoalJournalFactory(character=sheet, goal_id=ever[write_about])
                model[ever[write_about]][3] = True

        # No entry ever lost its goal, and the stranger's goal is as it was.
        assert not GoalJournal.objects.filter(character=sheet, goal=None).exists()
        assert CharacterGoal.objects.get(pk=stranger.pk).title == "Hers alone"

    @staticmethod
    def _sent(
        rows: list[tuple[int | str, bool]],
        turn: int,
        model: dict[int, list],
        ever: list[int],
        strangers_pk: int,
    ) -> tuple[list[dict], bool]:
        """The rows as a client sends them, and whether the docstring allows the save."""
        data, named, allowed = [], [], True
        for position, (which, titled) in enumerate(rows):
            sent = {"title": f"Turn {turn} row {position}" if titled else " ", "points": 1}
            allowed = allowed and titled
            if which == STRANGERS:
                sent["id"] = strangers_pk
                allowed = False
            elif which != NEW and which < len(ever):
                pk = ever[which]
                sent["id"] = pk
                open_to_edit = pk in model and model[pk][1] not in CLOSED
                allowed = allowed and open_to_edit and pk not in named
                named.append(pk)
            data.append(sent)
        return data, allowed

    @staticmethod
    def _apply(model: dict, data: list[dict]) -> None:
        """What the docstring says an accepted save does, on the plain dictionary."""
        kept = {sent.get("id") for sent in data}
        for pk in [pk for pk, entry in model.items() if entry[1] == GoalStatus.ACTIVE]:
            if pk not in kept:
                if model[pk][3]:
                    model[pk][1] = GoalStatus.INACTIVE
                else:
                    del model[pk]
        highest = max((entry[2] for entry in model.values()), default=0)
        for sent in data:
            if "id" in sent:
                model[sent["id"]][:2] = [sent["title"], GoalStatus.ACTIVE]
            else:
                highest += 1
                model[f"new {highest}"] = [sent["title"], GoalStatus.ACTIVE, highest, False]


#: Completions already on the books before she completes one now.
BEFORE_NONE, LAST_MONTH, SOMEONE_ELSE = "none", "last month", "someone else's this month"


class TheMonthsFirstCompletion(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        before=st.sampled_from([BEFORE_NONE, LAST_MONTH, SOMEONE_ELSE]),
        completions=st.integers(1, 3),
        award=st.none() | st.integers(0, 25),
        played=st.booleans(),
    )
    @example(before=LAST_MONTH, completions=2, award=None, played=True)
    @example(before=SOMEONE_ELSE, completions=2, award=4, played=True)
    @example(before=BEFORE_NONE, completions=1, award=None, played=False)
    def test_it_pays_the_settings_amount_once_and_later_ones_pay_none(
        self, before: str, completions: int, award: int | None, played: bool
    ) -> None:
        QuirkConfig.flush_instance_cache(force=True)
        sheet = CharacterSheetFactory()
        account = AccountFactory()
        if played:
            play_as(account, sheet)
        if award is not None:
            QuirkConfig.objects.update_or_create(
                pk=SINGLETON_PK, defaults={"goal_completion_xp": award}
            )
        if before == LAST_MONTH:
            ended = timezone.localtime().replace(day=1) - timedelta(days=1)
            CharacterGoalFactory(character=sheet, status=GoalStatus.COMPLETED, completed_at=ended)
        elif before == SOMEONE_ELSE:
            CharacterGoalFactory(status=GoalStatus.COMPLETED, completed_at=timezone.now())

        # Ten with no settings row; and a character nobody plays completes for no award.
        amount = (10 if award is None else award) if played else 0
        for count in range(completions):
            goal = CharacterGoalFactory(character=sheet)
            assert complete_goal(goal).xp_awarded == (amount if count == 0 else 0)
            stored = CharacterGoal.objects.get(pk=goal.pk)
            assert stored.status == GoalStatus.COMPLETED
            assert stored.completed_at is not None
            # Done once, it cannot be done again.
            with self.assertRaises(GoalError):
                complete_goal(stored)

        tracker = ExperiencePointsData.objects.filter(account=account).first()
        assert (tracker.total_earned if tracker else 0) == amount
