"""The History panel's conversation list (#5482): rooms outside a scene, newest first,
real titles and the viewer's own conversations by default."""

from datetime import timedelta
from unittest.mock import patch

from django.test import tag
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import InteractionMode
from world.scenes.factories import (
    InteractionFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.interaction_services import create_interaction, record_interaction
from world.scenes.models import Interaction
from world.scenes.narrator import narrate_room_outcome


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
        flush_cache()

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

    @tag("regression")
    def test_a_narrator_line_in_a_quiet_room_joins_that_rooms_conversation(self) -> None:
        """Regression for #5482. The narrator's outcome line in a room with no scene was
        stored with no room, so it pooled with every other quiet room's."""
        narrate_room_outcome(self.lantern.objectdb, "The lamps gutter low.")

        keys = {row["ref"]["key"] for row in self._conversations()}

        self.assertEqual(keys, {f"room:{self.lantern.pk}"})

    @tag("regression")
    def test_a_room_conversation_opens_only_its_own_lines(self) -> None:
        """Regression for #5482. Opening one room's conversation showed every room's talk."""
        self._pose(self.ysmay, "raises a glass to the rafters.")
        self._pose(self.hobb, "sweeps the cobbles clear.")
        self.client.force_authenticate(user=self.viewer)

        response = self.client.get("/api/play/poses/", {"conversation": f"room:{self.street.pk}"})

        self.assertEqual(
            [row["content"] for row in response.json()["results"]],
            ["sweeps the cobbles clear."],
        )

    @tag("regression")
    def test_lines_from_before_rooms_were_recorded_stay_one_bucket(self) -> None:
        """Regression for #5482. An older line with no room is named honestly, not as a room."""
        InteractionFactory(scene=None, content="An older line, kept before rooms were recorded.")

        rows = self._conversations()

        self.assertEqual([row["ref"]["key"] for row in rows], ["room"])
        self.assertEqual(rows[0]["title"], "Earlier talk outside a scene (room not recorded)")


def _line(scene, minutes_ago, content="A line."):
    """A line of ``scene`` written ``minutes_ago`` minutes ago (the clock is not ours to set)."""
    row = InteractionFactory(scene=scene, content=content)
    Interaction.objects.filter(pk=row.pk).update_with_reason(
        reason="test fixture: back-date a line",
        timestamp=timezone.now() - timedelta(minutes=minutes_ago),
    )
    Interaction.flush_cached_instance(row, force=True)
    return row


class HistoryOrderTests(APITestCase):
    """History opens on the newest conversations and pages back to older ones."""

    @classmethod
    def setUpTestData(cls):
        cls.viewer = AccountFactory()
        cls.oldest, cls.middle, cls.newest = (
            SceneFactory(name=name) for name in ("Oldest Hour", "Middle Hour", "Newest Hour")
        )
        for scene, minutes in ((cls.oldest, 60), (cls.middle, 40), (cls.newest, 20)):
            _line(scene, minutes)
            _line(scene, minutes - 5)
        flush_cache()

    def _page(self, **params):
        self.client.force_authenticate(user=self.viewer)
        response = self.client.get("/api/play/conversations/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    @tag("regression")
    def test_the_first_page_holds_the_newest_conversations(self) -> None:
        """Regression for #5482. History opened on the oldest slice of the window, so the
        newest conversations were never on the first page."""
        with patch("world.scenes.play_views.CONVERSATION_PAGE_ROWS", 4):
            page = self._page()

        self.assertEqual([row["title"] for row in page["results"]], ["Newest Hour", "Middle Hour"])
        self.assertIsNotNone(page["before"])
        self.assertIsNone(page["after"])

    @tag("regression")
    def test_paging_back_reaches_older_conversations_and_forward_returns(self) -> None:
        """Regression for #5482. History could not page back to older conversations."""
        with patch("world.scenes.play_views.CONVERSATION_PAGE_ROWS", 4):
            first = self._page()
            older = self._page(before=first["before"])
            newer = self._page(after=older["after"])

        self.assertEqual([row["title"] for row in older["results"]], ["Oldest Hour"])
        self.assertIsNone(older["before"])
        self.assertEqual(newer["results"][0]["title"], "Newest Hour")

    @tag("regression")
    def test_lines_sharing_one_instant_are_each_seen_once_across_pages(self) -> None:
        """Regression for #5482. Paging back keeps the cursor's equal-timestamp tie-break."""
        scene = SceneFactory(name="One Instant")
        rows = [InteractionFactory(scene=scene) for _ in range(5)]
        instant = timezone.now() - timedelta(days=2)
        Interaction.objects.filter(pk__in=[row.pk for row in rows]).update_with_reason(
            reason="test fixture: one shared instant", timestamp=instant
        )
        for row in rows:
            Interaction.flush_cached_instance(row, force=True)

        with patch("world.scenes.play_views.CONVERSATION_PAGE_ROWS", 3):
            first = self._page(conversation=f"scene:{scene.pk}")
            second = self._page(conversation=f"scene:{scene.pk}", before=first["before"])

        self.assertEqual(first["results"][0]["unread"], 3)
        self.assertEqual(second["results"][0]["unread"], 2)
        self.assertIsNone(second["before"])


class HistoryTitleTests(APITestCase):
    """A conversation is named by what it is, with who spoke and what was last said."""

    @classmethod
    def setUpTestData(cls):
        cls.viewer = AccountFactory()
        cls.viewer_sheet = CharacterSheetFactory()
        entry = RosterEntryFactory(character_sheet=cls.viewer_sheet)
        RosterTenureFactory(player_data=PlayerDataFactory(account=cls.viewer), roster_entry=entry)
        cls.other_sheet = CharacterSheetFactory()
        flush_cache()

    def _results(self, **params):
        self.client.force_authenticate(user=self.viewer)
        response = self.client.get("/api/play/conversations/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    @tag("regression")
    def test_a_scene_is_titled_by_its_name_with_who_spoke_and_the_last_line(self) -> None:
        """Regression for #5482. A scene read "Scene 12"."""
        scene = SceneFactory(name="The Lantern Hour")
        create_interaction(
            persona=self.other_sheet.primary_persona,
            content="The lamps gutter as the door swings wide.",
            mode=InteractionMode.POSE,
            scene=scene,
        )

        row = next(r for r in self._results() if r["sceneId"] == str(scene.pk))

        self.assertEqual(row["title"], "The Lantern Hour")
        self.assertEqual(row["participants"], [self.other_sheet.primary_persona.name])
        self.assertEqual(row["excerpt"], "The lamps gutter as the door swings wide.")

    @tag("regression")
    def test_a_whisper_is_titled_by_the_other_person(self) -> None:
        """Regression for #5482. A whisper read "General conversation"."""
        create_interaction(
            persona=self.other_sheet.primary_persona,
            content="Meet me at the gate.",
            mode=InteractionMode.WHISPER,
            receivers=[self.viewer_sheet.primary_persona],
        )

        rows = [r for r in self._results() if r["ref"]["kind"] == "whisper"]

        self.assertEqual(
            [r["title"] for r in rows],
            [f"Whisper with {self.other_sheet.primary_persona.name}"],
        )

    @tag("regression")
    def test_a_scene_the_viewer_may_not_view_is_not_named(self) -> None:
        """Regression for #5482. Real titles must not name a scene the reader may not see."""
        scene = SceneFactory(name="The Hidden Vault", privacy_mode="private")
        create_interaction(
            persona=self.other_sheet.primary_persona,
            content="Whispered to the viewer.",
            mode=InteractionMode.WHISPER,
            scene=scene,
            receivers=[self.viewer_sheet.primary_persona],
        )

        titles = [r["title"] for r in self._results()]

        self.assertNotIn("The Hidden Vault", titles)

    @tag("regression")
    def test_the_default_history_is_the_viewers_own_scenes(self) -> None:
        """Regression for #5482. No control sent `relevant`, so History listed every public
        scene; with it the viewer's own scenes remain, whole."""
        mine = SceneFactory(name="Mine")
        SceneParticipationFactory(scene=mine, account=self.viewer)
        theirs = SceneFactory(name="Someone Else's")
        for scene in (mine, theirs):
            InteractionFactory(scene=scene, persona=self.other_sheet.primary_persona)

        everything = {r["title"] for r in self._results()}
        relevant = {r["title"] for r in self._results(relevant=1)}

        self.assertIn("Someone Else's", everything)
        self.assertEqual(relevant, {"Mine"})


class HistorySearchTests(APITestCase):
    """A search hit is titled by its conversation and lists the newest match first."""

    @tag("regression")
    def test_hits_are_titled_by_their_conversation_newest_first(self) -> None:
        """Regression for #5482. A hit was titled with the writer's name and the oldest
        matches came first."""
        viewer = AccountFactory()
        older = SceneFactory(name="Older Hour")
        newer = SceneFactory(name="Newer Hour")
        _line(older, 50, "The caravan leaves at dawn.")
        _line(newer, 10, "The caravan waits at the gate.")
        self.client.force_authenticate(user=viewer)

        response = self.client.get("/api/play/search/", {"q": "caravan", "all": 1, "kind": "room"})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            [row["title"] for row in response.json()["results"]], ["Newer Hour", "Older Hour"]
        )
