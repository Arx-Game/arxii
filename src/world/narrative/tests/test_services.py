from unittest import mock

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message


class OnlinePushTests(TestCase):
    def test_online_recipient_is_pushed_and_marked_delivered(self) -> None:
        sheet = CharacterSheetFactory()
        fake_session = mock.Mock()
        character = sheet.character
        with (
            mock.patch.object(character.sessions, "all", return_value=[fake_session]),
            mock.patch.object(character, "msg") as msg_mock,
        ):
            msg = send_narrative_message(
                recipients=[sheet],
                body="A whisper reaches your ears.",
                category=NarrativeCategory.VISIONS,
            )
        delivery = msg.deliveries.get(recipient_character_sheet=sheet)
        self.assertIsNotNone(delivery.delivered_at)
        msg_mock.assert_called_once()
        # Tuple form (#3856): the dict becomes the websocket text frame's kwargs,
        # which is where the client reads ``kwargs.type``. A sibling keyword
        # (``msg(text, type=...)``) leaves as a separate frame and never reaches
        # the line, which is how the old spelling silently dropped the type.
        body_arg, options = msg_mock.call_args.args[0]
        self.assertIn("A whisper reaches your ears.", body_arg)
        # A vision keeps its own tag and colour (#3779), and the category rides
        # the frame so the web client can give it its own lane.
        self.assertTrue(body_arg.startswith("|G[VISION]|n "))
        self.assertEqual(options, {"type": "narrative", "category": "visions"})

    def test_frame_tags_ride_the_live_frame_beside_the_type_and_category(self) -> None:
        sheet = CharacterSheetFactory()
        character = sheet.character
        with (
            mock.patch.object(character.sessions, "all", return_value=[mock.Mock()]),
            mock.patch.object(character, "msg") as msg_mock,
        ):
            send_narrative_message(
                recipients=[sheet],
                body="You earned 5 Domination.",
                category=NarrativeCategory.SYSTEM,
                frame_tags={"earned_resonance": True},
            )
        _, options = msg_mock.call_args.args[0]
        self.assertEqual(
            options, {"type": "narrative", "category": "system", "earned_resonance": True}
        )

    @tag("regression")
    def test_the_web_is_told_to_read_again_only_once_the_message_is_committed(self) -> None:
        """Regression for #5796.

        A sender inside its own transaction (a combat round) reaches the browser before
        anyone else can read the row, so the refetch waits for the commit. The line itself
        does not, and keeps its place among the round's other lines.
        """
        sheet = CharacterSheetFactory()
        character = sheet.character
        with (
            mock.patch.object(character.sessions, "all", return_value=[mock.Mock()]),
            mock.patch.object(character, "msg") as msg_mock,
        ):
            with self.captureOnCommitCallbacks(execute=True):
                send_narrative_message(
                    recipients=[sheet],
                    body="A bell tolls.",
                    category=NarrativeCategory.STORY,
                )
                self.assertEqual(msg_mock.call_count, 1)
            self.assertEqual(msg_mock.call_args, mock.call(story_messages_changed=((), {})))

    def test_every_other_category_keeps_the_narrative_tag(self) -> None:
        sheet = CharacterSheetFactory()
        character = sheet.character
        with (
            mock.patch.object(character.sessions, "all", return_value=[mock.Mock()]),
            mock.patch.object(character, "msg") as msg_mock,
        ):
            send_narrative_message(
                recipients=[sheet],
                body="The rain lets up.",
                category=NarrativeCategory.ATMOSPHERE,
            )
        body_arg, options = msg_mock.call_args.args[0]
        self.assertTrue(body_arg.startswith("|R[NARRATIVE]|n "))
        self.assertEqual(options["category"], "atmosphere")
