"""Module tests for the check context: the pair every roll path calls (#5381 step 3).

The rules these read from, in the owner's words and the confirmed calls:

    22. "A quirk or a goal never calls for a check of its own. The player is already making
        a check in a scene, and says that the check and its interaction are about one goal,
        one like or struggle, or both."
    28. "For every rule here, a roll succeeds when its final result is Success or better and
        fails when it is Failure or worse. A Partial Success neither earns nor costs."
    38. "A character earns at most 3 a week: one for the first roll tagged with a like that
        succeeds, one for the first roll tagged with a struggle that succeeds, ..."
    40. "A success bought with a reverie also counts toward earning a reverie."
    44. "The bonus on a check is the points of the one goal the player names."
    89. A tagged check gets its own record; nothing is stored in an ephemeral scene.
    92. "A goal's bonus can be drawn once a day, and that is one draw for the character
        across all goals ... A goal tagged after the day's bonus is used still counts as
        tagged. It adds no bonus."
        As the owner corrected it on 2026-12-06: "The goal limit should not be tied to the
        fact it is in an interaction, but that a check was done using it ... we need to
        care about it being used, even if the interaction is not recorded."
    95. A tag on an interaction with no roll "is listed in the entry's record with no
        result, earns nothing and costs nothing."

What a roll takes, pays and costs is the property in
``integration_tests/fuzz/test_tagged_roll_properties.py``; the day's budget of goal bonuses
is ``test_goal_bonus_budget_properties.py`` beside it. These are the cases neither states.
"""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

from django.db.models import RestrictedError
from django.test import TestCase, tag

from actions.constants import ResolutionPhase
from actions.types import PendingActionResolution
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result, seed_doubling_ladder
from world.game_clock.week_services import get_current_game_week
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.goals.models import GoalBonusUsage
from world.goals.services import goal_bonuses_used_today, set_character_goals
from world.mechanics.constants import (
    GOAL_PERCENT_ALL_TARGET_NAME,
    GOAL_PERCENT_CATEGORY_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.check_context import (
    open_check_context,
    open_stored_check_context,
    settle_check_context,
    store_check_context,
    tag_interaction,
)
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import ReveriePool, TaggedCheck
from world.quirks.services import delete_quirk, entry_has_record, reveries_held
from world.quirks.types import CheckContext, QuirkError
from world.scenes.action_services import _settle_request_check_context
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneActionRequestFactory,
)

SUCCESS = 1


def hold(sheet, count: int) -> None:
    """Give ``sheet`` exactly ``count`` reveries."""
    ReveriePool.objects.update_or_create(character=sheet, defaults={"held": count})


class CheckContextCase(TestCase):
    """Kathryn has a goal worth 10 points, a like and a struggle."""

    def setUp(self) -> None:
        # A rank at level 1 is 20 points here, so 10 goal points (10%) are worth 2 (#6099).
        seed_doubling_ladder()
        self.sheet = CharacterSheetFactory()
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)
        self.check_type = CheckTypeFactory()

    def open(self, **fields):
        return open_check_context(self.sheet, CheckContext(**fields), check_type=self.check_type)

    def roll(self, level: int, **fields) -> TaggedCheck | None:
        """Open a context, land a roll at ``level`` and settle it, with no interaction."""
        return settle_check_context(self.open(**fields), make_check_result(level))


class TheGoalBonus(CheckContextCase):
    def test_another_characters_draw_uses_none_of_it(self) -> None:
        other = CharacterSheetFactory()
        other_goal = CharacterGoalFactory(character=other, points=7)
        settle_check_context(
            open_check_context(other, CheckContext(goal=other_goal), check_type=None),
            make_check_result(SUCCESS),
        )

        assert self.open(goal=self.goal).goal_bonus == 2

    def test_a_goal_whose_bonus_comes_to_nothing_uses_none_of_the_budget(self) -> None:
        grant_lever(self.sheet, GOAL_PERCENT_CATEGORY_NAME, GOAL_PERCENT_ALL_TARGET_NAME, -100)

        assert self.open(goal=self.goal).goal_bonus == 0
        assert goal_bonuses_used_today(self.sheet) == 0

    def test_a_use_counted_on_an_earlier_date_leaves_today_its_budget(self) -> None:
        self.roll(SUCCESS, goal=self.goal)
        usage = GoalBonusUsage.objects.get()
        usage.day -= timedelta(days=1)
        usage.save()

        assert goal_bonuses_used_today(self.sheet) == 0
        assert self.roll(SUCCESS, goal=self.goal).goal_bonus == 2
        assert goal_bonuses_used_today(self.sheet) == 1

    def test_the_stored_records_are_not_what_the_budget_is_counted_from(self) -> None:
        # A stored roll of today that shows a bonus, with no use counted: the budget is
        # still whole, because only a use counts.
        TaggedCheck.objects.create(
            character=self.sheet,
            goal=self.goal,
            goal_bonus=2,
            game_week=get_current_game_week(),
        )

        assert self.open(goal=self.goal).goal_bonus == 2

    @tag("regression")
    def test_a_bonus_drawn_in_an_ephemeral_scene_uses_the_days_budget(self) -> None:
        """Regression for #5381. A goal's bonus drawn on a roll in an ephemeral scene used
        none of the day's budget, because the budget was counted from stored records and
        an ephemeral scene stores none. The same day's next roll drew the bonus again."""
        first = self.open(goal=self.goal)
        settle_check_context(first, make_check_result(SUCCESS), ephemeral=True)

        second = self.open(goal=self.goal)

        assert first.goal_bonus == 2
        assert second.goal_bonus == 0


