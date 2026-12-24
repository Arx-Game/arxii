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
from rest_framework import status
from rest_framework.test import APIClient

from actions.definitions.scene_checks import SceneSelfCheckAction
from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, create_social_action_templates
from world.checks.gm_words import gm_word_difficulty
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome
from world.goals.factories import CharacterGoalFactory
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionInstanceFactory,
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionParticipantFactory,
    MissionTemplateFactory,
)
from world.missions.services import resolve_option
from world.progression.seeds import seed_social_engagement_kudos_category
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import StoredCheckContext, TaggedCheck
from world.quirks.services import reveries_held
from world.quirks.tests.roll_setup import hold, make_player, make_room, outcome_tiers
from world.quirks.types import CheckContext
from world.scenes.action_constants import ConsentDecision
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import (
    create_action_request,
    respond_to_action_request,
    respond_to_action_target,
)
from world.scenes.cast_services import request_technique_cast
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.level_services import scene_level
from world.scenes.models import Interaction
from world.scenes.tests.cast_test_helpers import (
    CastScenarioMixin,
    grant_technique,
    make_benign_castable_technique,
)
from world.seeds.consent import seed_social_consent_categories
from world.traits.factories import CheckSystemSetupFactory

CRASHOUT = "world.quirks.check_context.run_crashout"


class RollCase(TestCase):
    """Ysmay stands in a room with a goal worth 10 points, a like and a struggle."""

    def setUp(self) -> None:
        self.tiers = outcome_tiers()
        self.room = make_room("The Test Room")
        self.ysmay = make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)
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
            self.roll("Failure", tag_quirk_id=self.struggle.pk)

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
            self.roll("Failure", tag_quirk_id=self.struggle.pk, spend_reverie=True)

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
        assert result.message == "No such like or struggle found."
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


class ASceneAction(TestCase):
    """A social action on another player's character: declared now, rolled when the
    target's player answers (the roll set-up ruling of 2026-12-05)."""

    def setUp(self) -> None:
        patcher = patch("world.scenes.action_services.accrue")
        patcher.start()
        self.addCleanup(patcher.stop)
        seed_social_engagement_kudos_category()
        CheckSystemSetupFactory.create()
        self.tiers = outcome_tiers()
        templates = create_social_action_templates()
        # The consent groups tag each social action; one with no group is refused against a
        # player character (#5412).
        seed_social_consent_categories()
        self.template = next(t for t in templates if t.name == "Intimidate")
        self.template.refresh_from_db()
        self.scene = SceneFactory()
        self.ysmay = self.player()
        self.hobb = self.player()
        self.sheet = self.ysmay.character_sheet
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)

    @staticmethod
    def player():
        """A persona whose character a player holds, so a request waits for an answer."""
        persona = PersonaFactory()
        character = persona.character_sheet.character
        character.db_account = AccountFactory()
        character.save(update_fields=["db_account"])
        return persona

    def declare(self, context: CheckContext | None = None, **kwargs):
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.ysmay,
            target_persona=self.hobb,
            action_key="intimidate",
            check_context=context,
            **kwargs,
        )
        request.action_template = self.template
        request.save(update_fields=["action_template"])
        return request

    def accept(self, request, landing: str):
        with force_check_outcome(self.tiers[landing]) as capture:
            result = respond_to_action_request(
                action_request=request, decision=ConsentDecision.ACCEPT
            )
        return result, capture

    def test_a_request_with_no_context_rolls_as_before(self) -> None:
        request = self.declare()

        result, capture = self.accept(request, "Success")

        assert result.action_resolution.main_result.check_result.outcome == self.tiers["Success"]
        assert capture.calls[-1].extra_modifiers == 0
        assert not StoredCheckContext.objects.exists()
        assert not TaggedCheck.objects.exists()

    def test_nothing_is_taken_while_the_target_has_not_answered(self) -> None:
        hold(self.sheet, 1)

        self.declare(CheckContext(goal=self.goal, quirk=self.like, spend_reverie=True))

        assert reveries_held(self.sheet) == 1
        assert not TaggedCheck.objects.exists()
        assert StoredCheckContext.objects.count() == 1

    def test_the_answer_rolls_with_the_goal_and_records_the_roll(self) -> None:
        # Her first action of the day, so nothing else is on the roll: a fresh character
        # with no card, no condition and no fatigue adds 0 (the test above), at the
        # difficulty the request carries.
        request = self.declare(CheckContext(goal=self.goal, quirk=self.like))

        _result, capture = self.accept(request, "Success")

        main = capture.calls[-1]
        assert main.extra_modifiers == 10
        # The word the target chose, measured from the scene's level (#5429).
        assert main.target_difficulty == gm_word_difficulty(
            request.difficulty_choice, scene_level(request.scene)
        )
        record = TaggedCheck.objects.get()
        request.refresh_from_db()
        assert (record.goal, record.quirk, record.goal_bonus) == (self.goal, self.like, 10)
        assert record.interaction_id == request.result_interaction_id
        assert record.consequence_outcome.outcome == self.tiers["Success"]
        assert record.consequence_outcome.character == self.sheet
        assert reveries_held(self.sheet) == 1
        assert not StoredCheckContext.objects.exists()

    def test_a_failed_answer_crashes_out_once(self) -> None:
        request = self.declare(CheckContext(quirk=self.struggle))

        with patch(CRASHOUT) as crashout:
            self.accept(request, "Failure")

        (call,) = crashout.call_args_list
        assert call.args[1] == TaggedCheck.objects.get()
        assert reveries_held(self.sheet) == 0

    def test_the_reverie_is_taken_at_the_roll_and_lifts_it(self) -> None:
        hold(self.sheet, 1)
        request = self.declare(CheckContext(spend_reverie=True))

        result, _capture = self.accept(request, "Success")

        landed = result.action_resolution.main_result.check_result.outcome
        assert landed == self.tiers["Critical Success"]
        assert TaggedCheck.objects.get().reverie_spent is True
        assert reveries_held(self.sheet) == 0

    def test_a_reverie_gone_by_the_roll_leaves_it_unlifted(self) -> None:
        hold(self.sheet, 1)
        request = self.declare(CheckContext(quirk=self.like, spend_reverie=True))
        hold(self.sheet, 0)

        result, _capture = self.accept(request, "Success")

        landed = result.action_resolution.main_result.check_result.outcome
        assert landed == self.tiers["Success"]
        assert TaggedCheck.objects.get().reverie_spent is False

    def test_a_refused_action_takes_nothing_and_records_nothing(self) -> None:
        hold(self.sheet, 1)
        request = self.declare(CheckContext(goal=self.goal, spend_reverie=True))

        respond_to_action_request(action_request=request, decision=ConsentDecision.DENY)

        assert reveries_held(self.sheet) == 1
        assert not TaggedCheck.objects.exists()

    def test_one_action_on_two_targets_is_one_tagged_check(self) -> None:
        nell = self.player()
        request = self.declare(CheckContext(quirk=self.struggle), additional_target_personas=[nell])
        row = request.additional_targets.get()

        with patch(CRASHOUT) as crashout:
            self.accept(request, "Failure")
            with force_check_outcome(self.tiers["Failure"]):
                respond_to_action_target(action_target=row, decision=ConsentDecision.ACCEPT)

        assert TaggedCheck.objects.count() == 1
        assert crashout.call_count == 1


