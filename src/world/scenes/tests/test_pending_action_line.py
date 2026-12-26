"""An interaction says its writer is trying an action while the target has not answered (#5381).

Owner rulings of 2026-12-05 and 2026-12-06: "'Tehom is trying to intimidate Ser Aldric'
would be correct."; "'Sharlotte is trying to seduce Ser Aldric into leaving with her' adds
a lot more context for the check"; "whether the check shows at all does depend on whether
the pose is public- like if a seduce is attached to a whisper, only the target is gonna
see that."; an action taken with no pose shows the room nothing until its result.

The line is read through the scene feed, as each reader reads it. What is expected here
comes from those rulings and from the rules in ``world.scenes.pending_actions``: the act,
the target and the aim only; the target named as the reader knows them; the line on the
interaction the request was sent with and nowhere else, so its readers are that
interaction's readers; and no line once the target has answered.
"""

from unittest.mock import patch
import uuid

from django.core.exceptions import ValidationError
from django.test import tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.scenes.action_constants import (
    ACTION_AIM_MAX_LENGTH,
    ActionDelivery,
    ActionRequestStatus,
    ConsentDecision,
)
from world.scenes.action_services import create_action_request, respond_to_action_request
from world.scenes.constants import InteractionMode, PersonaType, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    PlaceFactory,
    PlacePresenceFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.interaction_services import create_interaction
from world.scenes.models import PoseSubmission
from world.scenes.pending_actions import (
    MSG_AIM_NEEDS_TARGET,
    MSG_AIM_ONE_LINE,
    MSG_AIM_TOO_LONG,
    MSG_INTERACTION_NOT_YOURS,
    own_attempt_line,
)
from world.scenes.tests.test_action_services import _make_pending_resolution
from world.scenes.tests.test_persona_display import _played_character

SEND = "world.scenes.interaction_services._send_changed_frame"
_POSE = object()


class _SceneWithAnAction(APITestCase):
    """A public scene, a pose by Kathryn, and Aldric whom she acts on."""

    def setUp(self) -> None:
        # setUp, not setUpTestData: the rows are idmapper-shared and a request's answer
        # changes them.
        self.scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        self.template = ActionTemplateFactory(
            name="Intimidate", attempt_phrase="intimidate {target}"
        )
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

    def _request(self, *, target=None, source=_POSE, action_key="intimidate", **kwargs):
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.actor,
            target_persona=target or self.target,
            action_key=action_key,
            source_interaction=self.pose if source is _POSE else source,
            **kwargs,
        )
        assert request.status == ActionRequestStatus.PENDING
        return request

    def _row(self, account, interaction=None) -> dict | None:
        """The feed row ``account`` is sent for the interaction, or None when sent none."""
        self.client.force_authenticate(user=account)
        response = self.client.get(reverse("interaction-list"))
        wanted = (interaction or self.pose).pk
        return next((row for row in response.data["results"] if row["id"] == wanted), None)

    def _lines(self, account, interaction=None) -> list[str]:
        row = self._row(account, interaction)
        assert row is not None
        return [entry["line"] for entry in row["pending_actions"]]


