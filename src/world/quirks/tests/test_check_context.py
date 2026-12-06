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

The journeys (``integration_tests/test_tagged_check_journeys.py``) run on the PostgreSQL
tier only, so these are what proves the services on the SQLite tier.
"""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.db.models import RestrictedError
from django.test import TestCase, tag

from actions.constants import ResolutionPhase
from actions.types import PendingActionResolution
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.game_clock.week_services import get_current_game_week
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.goals.models import GoalBonusUsage
from world.goals.services import goal_bonuses_used_today, set_character_goals
from world.mechanics.constants import (
    GOAL_PERCENT_ALL_TARGET_NAME,
    GOAL_PERCENT_CATEGORY_NAME,
    GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
    GOAL_POINTS_CATEGORY_NAME,
    TAGGED_CHECK_TIER_CATEGORY_NAME,
    TAGGED_CHECK_TIER_LIKE_TARGET_NAME,
    TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.check_context import (
    check_context_from_ids,
    open_check_context,
    open_stored_check_context,
    release_check_context,
    settle_check_context,
    store_check_context,
    tag_interaction,
)
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.factories import QuirkFactory
from world.quirks.models import ReveriePool, StoredCheckContext, TaggedCheck
from world.quirks.services import delete_quirk, entry_has_record, reveries_held
from world.quirks.types import CheckContext, QuirkError
from world.scenes.action_services import _settle_request_check_context
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneActionRequestFactory,
    SceneFactory,
)
from world.scenes.models import Interaction

CRASHOUT = "world.quirks.check_context.run_crashout"

SUCCESS, PARTIAL, FAILURE = 1, 0, -1


def hold(sheet, count: int) -> None:
    """Give ``sheet`` exactly ``count`` reveries."""
    ReveriePool.objects.update_or_create(character=sheet, defaults={"held": count})


class CheckContextCase(TestCase):
    """Kathryn has a goal worth 10 points, a like and a struggle."""

    def setUp(self) -> None:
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


class ReadingARequest(CheckContextCase):
    def test_a_request_that_names_nothing_has_no_context(self) -> None:
        assert check_context_from_ids(self.sheet) is None
        assert check_context_from_ids(self.sheet, goal_id="", quirk_id=None) is None

    def test_ids_arrive_as_numbers_or_as_text(self) -> None:
        context = check_context_from_ids(
            self.sheet, goal_id=str(self.goal.pk), quirk_id=self.like.pk, spend_reverie=True
        )

        assert context == CheckContext(goal=self.goal, quirk=self.like, spend_reverie=True)

    def test_another_characters_entries_are_refused(self) -> None:
        other = CharacterSheetFactory()
        with self.assertRaises(QuirkError) as goal_refusal:
            check_context_from_ids(other, goal_id=self.goal.pk)
        with self.assertRaises(QuirkError) as quirk_refusal:
            check_context_from_ids(other, quirk_id=self.like.pk)

        assert goal_refusal.exception.user_message == "No such goal found."
        assert quirk_refusal.exception.user_message == "No such like or struggle found."

    def test_an_entry_that_is_not_active_is_refused(self) -> None:
        self.goal.status = GoalStatus.INACTIVE
        self.goal.save()
        self.like.status = QuirkStatus.HIDDEN
        self.like.save()

        with self.assertRaises(QuirkError) as goal_refusal:
            check_context_from_ids(self.sheet, goal_id=self.goal.pk)
        with self.assertRaises(QuirkError) as quirk_refusal:
            check_context_from_ids(self.sheet, quirk_id=self.like.pk)

        assert goal_refusal.exception.user_message == "That goal is not active."
        assert quirk_refusal.exception.user_message == "That like or struggle is not active."

    def test_text_that_is_no_id_is_refused(self) -> None:
        with self.assertRaises(QuirkError):
            check_context_from_ids(self.sheet, goal_id="the first one")

    def test_opening_checks_the_entries_again(self) -> None:
        with self.assertRaises(QuirkError):
            open_check_context(
                CharacterSheetFactory(), CheckContext(goal=self.goal), check_type=None
            )


class TheGoalBonus(CheckContextCase):
    def test_the_named_goals_points_are_the_bonus(self) -> None:
        opened = self.open(goal=self.goal)

        assert opened.goal_bonus == 10
        assert opened.extra_modifiers == 10
        assert opened.difficulty_shift == 0
        assert opened.outcome_lift == 0

    def test_a_like_alone_adds_no_bonus(self) -> None:
        assert self.open(quirk=self.like).extra_modifiers == 0

    def test_the_second_draw_of_the_day_adds_nothing_and_is_still_tagged(self) -> None:
        self.roll(SUCCESS, goal=self.goal)

        second = self.open(goal=self.goal)
        record = settle_check_context(second, make_check_result(SUCCESS))

        assert second.goal_bonus == 0
        assert second.is_tagged
        assert record.goal == self.goal
        assert record.goal_bonus == 0

    def test_the_budget_is_one_for_the_character_across_goals(self) -> None:
        other_goal = CharacterGoalFactory(character=self.sheet, points=5, ordinal=2)
        self.roll(SUCCESS, goal=self.goal)

        assert self.open(goal=other_goal).goal_bonus == 0

    def test_another_characters_draw_uses_none_of_it(self) -> None:
        other = CharacterSheetFactory()
        other_goal = CharacterGoalFactory(character=other, points=7)
        settle_check_context(
            open_check_context(other, CheckContext(goal=other_goal), check_type=None),
            make_check_result(SUCCESS),
        )

        assert self.open(goal=self.goal).goal_bonus == 10

    def test_a_card_gives_a_second_draw(self) -> None:
        grant_lever(
            self.sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME, 1
        )

        first = self.roll(SUCCESS, goal=self.goal)
        second = self.roll(SUCCESS, goal=self.goal)
        third = self.roll(SUCCESS, goal=self.goal)

        assert [row.goal_bonus for row in (first, second, third)] == [10, 10, 0]

    def test_only_a_roll_that_got_a_bonus_uses_the_budget(self) -> None:
        self.roll(SUCCESS, goal=self.goal)
        self.roll(SUCCESS, goal=self.goal)

        assert goal_bonuses_used_today(self.sheet) == 1
        assert TaggedCheck.objects.filter(goal_bonus__gt=0).count() == 1

    def test_a_goal_whose_bonus_comes_to_nothing_uses_none_of_the_budget(self) -> None:
        grant_lever(self.sheet, GOAL_PERCENT_CATEGORY_NAME, GOAL_PERCENT_ALL_TARGET_NAME, -100)

        assert self.open(goal=self.goal).goal_bonus == 0
        assert goal_bonuses_used_today(self.sheet) == 0

    def test_the_use_is_counted_when_the_context_opens_with_no_record_of_the_roll(self) -> None:
        self.open(goal=self.goal)

        usage = GoalBonusUsage.objects.get()
        assert (usage.character, usage.used) == (self.sheet, 1)
        assert not TaggedCheck.objects.exists()

    def test_a_use_counted_on_an_earlier_date_leaves_today_its_budget(self) -> None:
        self.roll(SUCCESS, goal=self.goal)
        usage = GoalBonusUsage.objects.get()
        usage.day -= timedelta(days=1)
        usage.save()

        assert goal_bonuses_used_today(self.sheet) == 0
        assert self.roll(SUCCESS, goal=self.goal).goal_bonus == 10
        assert goal_bonuses_used_today(self.sheet) == 1

    def test_the_stored_records_are_not_what_the_budget_is_counted_from(self) -> None:
        # A stored roll of today that shows a bonus, with no use counted: the budget is
        # still whole, because only a use counts.
        TaggedCheck.objects.create(
            character=self.sheet,
            goal=self.goal,
            goal_bonus=10,
            game_week=get_current_game_week(),
        )

        assert self.open(goal=self.goal).goal_bonus == 10

    @tag("regression")
    def test_a_bonus_drawn_in_an_ephemeral_scene_uses_the_days_budget(self) -> None:
        """Regression for #5381. A goal's bonus drawn on a roll in an ephemeral scene used
        none of the day's budget, because the budget was counted from stored records and
        an ephemeral scene stores none. The same day's next roll drew the bonus again."""
        first = self.open(goal=self.goal)
        settle_check_context(first, make_check_result(SUCCESS), ephemeral=True)

        second = self.open(goal=self.goal)

        assert first.goal_bonus == 10
        assert second.goal_bonus == 0