class ASceneActionOverTheAPI(TestCase):
    """The request a browser sends: three fields beside the action."""

    def setUp(self) -> None:
        self.room = make_room("The Test Room")
        self.ysmay = make_player("Ysmay", room=self.room)
        self.hobb = make_player("Hobb", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.scene = SceneFactory(room=self.room)
        self.client = APIClient()
        self.client.force_authenticate(user=self.ysmay.db_account)

    def post(self, **fields):
        return self.client.post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": self.sheet.primary_persona.pk,
                "target_persona": self.hobb.sheet_data.primary_persona.pk,
                "action_key": "intimidate",
                **fields,
            },
            format="json",
        )

    def test_the_three_fields_are_kept_with_the_request(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet, points=10)
        like = QuirkFactory(character=self.sheet)

        response = self.post(tag_goal_id=goal.pk, tag_quirk_id=like.pk, spend_reverie=True)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        stored = StoredCheckContext.objects.get()
        assert stored.scene_action_request_id == response.data["id"]
        assert (stored.goal, stored.quirk, stored.spend_reverie) == (goal, like, True)

    def test_a_request_with_none_of_them_keeps_nothing(self) -> None:
        response = self.post()

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert not StoredCheckContext.objects.exists()

    def test_another_characters_goal_is_refused_and_no_request_is_made(self) -> None:
        theirs = CharacterGoalFactory(character=self.hobb.sheet_data)

        response = self.post(tag_goal_id=theirs.pk)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == ["No such goal found."]
        assert not SceneActionRequest.objects.exists()