class PendingActionLineTests(_SceneWithAnAction):
    def test_a_reader_of_the_pose_reads_what_she_is_trying(self) -> None:
        self._request()
        row = self._row(self.bystander)
        assert row["pending_actions"] == [
            {
                "action_name": "Intimidate",
                "target_name": self.target.name,
                "line": f"{self.actor.name} is trying to intimidate {self.target.name}.",
            }
        ]

    def test_the_aim_is_the_tail_of_the_sentence(self) -> None:
        request = self._request(aim="  into leaving with her  ")
        assert request.aim == "into leaving with her"
        assert self._lines(self.bystander) == [
            f"{self.actor.name} is trying to intimidate {self.target.name} into leaving with her."
        ]

    def test_an_aim_that_ends_its_own_sentence_gets_no_second_full_stop(self) -> None:
        self._request(aim="to open the gate!")
        assert self._lines(self.bystander) == [
            f"{self.actor.name} is trying to intimidate {self.target.name} to open the gate!"
        ]

    def test_a_blank_phrase_reads_as_the_actions_name_and_the_target(self) -> None:
        self.template.attempt_phrase = ""
        self.template.save(update_fields=["attempt_phrase"])
        self._request()
        assert self._lines(self.bystander) == [
            f"{self.actor.name} is trying to intimidate {self.target.name}."
        ]

    def test_the_phrase_places_the_target_inside_it(self) -> None:
        ActionTemplateFactory(name="Calm", key="restore_sense", attempt_phrase="calm {target} down")
        self._request(action_key="restore_sense")
        assert self._lines(self.bystander) == [
            f"{self.actor.name} is trying to calm {self.target.name} down."
        ]

    def test_the_phrase_may_use_the_targets_pronouns(self) -> None:
        self.template.attempt_phrase = "talk {target} out of {their} rage"
        self.template.save(update_fields=["attempt_phrase"])
        self.target_sheet.pronoun_possessive = "his"
        self.target_sheet.save(update_fields=["pronoun_possessive"])
        self._request()
        assert self._lines(self.bystander) == [
            f"{self.actor.name} is trying to talk {self.target.name} out of his rage."
        ]

    def test_a_pose_with_no_request_has_no_line(self) -> None:
        assert self._row(self.bystander)["pending_actions"] == []

    def test_an_action_sent_with_no_interaction_shows_nothing(self) -> None:
        """The pose just before it is not guessed to be its pose: nothing was stored."""
        request = self._request(source=None)
        assert request.source_interaction_id is None
        assert self._lines(self.bystander) == []
        assert self._lines(self.actor_account) == []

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
        self.target_sheet.pronoun_possessive = "his"
        self.target_sheet.save(update_fields=["active_persona", "pronoun_possessive"])
        self.template.attempt_phrase = "talk {target} out of {their} rage"
        self.template.save(update_fields=["attempt_phrase"])
        self._request(target=mask)

        entry = self._row(self.bystander)["pending_actions"][0]
        # The noun is the gender the mask presents, never the true character's (#5403); this
        # mask claims none.
        assert entry["target_name"] == "a person wearing a stag mask"
        assert self.target.name not in entry["line"]
        # Behind a mask the pronouns are the neutral ones, never the true character's.
        assert entry["line"] == (
            f"{self.actor.name} is trying to talk a person wearing a stag mask out of their rage."
        )

        staff = AccountFactory(is_staff=True)
        assert self.target.name in self._row(staff)["pending_actions"][0]["target_name"]

    @tag("regression")
    def test_a_reader_who_cannot_see_behind_an_alternate_identity_reads_neutral_pronouns(
        self,
    ) -> None:
        """Regression for #5381. A named alternate identity keeps its link to the real
        character hidden, so a reader outside it reads neutral pronouns, as behind a mask.
        The character's own player reads the real ones."""
        alternate = PersonaFactory(
            character_sheet=self.target_sheet,
            persona_type=PersonaType.ESTABLISHED,
            name="Brother Tuck",
        )
        self.target_sheet.active_persona = alternate
        self.target_sheet.pronoun_possessive = "his"
        self.target_sheet.save(update_fields=["active_persona", "pronoun_possessive"])
        self.template.attempt_phrase = "talk {target} out of {their} rage"
        self.template.save(update_fields=["attempt_phrase"])
        self._request(target=alternate)

        assert self._lines(self.bystander) == [
            f"{self.actor.name} is trying to talk Brother Tuck out of their rage."
        ]
        assert self._lines(self.target_account) == [
            f"{self.actor.name} is trying to talk Brother Tuck out of his rage."
        ]

    def test_a_reader_who_is_not_signed_in_reads_no_line(self) -> None:
        self._request()
        assert self._row(None)["pending_actions"] == []

    def test_only_the_interaction_it_was_sent_with_carries_the_line(self) -> None:
        earlier = InteractionFactory(
            persona=self.actor, mode=InteractionMode.POSE, scene=self.scene
        )
        self._request()
        later = InteractionFactory(persona=self.actor, mode=InteractionMode.POSE, scene=self.scene)

        assert self._lines(self.bystander, earlier) == []
        assert self._lines(self.bystander, later) == []
        assert len(self._lines(self.bystander)) == 1


