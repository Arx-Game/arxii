"""The History panel's conversation list (#5482): rooms outside a scene, newest first,
real titles and the viewer's own conversations by default."""

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.scenes.constants import InteractionMode
from world.scenes.factories import InteractionFactory
from world.scenes.interaction_services import record_interaction


def _character_in(room_profile, name):
    character = CharacterFactory(db_key=name, location=room_profile.objectdb)
    CharacterSheetFactory(character=character)
    return character


class RoomConversationTests(APITestCase):
    """Two quiet rooms with no scene running: each room is its own conversation."""

    @classmethod
    def setUpTestData(cls):
        cls.lantern = RoomProfileFactory()
        cls.street = RoomProfileFactory()
        cls.ysmay = _character_in(cls.lantern, "Ysmay")
        cls.hobb = _character_in(cls.street, "Hobb")
        cls.viewer = AccountFactory()

    def _pose(self, character, text):
        row = record_interaction(character=character, content=text, mode=InteractionMode.POSE)
        self.assertIsNotNone(row)
        return row

    def _conversations(self):
        self.client.force_authenticate(user=self.viewer)
        response = self.client.get("/api/play/conversations/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    @tag("regression")
    def test_a_line_outside_a_scene_remembers_its_room(self) -> None:
        """Regression for #5482. A scene-less line had no room, so every room's talk
        pooled under one "General conversation"."""
        row = self._pose(self.ysmay, "raises a glass to the rafters.")

        self.assertIsNone(row.scene_id)
        self.assertEqual(row.room_id, self.lantern.pk)

    @tag("regression")
    def test_talk_in_two_rooms_is_two_conversations(self) -> None:
        """Regression for #5482."""
        self._pose(self.ysmay, "raises a glass to the rafters.")
        self._pose(self.hobb, "sweeps the cobbles clear.")

        keys = {row["ref"]["key"] for row in self._conversations()}

        self.assertEqual(keys, {f"room:{self.lantern.pk}", f"room:{self.street.pk}"})

    def test_a_room_conversation_opens_only_its_own_lines(self) -> None:
        self._pose(self.ysmay, "raises a glass to the rafters.")
        self._pose(self.hobb, "sweeps the cobbles clear.")
        self.client.force_authenticate(user=self.viewer)

        response = self.client.get("/api/play/poses/", {"conversation": f"room:{self.street.pk}"})

        self.assertEqual(
            [row["content"] for row in response.json()["results"]],
            ["sweeps the cobbles clear."],
        )

    def test_lines_from_before_rooms_were_recorded_stay_one_bucket(self) -> None:
        InteractionFactory(scene=None, content="An older line, kept before rooms were recorded.")

        rows = self._conversations()

        self.assertEqual([row["ref"]["key"] for row in rows], ["room"])
