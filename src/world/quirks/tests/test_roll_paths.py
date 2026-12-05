"""Each roll path with a check context, on the seam a caller reaches it by (#5381 step 3).

The rules, in the owner's words:

    30. "Every check a player chooses to make carries that list: a scene action, a plain
        roll, a mission step, a combat action and a cast."
    35. "A reverie is spent before the roll."
    36. "One reverie can be spent on a roll. It lifts the final result one tier."
    28. "A roll succeeds when its final result is Success or better and fails when it is
        Failure or worse. A Partial Success neither earns nor costs."

A request that names no goal, no quirk and no reverie must behave exactly as it did before
this step; the paths' own test modules prove that, and each class here says it once more.
"""

from unittest.mock import patch

from django.test import TestCase

from actions.definitions.scene_checks import SceneSelfCheckAction
from evennia_extensions.factories import RoomProfileFactory
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome
from world.goals.factories import CharacterGoalFactory
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import TaggedCheck
from world.quirks.services import reveries_held
from world.quirks.tests.roll_setup import hold, make_player, make_room, outcome_tiers
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction

CRASHOUT = "world.quirks.check_context.run_crashout"


class RollCase(TestCase):
    """Ysmay stands in a room with a goal worth 10 points, a like and a hang-up."""

    def setUp(self) -> None:
        self.tiers = outcome_tiers()
        self.room = make_room("The Test Room")
        self.ysmay = make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.hang_up = QuirkFactory(character=self.sheet, kind=QuirkKind.HANG_UP)
        self.check = CheckTypeFactory(name="<Test check>")


class APlainRoll(RollCase):
    """``scene_self_check``: the roll happens at once."""

    def roll(self, landing: str, **kwargs):
        with force_check_outcome(self.tiers[landing]) as capture:
            result = SceneSelfCheckAction().run(
                actor=self.ysmay, check_type_ref=self.check.pk, difficulty="normal", **kwargs
            )
        return result, capture

    def test_a_roll_with_no_context_writes_no_record_and_adds_nothing(self) -> None:
        result, capture = self.roll("Success")

        assert result.success, result.message
        assert capture.extra_modifiers == 0
        assert not TaggedCheck.objects.exists()
        assert reveries_held(self.sheet) == 0

    def test_a_tagged_success_adds_the_goal_and_pays_the_like(self) -> None:
        plain_difficulty = self.roll("Success")[1].target_difficulty

        result, capture = self.roll("Success", tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk)

        assert result.success, result.message
        assert capture.extra_modifiers == 10
        assert capture.target_difficulty == plain_difficulty
        record = TaggedCheck.objects.get()
        assert (record.goal, record.quirk) == (self.goal, self.like)
        assert record.goal_bonus == 10
        assert record.reverie_spent is False
        # The record points at the stored roll and at the line the roll printed.
        outcome = ConsequenceOutcome.objects.latest("pk")
        assert record.consequence_outcome == outcome
        assert record.interaction_id == outcome.action_interaction_id
        assert record.consequence_outcome.outcome == self.tiers["Success"]
        assert reveries_held(self.sheet) == 1

    def test_a_tagged_failure_crashes_out_and_pays_nothing(self) -> None:
        with patch(CRASHOUT) as crashout:
            self.roll("Failure", tag_quirk_id=self.hang_up.pk)

        record = TaggedCheck.objects.get()
        (call,) = crashout.call_args_list
        assert call.args[0] == self.sheet
        assert call.args[1] == record
        assert call.args[2].outcome == self.tiers["Failure"]
        assert reveries_held(self.sheet) == 0

    def test_a_partial_success_neither_earns_nor_costs(self) -> None:
        with patch(CRASHOUT) as crashout:
            self.roll("Partial Success", tag_quirk_id=self.like.pk)

        crashout.assert_not_called()
        assert reveries_held(self.sheet) == 0
        assert TaggedCheck.objects.count() == 1

    def test_a_reverie_lifts_the_result_one_tier(self) -> None:
        hold(self.sheet, 2)

        result, _capture = self.roll("Success", spend_reverie=True)

        assert result.success, result.message
        assert "Critical Success" in result.message
        record = TaggedCheck.objects.get()
        assert record.reverie_spent is True
        assert record.consequence_outcome.outcome == self.tiers["Critical Success"]
        assert reveries_held(self.sheet) == 1

    def test_a_lifted_failure_is_judged_on_the_lifted_result(self) -> None:
        """A Failure lifted to a Partial Success is no failure: no crashout (rule 28)."""
        hold(self.sheet, 1)

        with patch(CRASHOUT) as crashout:
            self.roll("Failure", tag_quirk_id=self.hang_up.pk, spend_reverie=True)

        crashout.assert_not_called()
        assert reveries_held(self.sheet) == 0

    def test_with_no_reverie_held_the_roll_goes_ahead_unlifted(self) -> None:
        result, _capture = self.roll("Success", tag_quirk_id=self.like.pk, spend_reverie=True)

        assert result.success, result.message
        record = TaggedCheck.objects.get()
        assert record.reverie_spent is False
        assert record.consequence_outcome.outcome == self.tiers["Success"]

    def test_another_characters_entry_is_refused_before_anything_rolls(self) -> None:
        hobb = make_player("Hobb", room=self.room)
        theirs = QuirkFactory(character=hobb.sheet_data)
        hold(self.sheet, 1)

        result, capture = self.roll("Success", tag_quirk_id=theirs.pk, spend_reverie=True)

        assert not result.success
        assert result.message == "No such like or hang-up found."
        assert capture.calls == []
        assert reveries_held(self.sheet) == 1
        assert not Interaction.objects.exists()

    def test_nothing_is_stored_in_an_ephemeral_scene(self) -> None:
        profile = RoomProfileFactory(objectdb=self.room)
        profile.is_public = False
        profile.save()
        SceneFactory(location=profile, privacy_mode=ScenePrivacyMode.EPHEMERAL)
        hold(self.sheet, 1)

        result, _capture = self.roll("Success", tag_quirk_id=self.like.pk, spend_reverie=True)

        assert result.success, result.message
        assert "Critical Success" in result.message
        assert not TaggedCheck.objects.exists()
        # The reverie was spent and the success earned one back.
        assert reveries_held(self.sheet) == 1