class EachDeliveryHasItsOwnReadersTests(_SceneWithAnAction):
    """The line's readers are the readers of the interaction it was sent with."""

    def test_a_pose_to_the_room_is_read_by_the_room(self) -> None:
        self._request()
        for account in (self.bystander, self.target_account, self.actor_account):
            assert len(self._lines(account)) == 1

    def test_a_say_carries_it_to_the_room(self) -> None:
        said = InteractionFactory(persona=self.actor, mode=InteractionMode.SAY, scene=self.scene)
        self._request(source=said)
        assert len(self._lines(self.bystander, said)) == 1

    def test_on_a_whisper_only_the_target_and_the_writer_read_it(self) -> None:
        whisper = create_interaction(
            persona=self.actor,
            content="Come away with me.",
            mode=InteractionMode.WHISPER,
            scene=self.scene,
            receivers=[self.target],
        )
        self._request(source=whisper, aim="into leaving with her")

        expected = [
            f"{self.actor.name} is trying to intimidate {self.target.name} into leaving with her."
        ]
        assert self._lines(self.target_account, whisper) == expected
        assert self._lines(self.actor_account, whisper) == expected
        # A bystander is sent no such row at all, and the pose beside it says nothing.
        assert self._row(self.bystander, whisper) is None
        assert self._lines(self.bystander) == []

    @tag("regression")
    @patch("world.scenes.action_services.start_action_resolution")
    def test_a_whispered_actions_result_is_read_by_the_whispers_readers_alone(
        self, resolve
    ) -> None:
        """Regression for #5381. The result of a whispered action reached the whole room.

        The action's row routes to the room by default. Read through the feed each
        account is sent: the target and the writer get the result, a bystander gets no
        such row.
        """
        resolve.return_value = _make_pending_resolution(success=False)
        whisper = create_interaction(
            persona=self.actor,
            content="Come away with me.",
            mode=InteractionMode.WHISPER,
            scene=self.scene,
            receivers=[self.target],
        )
        request = self._request(source=whisper, aim="into leaving with her")
        with patch("world.scenes.action_services.accrue"):
            respond_to_action_request(action_request=request, decision=ConsentDecision.ACCEPT)
        request.refresh_from_db()
        assert request.status == ActionRequestStatus.RESOLVED

        result = request.result_interaction
        assert "Failure" in self._row(self.target_account, result)["content"]
        assert "Failure" in self._row(self.actor_account, result)["content"]
        assert self._row(self.bystander, result) is None

    def test_on_table_talk_the_table_reads_it_and_the_rest_of_the_room_does_not(self) -> None:
        place = PlaceFactory()
        tablemate_account = AccountFactory()
        tablemate = _played_character(tablemate_account).character_sheet.primary_persona
        for persona in (self.actor, self.target, tablemate):
            PlacePresenceFactory(place=place, persona=persona)
        table_talk = create_interaction(
            persona=self.actor,
            content="leans across the table.",
            mode=InteractionMode.POSE,
            scene=self.scene,
            place=place,
        )
        self._request(source=table_talk)

        assert len(self._lines(tablemate_account, table_talk)) == 1
        assert len(self._lines(self.target_account, table_talk)) == 1
        assert self._row(self.bystander, table_talk) is None
        assert self._lines(self.bystander) == []

    def test_how_the_result_is_delivered_does_not_decide_it(self) -> None:
        """A whispered RESULT on an action sent with a public pose: the pose's readers read it."""
        self._request(delivery=ActionDelivery.WHISPER)
        assert len(self._lines(self.bystander)) == 1

    def test_an_ephemeral_scene_stores_no_interaction_so_nothing_is_linked(self) -> None:
        ephemeral = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        unstored = create_interaction(
            persona=self.actor,
            content="smiles.",
            mode=InteractionMode.POSE,
            scene=ephemeral,
        )
        assert unstored.is_unstored
        request = create_action_request(
            scene=ephemeral,
            initiator_persona=self.actor,
            target_persona=self.target,
            action_key="intimidate",
            source_interaction=unstored,
        )
        assert request.source_interaction_id is None


