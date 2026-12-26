"""Fuzz: goal points on every save path, as properties (#5381).

The maintainer's rules, from the issue and its amendments of 2026-12-05:

    43. "A character has 30 goal points in total, and 30 is also the most one goal may hold.
    Both numbers can be raised or lowered by cards. The server checks the total and the limit
    on one goal. It checks them in character creation and in play."

    "An active goal holds a positive whole number of points: at least 1, at most the limit
    for one goal. The server must refuse an active goal with 0 points."

    "Only active goals count toward the total. A completed or retired (inactive, abandoned,
    failed) goal is kept for the historic record and does not count against the total."

The save paths are three: play (``set_character_goals``, which the web, telnet and staff
all reach), the draft's save (``CharacterDraftSerializer.validate_draft_data``) and the
finalize step (the Final Touches stage errors, and ``_build_and_create_goals``). The oracle
below is written from the rules, never read back from the code.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework import serializers

from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.serializers import CharacterDraftSerializer
from world.character_creation.services import DraftIncompleteError, _build_and_create_goals
from world.character_creation.validators import draft_goal_point_rules, get_goal_point_errors
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.goals.models import CharacterGoal
from world.goals.services import (
    get_goal_point_limit,
    get_total_goal_points,
    set_character_goals,
    validate_goal_points,
)
from world.goals.types import GoalError
from world.mechanics.constants import (
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
    GOAL_POINTS_TOTAL_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever, lever_target

BASE_TOTAL = 30
BASE_LIMIT = 30

#: Points a player might send for one goal: below 1, inside the limit, and past any total.
goal_points = st.integers(-3, 70)
point_lists = st.lists(goal_points, max_size=6)
#: What cards add to or take from the total and the limit for one goal.
total_levers = st.integers(-40, 60)
limit_levers = st.integers(-40, 40)
#: Records a character already holds: any points at all, in a status that is not active.
record_statuses = st.sampled_from(
    [GoalStatus.INACTIVE, GoalStatus.COMPLETED, GoalStatus.FAILED, GoalStatus.ABANDONED]
)
records = st.lists(st.tuples(st.integers(0, 80), record_statuses), max_size=3)


def _total(lever: int) -> int:
    """Rule 43: 30 goal points, moved by cards. A total cannot fall below nothing."""
    return max(0, BASE_TOTAL + lever)


def _limit(lever: int) -> int:
    """Rule 43: 30 on one goal, moved by cards, and never below the 1 point an active goal
    must hold."""
    return max(1, BASE_LIMIT + lever)


def _allowed(points: list[int], *, total: int, limit: int) -> bool:
    """The rules as written: each active goal holds 1 to the limit, together at most the
    total."""
    return all(1 <= held <= limit for held in points) and sum(points) <= total


def _rows(points: list[int]) -> list[dict]:
    return [{"title": f"Goal {index}", "points": held} for index, held in enumerate(points)]


class TheOneCheck(HypothesisTestCase):
    """``validate_goal_points`` refuses exactly what the rules refuse."""

    @settings(max_examples=30)
    @given(points=point_lists, total=st.integers(0, 90), limit=st.integers(1, 70))
    def test_it_passes_exactly_the_sets_the_rules_allow(
        self, points: list[int], total: int, limit: int
    ) -> None:
        try:
            validate_goal_points(points, total=total, limit=limit)
        except GoalError:
            passed = False
        else:
            passed = True
        assert passed == _allowed(points, total=total, limit=limit)


class GoalPointsInPlay(HypothesisTestCase):
    """Whatever a save sends, a character's active goals never break the rules after it."""

    @settings(max_examples=30)
    @given(
        points=point_lists,
        total_lever=total_levers,
        limit_lever=limit_levers,
        held_records=records,
        already_active=st.lists(st.integers(1, 10), max_size=3),
    )
    @example(points=[1], total_lever=0, limit_lever=-40, held_records=[], already_active=[])
    @example(points=[21], total_lever=30, limit_lever=-10, held_records=[], already_active=[])
    @example(
        points=[20, 20, 20], total_lever=30, limit_lever=-10, held_records=[], already_active=[]
    )
    @example(
        points=[30],
        total_lever=0,
        limit_lever=0,
        held_records=[(30, GoalStatus.COMPLETED), (0, GoalStatus.INACTIVE)],
        already_active=[],
    )
    def test_active_goals_stay_within_the_total_and_the_limit(
        self,
        points: list[int],
        total_lever: int,
        limit_lever: int,
        held_records: list[tuple[int, str]],
        already_active: list[int],
    ) -> None:
        sheet = CharacterSheetFactory()
        if total_lever:
            grant_lever(
                sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME, total_lever
            )
        if limit_lever:
            grant_lever(
                sheet,
                GOAL_POINTS_CATEGORY_NAME,
                GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
                limit_lever,
            )
        total, limit = _total(total_lever), _limit(limit_lever)
        assert (get_total_goal_points(sheet), get_goal_point_limit(sheet)) == (total, limit)

        for held, status in held_records:
            CharacterGoalFactory(character=sheet, points=held, status=status)
        for held in already_active:
            CharacterGoalFactory(character=sheet, points=held)
        before = sorted(
            CharacterGoal.objects.filter(character=sheet).values_list("pk", "points", "status")
        )

        try:
            set_character_goals(character=sheet, goals=_rows(points))
        except GoalError:
            saved = False
        else:
            saved = True

        # A save is taken exactly when the rules allow the set it sends. Records never
        # count: whatever points they hold, the answer is the same.
        assert saved == _allowed(points, total=total, limit=limit)

        after = sorted(
            CharacterGoal.objects.filter(character=sheet).values_list("pk", "points", "status")
        )
        active = [held for _pk, held, status in after if status == GoalStatus.ACTIVE]
        if saved:
            assert sorted(active) == sorted(points)
            assert all(1 <= held <= limit for held in active)
            assert sum(active) <= total
        else:
            assert after == before
        # No active goal ever holds 0, on either branch.
        assert all(held >= 1 for held in active)
        # The records are still there, untouched.
        kept = [row for row in after if row[2] != GoalStatus.ACTIVE]
        assert kept == [row for row in before if row[2] != GoalStatus.ACTIVE]