class TheDifficultyLever(CheckContextCase):
    def test_a_card_makes_a_check_about_a_like_one_band_easier(self) -> None:
        grant_lever(
            self.sheet, TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_LIKE_TARGET_NAME, -1
        )

        assert self.open(quirk=self.like).difficulty_shift == -15
        # The lever is the like's own: a struggle reads its own target.
        assert self.open(quirk=self.struggle).difficulty_shift == 0

    def test_a_card_makes_a_check_about_a_struggle_two_bands_harder(self) -> None:
        grant_lever(
            self.sheet, TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME, 2
        )

        assert self.open(quirk=self.struggle).difficulty_shift == 30
        assert self.open(goal=self.goal).difficulty_shift == 0


class SpendingAReverie(CheckContextCase):
    def test_one_is_taken_when_the_context_opens_and_lifts_one_tier(self) -> None:
        hold(self.sheet, 2)

        opened = self.open(spend_reverie=True)

        assert opened.reverie_spent is True
        assert opened.outcome_lift == 1
        assert reveries_held(self.sheet) == 1

    def test_with_none_held_the_roll_goes_ahead_without_the_lift(self) -> None:
        opened = self.open(quirk=self.like, spend_reverie=True)
        record = settle_check_context(opened, make_check_result(SUCCESS))

        assert opened.reverie_spent is False
        assert opened.outcome_lift == 0
        assert record.reverie_spent is False

    def test_a_reverie_with_no_tag_is_recorded_and_never_crashes_out(self) -> None:
        hold(self.sheet, 1)

        with patch(CRASHOUT) as crashout:
            record = self.roll(FAILURE, spend_reverie=True)

        assert record.reverie_spent is True
        assert record.goal is None
        assert record.quirk is None
        crashout.assert_not_called()

    def test_a_reverie_asked_for_and_not_held_with_no_tag_records_nothing(self) -> None:
        assert self.roll(SUCCESS, spend_reverie=True) is None
        assert not TaggedCheck.objects.exists()