class TheStoredLinkTests(_SceneWithAnAction):
    """The request names the interaction it goes with; nothing is guessed."""

    def test_the_request_keeps_the_interaction_it_was_sent_with(self) -> None:
        assert self._request().source_interaction_id == self.pose.pk

    def test_another_writers_interaction_is_refused(self) -> None:
        theirs = InteractionFactory(
            persona=self.target, mode=InteractionMode.POSE, scene=self.scene
        )
        with self.assertRaises(ValidationError) as caught:
            self._request(source=theirs)
        assert caught.exception.messages == [MSG_INTERACTION_NOT_YOURS]

    def test_an_interaction_in_another_scene_is_refused(self) -> None:
        elsewhere = InteractionFactory(
            persona=self.actor, mode=InteractionMode.POSE, scene=SceneFactory()
        )
        with self.assertRaises(ValidationError) as caught:
            self._request(source=elsewhere)
        assert caught.exception.messages == [MSG_INTERACTION_NOT_YOURS]

    def test_another_face_of_the_same_character_may_have_written_it(self) -> None:
        mask = PersonaFactory(character_sheet=self.actor_sheet, name="grey hood")
        hooded = InteractionFactory(persona=mask, mode=InteractionMode.POSE, scene=self.scene)
        assert self._request(source=hooded).source_interaction_id == hooded.pk

    def _seat_the_actor(self):
        """Put the actor and the target in a room, so the interaction has readers to tell."""
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.actor_sheet.character.location = room
        self.target_sheet.character.location = room
        return room

    def test_making_and_answering_a_request_tells_the_interactions_readers(self) -> None:
        self._seat_the_actor()
        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            request = self._request()
        assert send.call_count == 1
        assert send.call_args.args[1]["interaction_id"] == self.pose.pk

        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            respond_to_action_request(action_request=request, decision=ConsentDecision.DENY)
        assert send.call_count == 1
        assert send.call_args.args[1]["interaction_id"] == self.pose.pk

    def test_a_request_with_no_interaction_tells_nobody(self) -> None:
        self._seat_the_actor()
        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            self._request(source=None)
        assert send.call_count == 0

    def test_a_whispers_frame_goes_to_the_whispers_own_readers(self) -> None:
        self._seat_the_actor()
        whisper = create_interaction(
            persona=self.actor,
            content="Come away with me.",
            mode=InteractionMode.WHISPER,
            scene=self.scene,
            receivers=[self.target],
        )
        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            self._request(source=whisper)
        assert send.call_count == 1
        told = {obj.pk for obj in send.call_args.args[0]}
        assert told == {self.actor_sheet.character.pk, self.target_sheet.character.pk}


