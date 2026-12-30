"""Each roll path with a check context, on the seam a caller reaches it by (#5381 step 3).

The rules, in the owner's words:

    30. "Every check a player chooses to make carries that list: a scene action, a plain
        roll, a mission step, a combat action and a cast."
    35. "A reverie is spent before the roll."
    36. "One reverie can be spent on a roll. It lifts the final result one tier."
    28. "A roll succeeds when its final result is Success or better and fails when it is
        Failure or worse. A Partial Success neither earns nor costs."

Every path at once is the property in ``integration_tests/fuzz/test_tagged_roll_properties.py``.
These are what one path alone does.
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
from world.checks.test_helpers import force_check_outcome, seed_doubling_ladder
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
from world.scenes.action_services import (
    create_action_request,
    respond_to_action_request,
    respond_to_action_target,
)
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.level_services import scene_level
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
        # A rank at level 1 is 20 points here, so 10 goal points (10%) are worth 2 (#6099).
        seed_doubling_ladder()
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

    def test_the_answer_rolls_with_the_goal_and_records_the_roll(self) -> None:
        # Her first action of the day, so nothing else is on the roll: a fresh character
        # with no card, no condition and no fatigue adds 0, at the
        # difficulty the request carries.
        request = self.declare(CheckContext(goal=self.goal, quirk=self.like))

        _result, capture = self.accept(request, "Success")

        main = capture.calls[-1]
        assert main.extra_modifiers == 2
        # The word the target chose, measured from the scene's level (#5429).
        assert main.target_difficulty == gm_word_difficulty(
            request.difficulty_choice, scene_level(request.scene)
        )
        record = TaggedCheck.objects.get()
        request.refresh_from_db()
        assert (record.goal, record.quirk, record.goal_bonus) == (self.goal, self.like, 2)
        assert record.interaction_id == request.result_interaction_id
        assert record.consequence_outcome.outcome == self.tiers["Success"]
        assert record.consequence_outcome.character == self.sheet
        assert reveries_held(self.sheet) == 1
        assert not StoredCheckContext.objects.exists()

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

    def test_a_request_with_none_of_them_keeps_nothing(self) -> None:
        response = self.post()

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert not StoredCheckContext.objects.exists()


class AMissionStep(TestCase):
    """A mission option that rolls: no Interaction and no stored roll, so the record
    holds the result tier itself."""

    def setUp(self) -> None:
        # A rank at level 1 is 20 points here, so 10 goal points (10%) are worth 2 (#6099).
        seed_doubling_ladder()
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

    def test_a_tagged_step_adds_the_goal_and_records_the_result(self) -> None:
        plain_difficulty = self.step("Success")[1].target_difficulty
        self.instance.refresh_from_db()

        deed, capture = self.step("Success", CheckContext(goal=self.goal, quirk=self.like))

        assert deed.outcome == self.tiers["Success"]
        assert capture.extra_modifiers == 2
        assert capture.target_difficulty == plain_difficulty
        record = TaggedCheck.objects.get()
        assert (record.goal, record.quirk, record.goal_bonus) == (self.goal, self.like, 2)
        assert record.interaction is None
        assert record.consequence_outcome is None
        assert record.outcome == self.tiers["Success"]
        assert reveries_held(self.sheet) == 1