class SettlingTheRoll(CheckContextCase):
    def test_a_success_on_a_like_pays_a_reverie_once_a_week(self) -> None:
        self.roll(SUCCESS, quirk=self.like)
        self.roll(SUCCESS, quirk=self.like)

        assert reveries_held(self.sheet) == 1

    def test_a_like_and_a_struggle_each_pay_their_own(self) -> None:
        self.roll(SUCCESS, quirk=self.like)
        self.roll(SUCCESS, quirk=self.struggle)

        assert reveries_held(self.sheet) == 2

    def test_a_goal_earns_nothing_from_a_roll(self) -> None:
        self.roll(SUCCESS, goal=self.goal)

        assert reveries_held(self.sheet) == 0

    def test_a_partial_success_neither_earns_nor_costs(self) -> None:
        with patch(CRASHOUT) as crashout:
            record = self.roll(PARTIAL, goal=self.goal, quirk=self.like)

        assert reveries_held(self.sheet) == 0
        crashout.assert_not_called()
        assert record is not None

    def test_a_failure_runs_the_crashout_once_with_the_record(self) -> None:
        result = make_check_result(FAILURE)
        with patch(CRASHOUT) as crashout:
            record = settle_check_context(self.open(quirk=self.struggle), result)

        crashout.assert_called_once_with(self.sheet, record, result)
        assert reveries_held(self.sheet) == 0

    def test_a_success_bought_with_a_reverie_also_earns(self) -> None:
        """Rule 40. The lifted result is the one handed in: the roll path lifts it."""
        hold(self.sheet, 1)

        opened = self.open(quirk=self.like, spend_reverie=True)
        # A Partial Success lifted one tier is a Success.
        settle_check_context(opened, make_check_result(PARTIAL + opened.outcome_lift))

        # One spent, one earned.
        assert reveries_held(self.sheet) == 1

    def test_the_record_holds_what_the_roll_carried(self) -> None:
        hold(self.sheet, 1)

        record = self.roll(SUCCESS, goal=self.goal, quirk=self.like, spend_reverie=True)

        assert record.character == self.sheet
        assert (record.goal, record.quirk) == (self.goal, self.like)
        assert record.goal_bonus == 10
        assert record.reverie_spent is True
        assert record.note == ""
        assert record.consequence_outcome is None
        assert record.interaction is None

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

    def test_a_tag_with_no_roll_earns_nothing_and_costs_nothing(self) -> None:
        hold(self.sheet, 1)

        with patch(CRASHOUT) as crashout:
            record = tag_interaction(
                self.sheet,
                CheckContext(goal=self.goal, quirk=self.like, spend_reverie=True),
                self.interaction,
            )

        assert (record.goal, record.quirk) == (self.goal, self.like)
        assert record.consequence_outcome is None
        assert record.goal_bonus == 0
        assert record.reverie_spent is False
        assert reveries_held(self.sheet) == 1
        crashout.assert_not_called()
        # It used none of the day's draws.
        assert self.open(goal=self.goal).goal_bonus == 10

    def test_nothing_is_stored_in_an_ephemeral_scene(self) -> None:
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        unstored = Interaction.unstored(persona=self.persona, scene=scene, content="")

        with patch(CRASHOUT) as crashout:
            failed = settle_check_context(
                self.open(quirk=self.struggle), make_check_result(FAILURE), interaction=unstored
            )
        succeeded = settle_check_context(
            self.open(quirk=self.like), make_check_result(SUCCESS), ephemeral=True
        )
        tagged = tag_interaction(self.sheet, CheckContext(quirk=self.like), unstored)

        assert failed is None
        assert succeeded is None
        assert tagged is None
        assert not TaggedCheck.objects.exists()
        # The roll still counts: the success earned and the failure crashed out, on a
        # record that was never saved.
        assert reveries_held(self.sheet) == 1
        (call,) = crashout.call_args_list
        assert call.args[1].pk is None
        assert call.args[1].quirk == self.struggle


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

    def test_nothing_is_taken_until_the_roll(self) -> None:
        hold(self.sheet, 1)

        store_check_context(
            CheckContext(goal=self.goal, spend_reverie=True), scene_action_request=self.request
        )

        assert reveries_held(self.sheet) == 1
        assert goal_bonuses_used_today(self.sheet) == 0
        assert not TaggedCheck.objects.exists()

    def test_the_roll_opens_it_once(self) -> None:
        hold(self.sheet, 1)
        store_check_context(
            CheckContext(goal=self.goal, quirk=self.like, spend_reverie=True),
            scene_action_request=self.request,
        )

        first = self.open_stored()
        second = self.open_stored()

        assert (first.goal, first.quirk, first.reverie_spent) == (self.goal, self.like, True)
        assert first.goal_bonus == 10
        assert reveries_held(self.sheet) == 0
        # A second target of the same action rolls plain.
        assert second is None
        assert not StoredCheckContext.objects.exists()

    def test_an_action_with_no_context_opens_nothing(self) -> None:
        assert self.open_stored() is None

    def test_a_reverie_spent_elsewhere_before_the_roll_is_not_taken_twice(self) -> None:
        hold(self.sheet, 1)
        store_check_context(
            CheckContext(quirk=self.like, spend_reverie=True), scene_action_request=self.request
        )
        self.open(spend_reverie=True)

        opened = self.open_stored()

        assert opened.reverie_spent is False
        assert opened.quirk == self.like

    def test_an_entry_set_aside_before_the_roll_is_dropped_without_a_refusal(self) -> None:
        store_check_context(
            CheckContext(goal=self.goal, quirk=self.like), scene_action_request=self.request
        )
        self.like.status = QuirkStatus.INACTIVE
        self.like.save()

        opened = self.open_stored()

        assert opened.goal == self.goal
        assert opened.quirk is None

    def test_a_new_declaration_replaces_what_the_action_carried(self) -> None:
        store_check_context(CheckContext(goal=self.goal), scene_action_request=self.request)
        store_check_context(CheckContext(quirk=self.like), scene_action_request=self.request)

        stored = StoredCheckContext.objects.get()
        assert (stored.goal, stored.quirk) == (None, self.like)

        store_check_context(None, scene_action_request=self.request)
        assert not StoredCheckContext.objects.exists()

    def test_a_roll_that_never_happened_hands_the_context_and_the_reverie_back(self) -> None:
        hold(self.sheet, 1)
        store_check_context(
            CheckContext(goal=self.goal, quirk=self.like, spend_reverie=True),
            scene_action_request=self.request,
        )
        opened = self.open_stored()
        assert reveries_held(self.sheet) == 0

        assert goal_bonuses_used_today(self.sheet) == 1

        release_check_context(opened, scene_action_request=self.request)

        assert reveries_held(self.sheet) == 1
        assert goal_bonuses_used_today(self.sheet) == 0
        assert not TaggedCheck.objects.exists()
        # The action's next roll finds it again, and may still use the day's bonus.
        again = self.open_stored()
        assert (again.goal, again.quirk, again.reverie_spent) == (self.goal, self.like, True)
        assert again.goal_bonus == 10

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
        assert (pending.outcome_lift, pending.extra_modifiers) == (1, 13)

        _settle_request_check_context(
            opened, self.request, SimpleNamespace(action_resolution=pending), None
        )

        assert (pending.outcome_lift, pending.extra_modifiers, pending.target_difficulty) == (
            0,
            3,
            10,
        )
        assert reveries_held(self.sheet) == 1

    def test_releasing_a_roll_that_got_no_bonus_gives_no_use_back(self) -> None:
        self.roll(SUCCESS, goal=self.goal)
        store_check_context(CheckContext(goal=self.goal), scene_action_request=self.request)
        opened = self.open_stored()
        assert opened.goal_bonus == 0

        release_check_context(opened, scene_action_request=self.request)

        assert goal_bonuses_used_today(self.sheet) == 1

    def test_of_two_actions_waiting_only_the_first_to_roll_gets_the_days_bonus(self) -> None:
        other_request = SceneActionRequestFactory(initiator_persona=self.request.initiator_persona)
        store_check_context(CheckContext(goal=self.goal), scene_action_request=self.request)
        store_check_context(CheckContext(goal=self.goal), scene_action_request=other_request)
        # Declaring used nothing: both are waiting on their targets.
        assert goal_bonuses_used_today(self.sheet) == 0

        first = settle_check_context(self.open_stored(), make_check_result(SUCCESS))
        late = open_stored_check_context(
            self.sheet, check_type=self.check_type, scene_action_request=other_request
        )
        second = settle_check_context(late, make_check_result(SUCCESS))

        # The second still rolls and is still about the goal; its record shows no bonus.
        assert first.goal_bonus == 10
        assert late.extra_modifiers == 0
        assert (second.goal, second.goal_bonus) == (self.goal, 0)
        assert goal_bonuses_used_today(self.sheet) == 1

    def test_an_action_that_never_rolls_uses_none_of_the_budget(self) -> None:
        store_check_context(CheckContext(goal=self.goal), scene_action_request=self.request)
        self.request.delete()

        assert not StoredCheckContext.objects.exists()
        assert goal_bonuses_used_today(self.sheet) == 0
        assert self.open(goal=self.goal).goal_bonus == 10

    def test_releasing_returns_no_reverie_that_was_never_taken(self) -> None:
        store_check_context(
            CheckContext(quirk=self.like, spend_reverie=True), scene_action_request=self.request
        )
        opened = self.open_stored()

        release_check_context(opened, scene_action_request=self.request)

        assert reveries_held(self.sheet) == 0
        # What she asked for is kept, so the next roll asks again.
        assert StoredCheckContext.objects.get().spend_reverie is True

    def test_it_takes_exactly_one_stored_action(self) -> None:
        with self.assertRaises(ValueError):
            store_check_context(CheckContext(goal=self.goal))