class TheAimTests(_SceneWithAnAction):
    """The aim is one optional short line, checked on every path that takes it."""

    def test_an_aim_longer_than_the_limit_is_refused(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            self._request(aim="x" * (ACTION_AIM_MAX_LENGTH + 1))
        assert caught.exception.messages == [MSG_AIM_TOO_LONG]

    def test_an_aim_of_exactly_the_limit_is_kept(self) -> None:
        aim = "x" * ACTION_AIM_MAX_LENGTH
        assert self._request(aim=aim).aim == aim

    def test_an_aim_on_two_lines_is_refused(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            self._request(aim="to open\nthe gate")
        assert caught.exception.messages == [MSG_AIM_ONE_LINE]

    def test_an_action_on_nobody_takes_no_aim(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            create_action_request(
                scene=self.scene,
                initiator_persona=self.actor,
                target_persona=None,
                action_key="intimidate",
                aim="to open the gate",
            )
        assert caught.exception.messages == [MSG_AIM_NEEDS_TARGET]

    def test_the_initiator_is_told_what_they_try_in_the_actions_phrase(self) -> None:
        ActionTemplateFactory(name="Calm", key="restore_sense", attempt_phrase="calm {target} down")
        request = self._request(action_key="restore_sense", aim="before the guards come")
        assert own_attempt_line(request) == (
            f"You try to calm {self.target.name} down before the guards come."
        )


class TheRequestEndpointTests(_SceneWithAnAction):
    """The web sends the aim and names the send the action goes with."""

    def setUp(self) -> None:
        super().setUp()
        # A request reaches only somebody who is there.
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.actor_sheet.character.location = room
        self.target_sheet.character.location = room
        SceneParticipationFactory(scene=self.scene, account=self.actor_account)
        self.send_id = uuid.uuid4()
        PoseSubmission.objects.create(
            persona=self.actor,
            client_request_id=self.send_id,
            interaction_id=self.pose.pk,
            timestamp=self.pose.timestamp,
        )
        self.client.force_authenticate(user=self.actor_account)

    def _post(self, **extra):
        body = {
            "scene": self.scene.pk,
            "initiator_persona": self.actor.pk,
            "target_persona": self.target.pk,
            "action_key": "intimidate",
            **extra,
        }
        return self.client.post(reverse("sceneactionrequest-list"), body, format="json")

    def test_the_request_is_stored_with_the_send_it_names_and_its_aim(self) -> None:
        response = self._post(
            interaction_request_id=str(self.send_id), aim=" into leaving with her "
        )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["aim"] == "into leaving with her"
        assert response.data["attempt_line"] == (
            f"{self.actor.name} is trying to intimidate {self.target.name} into leaving with her."
        )
        assert self._lines(self.bystander) == [response.data["attempt_line"]]

    def test_the_target_reads_the_aim_on_their_prompt(self) -> None:
        created = self._post(aim="to open the gate")
        self.client.force_authenticate(user=self.target_account)
        response = self.client.get(reverse("sceneactionrequest-detail", args=[created.data["id"]]))
        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["attempt_line"] == (
            f"{self.actor.name} is trying to intimidate {self.target.name} to open the gate."
        )

    def test_a_request_that_names_no_send_shows_the_room_nothing(self) -> None:
        response = self._post()
        assert response.status_code == status.HTTP_201_CREATED, response.data
        self.client.force_authenticate(user=self.bystander)
        assert self._lines(self.bystander) == []

    def test_a_send_that_is_not_the_initiators_own_is_refused(self) -> None:
        theirs = uuid.uuid4()
        their_pose = InteractionFactory(
            persona=self.target, mode=InteractionMode.POSE, scene=self.scene
        )
        PoseSubmission.objects.create(
            persona=self.target,
            client_request_id=theirs,
            interaction_id=their_pose.pk,
            timestamp=their_pose.timestamp,
        )
        for unknown in (theirs, uuid.uuid4()):
            response = self._post(interaction_request_id=str(unknown))
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            assert response.data["detail"] == [MSG_INTERACTION_NOT_YOURS]

    def test_a_send_in_an_ephemeral_scene_links_nothing(self) -> None:
        ephemeral_send = uuid.uuid4()
        PoseSubmission.objects.create(persona=self.actor, client_request_id=ephemeral_send)
        response = self._post(interaction_request_id=str(ephemeral_send))
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert self._lines(self.bystander) == []

    def test_an_aim_too_long_or_on_two_lines_is_refused(self) -> None:
        too_long = self._post(aim="x" * (ACTION_AIM_MAX_LENGTH + 1))
        assert too_long.status_code == status.HTTP_400_BAD_REQUEST
        assert "aim" in too_long.data
        two_lines = self._post(aim="to open\nthe gate")
        assert two_lines.status_code == status.HTTP_400_BAD_REQUEST
        assert two_lines.data["aim"] == [MSG_AIM_ONE_LINE]
