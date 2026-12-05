"""A pose says its writer is trying an action while the target has not answered (#5381).

Owner ruling of 2026-12-05: "since the other player has to respond and set the difficulty
(or reject it), we wouldn't see the result at the time of the pose, just that Kathryn is
trying to intimidate the target."

The line is read through the scene feed, as a bystander reads it. What is expected here
comes from the ruling and from the rules in ``world.scenes.pending_actions``: the action's
name and the target only, the target named as the reader knows them, no line for an action
whose result is not posed to the room, and no line once the target has answered.
"""

from datetime import timedelta
from unittest.mock import patch

from django.urls import reverse
from rest_framework.test import APITestCase

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.scenes.action_constants import ActionDelivery, ActionRequestStatus, ConsentDecision
from world.scenes.action_services import create_action_request, respond_to_action_request
from world.scenes.constants import InteractionMode, ScenePrivacyMode
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.scenes.pending_actions import POSE_WINDOW, pose_of_request
from world.scenes.tests.test_action_services import _make_pending_resolution
from world.scenes.tests.test_persona_display import _played_character

SEND = "world.scenes.interaction_services._send_changed_frame"


class PendingActionLineTests(APITestCase):
    """A public scene, a pose by Kathryn, and Aldric whom she acts on."""

    def setUp(self) -> None:
        # setUp, not setUpTestData: the rows are idmapper-shared and a request's answer
        # changes them.
        self.scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        self.template = ActionTemplateFactory(name="Intimidate")
        self.actor_account = AccountFactory()
        self.actor_sheet = _played_character(self.actor_account).character_sheet
        self.actor = self.actor_sheet.primary_persona
        self.target_account = AccountFactory()
        self.target_sheet = _played_character(self.target_account).character_sheet
        self.target = self.target_sheet.primary_persona
        self.pose = InteractionFactory(
            persona=self.actor, mode=InteractionMode.POSE, scene=self.scene
        )
        self.bystander = AccountFactory()
        _played_character(self.bystander)

    def _request(self, *, target=None, **kwargs):
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.actor,
            target_persona=target or self.target,
            action_key="intimidate",
            **kwargs,
        )
        assert request.status == ActionRequestStatus.PENDING
        assert request.action_template == self.template
        return request

    def _row(self, account, interaction=None) -> dict:
        if account is None:
            self.client.force_authenticate(user=None)
        else:
            self.client.force_authenticate(user=account)
        response = self.client.get(reverse("interaction-list"))
        wanted = (interaction or self.pose).pk
        return next(row for row in response.data["results"] if row["id"] == wanted)

    def _lines(self, account, interaction=None) -> list[str]:
        return [entry["line"] for entry in self._row(account, interaction)["pending_actions"]]

    def test_a_bystander_reads_that_she_is_trying_it(self) -> None:
        self._request()
        row = self._row(self.bystander)
        assert row["pending_actions"] == [
            {
                "action_name": "Intimidate",
                "target_name": self.target.name,
                "line": f"{self.actor.name} is trying Intimidate on {self.target.name}.",
            }
        ]

    def test_a_pose_with_no_request_has_no_line(self) -> None:
        assert self._row(self.bystander)["pending_actions"] == []

    def test_the_line_says_nothing_else_of_the_request(self) -> None:
        self._request(effort_level="extreme")
        entry = self._row(self.bystander)["pending_actions"][0]
        assert set(entry) == {"action_name", "target_name", "line"}
        assert "extreme" not in entry["line"]

    def test_the_line_goes_when_the_target_refuses(self) -> None:
        request = self._request()
        respond_to_action_request(action_request=request, decision=ConsentDecision.DENY)
        assert self._lines(self.bystander) == []

    @patch("world.scenes.action_services.start_action_resolution")
    def test_the_line_goes_when_the_target_accepts(self, resolve) -> None:
        resolve.return_value = _make_pending_resolution(success=False)
        request = self._request()
        with patch("world.scenes.action_services.accrue"):
            respond_to_action_request(action_request=request, decision=ConsentDecision.ACCEPT)
        request.refresh_from_db()
        assert request.status == ActionRequestStatus.RESOLVED
        assert self._lines(self.bystander) == []
        # The result is its own row, as before.
        result_row = self._row(self.bystander, request.result_interaction)
        assert "Failure" in result_row["content"]
        assert result_row["pending_actions"] == []

    def test_a_reader_who_knows_only_the_mask_reads_the_mask(self) -> None:
        mask = PersonaFactory(
            character_sheet=self.target_sheet, is_fake_name=True, name="stag mask"
        )
        self.target_sheet.active_persona = mask
        self.target_sheet.save(update_fields=["active_persona"])
        self._request(target=mask)

        entry = self._row(self.bystander)["pending_actions"][0]
        assert entry["target_name"] == "a man wearing a stag mask"
        assert self.target.name not in entry["line"]
        assert entry["line"] == (
            f"{self.actor.name} is trying Intimidate on a man wearing a stag mask."
        )

        staff = AccountFactory(is_staff=True)
        assert self.target.name in self._row(staff)["pending_actions"][0]["target_name"]

    def test_a_whispered_action_is_not_announced(self) -> None:
        self._request(delivery=ActionDelivery.WHISPER)
        assert self._lines(self.bystander) == []
        assert self._lines(self.actor_account) == []

    def test_an_action_whispered_by_default_is_not_announced(self) -> None:
        self.template.default_delivery = ActionDelivery.WHISPER
        self.template.save(update_fields=["default_delivery"])
        self._request()
        assert self._lines(self.bystander) == []

    def test_a_reader_who_is_not_signed_in_reads_no_line(self) -> None:
        self._request()
        assert self._row(None)["pending_actions"] == []

    def test_only_the_pose_it_was_made_with_carries_the_line(self) -> None:
        earlier = InteractionFactory(
            persona=self.actor, mode=InteractionMode.POSE, scene=self.scene
        )
        earlier.timestamp = self.pose.timestamp - timedelta(minutes=5)
        earlier.save(update_fields=["timestamp"])
        request = self._request()
        later = InteractionFactory(persona=self.actor, mode=InteractionMode.POSE, scene=self.scene)
        assert later.timestamp > request.created_at

        assert self._lines(self.bystander, earlier) == []
        assert self._lines(self.bystander, later) == []
        assert len(self._lines(self.bystander)) == 1

    def test_a_request_made_long_after_her_last_pose_goes_with_no_pose(self) -> None:
        self.pose.timestamp = self.pose.timestamp - POSE_WINDOW - timedelta(seconds=5)
        self.pose.save(update_fields=["timestamp"])
        request = self._request()
        assert pose_of_request(request) is None
        assert self._lines(self.bystander) == []

    def test_another_writers_pose_never_carries_it(self) -> None:
        other = InteractionFactory(persona=self.target, mode=InteractionMode.POSE, scene=self.scene)
        self._request()
        assert self._lines(self.bystander, other) == []

    def _seat_the_actor(self) -> None:
        """Put the actor in a room, so the pose has readers to tell."""
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.actor_sheet.character.location = room

    def test_making_and_answering_a_request_tells_the_poses_readers(self) -> None:
        self._seat_the_actor()
        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            request = self._request()
        assert send.call_count == 1
        assert send.call_args.args[1]["interaction_id"] == self.pose.pk

        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            respond_to_action_request(action_request=request, decision=ConsentDecision.DENY)
        assert send.call_count == 1
        assert send.call_args.args[1]["interaction_id"] == self.pose.pk

    def test_a_whispered_request_tells_nobody(self) -> None:
        self._seat_the_actor()
        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            self._request(delivery=ActionDelivery.WHISPER)
        assert send.call_count == 0