class ACastInAScene(CastScenarioMixin):
    """A technique cast in a scene resolves at once; its record hangs on the cast's line."""

    def setUp(self) -> None:
        super().setUp()
        self.tiers = outcome_tiers()
        self.technique = make_benign_castable_technique()
        grant_technique(self.caster, self.technique)
        self.sheet = self.caster.character_sheet
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)

    def cast(self, landing: str, context: CheckContext | None = None):
        with force_check_outcome(self.tiers[landing]) as capture:
            cast = request_technique_cast(
                scene=self.scene,
                initiator_persona=self.caster,
                technique=self.technique,
                check_context=context,
            )
        return cast, capture

    def landed(self, cast):
        return cast.result.action_resolution.main_result.check_result.outcome

    def test_a_cast_with_no_context_rolls_as_before(self) -> None:
        cast, capture = self.cast("Success")

        assert self.landed(cast) == self.tiers["Success"]
        assert capture.calls[-1].extra_modifiers == 0
        assert not TaggedCheck.objects.exists()
        assert not StoredCheckContext.objects.exists()

    def test_a_tagged_cast_adds_the_goal_and_records_the_result(self) -> None:
        cast, capture = self.cast("Success", CheckContext(goal=self.goal, quirk=self.like))

        assert capture.calls[-1].extra_modifiers == 10
        record = TaggedCheck.objects.get()
        assert (record.goal, record.quirk, record.goal_bonus) == (self.goal, self.like, 10)
        assert record.interaction_id == cast.outcome_interaction.pk
        # A cast stores no roll of its own; the record keeps the result tier.
        assert record.consequence_outcome is None
        assert record.outcome == self.tiers["Success"]
        assert reveries_held(self.sheet) == 1
        assert not StoredCheckContext.objects.exists()

    def test_a_reverie_lifts_the_cast(self) -> None:
        hold(self.sheet, 1)

        cast, _capture = self.cast("Success", CheckContext(spend_reverie=True))

        assert self.landed(cast) == self.tiers["Critical Success"]
        record = TaggedCheck.objects.get()
        assert record.reverie_spent is True
        assert record.outcome == self.tiers["Critical Success"]
        assert reveries_held(self.sheet) == 0

    def test_a_failed_tagged_cast_crashes_out(self) -> None:
        with patch(CRASHOUT) as crashout:
            self.cast("Failure", CheckContext(quirk=self.struggle))

        (call,) = crashout.call_args_list
        assert call.args[1] == TaggedCheck.objects.get()


class AMissionStep(TestCase):
    """A mission option that rolls: no Interaction and no stored roll, so the record
    holds the result tier itself."""

    def setUp(self) -> None:
        self.tiers = outcome_tiers()
        self.sheet = CharacterSheetFactory()
        self.template = MissionTemplateFactory(name="tagged-step", risk_tier=4)
        self.instance = MissionInstanceFactory(template=self.template)
        self.entry = MissionNodeFactory(template=self.template, key="entry", is_entry=True)
        self.actor = MissionParticipantFactory(
            instance=self.instance, character=self.sheet, is_contract_holder=True
        )
        self.option = MissionOptionFactory(
            node=self.entry,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=CheckTypeFactory(name="<Test step check>"),
        )
        for name in self.tiers:
            MissionOptionRouteFactory(
                option=self.option, outcome_tier=self.tiers[name], target_node=None
            )
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)

    def step(self, landing: str, context: CheckContext | None = None):
        with force_check_outcome(self.tiers[landing]) as capture:
            deed = resolve_option(
                self.instance, self.entry, self.option, self.actor, check_context=context
            )
        return deed, capture

    def test_a_step_with_no_context_rolls_as_before(self) -> None:
        deed, capture = self.step("Success")

        assert deed.outcome == self.tiers["Success"]
        assert capture.extra_modifiers == 0
        assert not TaggedCheck.objects.exists()

    def test_a_tagged_step_adds_the_goal_and_records_the_result(self) -> None:
        plain_difficulty = self.step("Success")[1].target_difficulty
        self.instance.refresh_from_db()

        deed, capture = self.step("Success", CheckContext(goal=self.goal, quirk=self.like))

        assert deed.outcome == self.tiers["Success"]
        assert capture.extra_modifiers == 10
        assert capture.target_difficulty == plain_difficulty
        record = TaggedCheck.objects.get()
        assert (record.goal, record.quirk, record.goal_bonus) == (self.goal, self.like, 10)
        assert record.interaction is None
        assert record.consequence_outcome is None
        assert record.outcome == self.tiers["Success"]
        assert reveries_held(self.sheet) == 1

    def test_a_reverie_lifts_the_step_and_routes_on_the_lifted_result(self) -> None:
        hold(self.sheet, 1)

        deed, _capture = self.step("Success", CheckContext(spend_reverie=True))

        assert deed.outcome == self.tiers["Critical Success"]
        assert TaggedCheck.objects.get().outcome == self.tiers["Critical Success"]
        assert reveries_held(self.sheet) == 0

    def test_a_failed_tagged_step_crashes_out(self) -> None:
        with patch(CRASHOUT) as crashout:
            self.step("Failure", CheckContext(quirk=self.struggle))

        (call,) = crashout.call_args_list
        assert call.args[1] == TaggedCheck.objects.get()