class SettlingTheRoll(CheckContextCase):
    def test_an_entry_with_a_record_cannot_be_deleted(self) -> None:
        self.roll(SUCCESS, goal=self.goal, quirk=self.like)

        assert entry_has_record(self.like)
        assert entry_has_record(self.goal)
        assert not entry_has_record(self.struggle)
        with self.assertRaises(QuirkError):
            delete_quirk(self.like)
        # The database refuses too, whatever the caller.
        with self.assertRaises(RestrictedError):
            self.like.delete()

    def test_a_goal_with_a_record_is_made_inactive_when_a_save_leaves_it_out(self) -> None:
        self.roll(SUCCESS, goal=self.goal)

        set_character_goals(character=self.sheet, goals=[])

        self.goal.refresh_from_db()
        assert self.goal.status == GoalStatus.INACTIVE


class OnAnInteraction(CheckContextCase):
    def setUp(self) -> None:
        super().setUp()
        self.persona = PersonaFactory(character_sheet=self.sheet)
        self.interaction = InteractionFactory(persona=self.persona)

    def test_the_record_hangs_on_the_interaction(self) -> None:
        record = settle_check_context(
            self.open(quirk=self.like), make_check_result(SUCCESS), interaction=self.interaction
        )

        assert record.interaction == self.interaction
        assert record.interaction_timestamp == self.interaction.timestamp
        assert self.interaction.cached_tagged_checks == [record]

    def test_a_new_record_reaches_a_row_that_was_already_read(self) -> None:
        assert self.interaction.cached_tagged_checks == []

        record = tag_interaction(self.sheet, CheckContext(quirk=self.like), self.interaction)

        assert self.interaction.cached_tagged_checks == [record]


class AStoredAction(CheckContextCase):
    def setUp(self) -> None:
        super().setUp()
        self.request = SceneActionRequestFactory(
            initiator_persona=PersonaFactory(character_sheet=self.sheet)
        )

    def open_stored(self):
        return open_stored_check_context(
            self.sheet, check_type=self.check_type, scene_action_request=self.request
        )

    def test_a_paused_resolution_keeps_nothing_the_release_gave_back(self) -> None:
        """A resolution that paused before its main check resumes plain: the reverie's lift,
        the goal's bonus and the shifted difficulty leave it with the release."""
        hold(self.sheet, 1)
        store_check_context(
            CheckContext(goal=self.goal, spend_reverie=True), scene_action_request=self.request
        )
        opened = replace(self.open_stored(), difficulty_shift=2)
        pending = PendingActionResolution(
            template_id=1,
            character_id=self.sheet.pk,
            target_difficulty=10 + opened.difficulty_shift,
            resolution_context_data={},
            current_phase=ResolutionPhase.GATE_PENDING,
            extra_modifiers=3 + opened.extra_modifiers,
            outcome_lift=opened.outcome_lift,
            awaiting_confirmation=True,
        )
        assert (pending.outcome_lift, pending.extra_modifiers) == (1, 5)

        _settle_request_check_context(
            opened, self.request, SimpleNamespace(action_resolution=pending), None
        )

        assert (pending.outcome_lift, pending.extra_modifiers, pending.target_difficulty) == (
            0,
            3,
            10,
        )
        assert reveries_held(self.sheet) == 1

    def test_it_takes_exactly_one_stored_action(self) -> None:
        with self.assertRaises(ValueError):
            store_check_context(CheckContext(goal=self.goal))