class GoalPointsInCharacterCreation(HypothesisTestCase):
    """The draft's save and the finalize step refuse what play refuses."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.total_target = lever_target(GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME)
        cls.limit_target = lever_target(
            GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME
        )

    def _draft_holding_cards(self, total_lever: int, limit_lever: int):
        """A draft holding one card for each lever that is not 0, as a picked card is
        stored: an entry in ``draft_data["distinctions"]``."""
        entries = []
        for target, value in ((self.total_target, total_lever), (self.limit_target, limit_lever)):
            if not value:
                continue
            card = DistinctionFactory(cost_per_rank=0, max_rank=1)
            DistinctionEffectFactory(distinction=card, target=target, value_per_rank=value)
            entries.append({"distinction_id": card.pk, "rank": 1})
        return CharacterDraftFactory(draft_data={"distinctions": entries})

    @settings(max_examples=30)
    @given(points=point_lists, total_lever=total_levers, limit_lever=limit_levers)
    def test_the_drafts_save_takes_exactly_what_the_rules_allow(
        self, points: list[int], total_lever: int, limit_lever: int
    ) -> None:
        draft = self._draft_holding_cards(total_lever, limit_lever)
        total, limit = _total(total_lever), _limit(limit_lever)
        rules = draft_goal_point_rules(draft)
        assert (rules.total, rules.limit) == (total, limit)

        try:
            CharacterDraftSerializer(instance=draft).validate_draft_data({"goals": _rows(points)})
        except serializers.ValidationError:
            saved = False
        else:
            saved = True
        assert saved == _allowed(points, total=total, limit=limit)

    @settings(max_examples=30)
    @given(points=point_lists, total_lever=total_levers, limit_lever=limit_levers)
    def test_finalize_takes_exactly_what_the_rules_allow(
        self, points: list[int], total_lever: int, limit_lever: int
    ) -> None:
        """The goals are written straight into the draft, the way a draft looks when a card
        that raised the total was dropped after the goals were saved."""
        draft = self._draft_holding_cards(total_lever, limit_lever)
        draft.draft_data["goals"] = _rows(points)
        draft.save()
        allowed = _allowed(points, total=_total(total_lever), limit=_limit(limit_lever))

        assert (get_goal_point_errors(draft) == []) == allowed

        sheet = CharacterSheetFactory()
        try:
            _build_and_create_goals(sheet.character, draft)
        except DraftIncompleteError:
            written = False
        else:
            written = True
        assert written == allowed
        active = list(
            CharacterGoal.objects.filter(character=sheet, status=GoalStatus.ACTIVE).values_list(
                "points", flat=True
            )
        )
        assert sorted(active) == (sorted(points) if allowed else [])
        assert all(held >= 1 for held in active)
