"""Presence is a server fact (#4321): ``mine`` says whether a character is in the
world and where, and ``disconnect`` takes it off the grid from any tab."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, tag
from evennia.objects.models import ObjectDB
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import RosterType
from world.roster.seeds import ensure_rosters
from world.roster.services.presence import QUIT_REASON, disconnect_everywhere, session_count


class _FakeSession:
    """What the handler hands back for a registered id: the object the real
    ``SESSION_HANDLER.disconnect`` reads ``.sessid`` from."""

    def __init__(self, sessid: int) -> None:
        self.sessid = sessid


def _puppet(test, entry, *sessids: int):
    """Fake ``sessids`` puppeting the entry's character. ObjectSessionHandler only
    trusts session ids the server handler knows (test_release_tenure does the same),
    and it caches them on the instance, so the sessions are added through the
    handler on the identity-mapped row the view will serialize, not on the deep copy
    setUpTestData hands each test."""
    import evennia

    character = ObjectDB.objects.get(pk=entry.character_sheet.character_id)
    for sessid in sessids:
        evennia.SESSION_HANDLER[sessid] = _FakeSession(sessid)
        test.addCleanup(evennia.SESSION_HANDLER.pop, sessid, None)
        character.sessions.add(sessid)
    test.addCleanup(character.sessions.clear)
    return character


def _held(player_data):
    entry = RosterEntryFactory(
        character_sheet=CharacterSheetFactory(),
        roster=RosterFactory(roster_type=RosterType.ACTIVE),
    )
    RosterTenureFactory(roster_entry=entry, player_data=player_data)
    return entry


class MinePresenceTests(TestCase):
    url = "/api/roster/entries/mine/"

    @classmethod
    def setUpTestData(cls):
        ensure_rosters()
        cls.account = AccountFactory()
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.entry = _held(cls.player_data)
        cls.room = ObjectDBFactory(
            db_key="The Wanderer's Rest", db_typeclass_path="typeclasses.rooms.Room"
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _puppet(self, *sessids: int):
        character = _puppet(self, self.entry, *sessids)
        character.db_location = self.room
        character.save(update_fields=["db_location"])
        return character

    def test_out_of_the_world(self):
        row = self.client.get(self.url).data[0]
        assert row["session_count"] == 0
        assert row["room_name"] is None

    def test_a_location_without_a_session_is_not_presence(self):
        character = self.entry.character_sheet.character
        character.db_location = self.room
        character.save(update_fields=["db_location"])
        row = self.client.get(self.url).data[0]
        assert row["session_count"] == 0
        assert row["room_name"] is None

    @tag("regression")
    def test_a_read_of_an_older_row_leaves_the_character_where_she_is(self):
        """Regression for #3771. A web read that joined the location wrote the row it
        had read onto the shared character, so entering the world found her nowhere."""
        character = ObjectDB.objects.get(pk=self.entry.character_sheet.character_id)
        character.location = self.room
        # What a read sees when it runs before the entering move commits.
        ObjectDB.objects.filter(pk=character.pk).update(db_location=None)

        for url in (self.url, "/api/user/"):
            with self.subTest(url=url):
                character.db_location = self.room
                response = self.client.get(url)
                assert response.status_code == 200, response.content
                assert character.location == self.room

    def test_in_the_world_from_two_tabs(self):
        self._puppet(42, 43)
        row = self.client.get(self.url).data[0]
        assert row["session_count"] == 2
        assert row["room_name"] == "The Wanderer's Rest"


class DisconnectEverywhereTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_rosters()
        cls.account = AccountFactory()
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.entry = _held(cls.player_data)
        cls.stranger = AccountFactory()
        PlayerDataFactory(account=cls.stranger)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _puppet(self, *sessids: int):
        return _puppet(self, self.entry, *sessids)

    def test_closes_every_session_with_the_quit_reason(self):
        character = self._puppet(42, 43)
        # autospec: a wrong keyword or a missing argument raises here instead of
        # passing silently; the fake sessions are what the handler hands back.
        with patch("evennia.SESSION_HANDLER.disconnect", autospec=True) as disconnect:
            closed = disconnect_everywhere(character)
        assert closed == 2
        assert disconnect.call_count == 2
        assert sorted(call.args[0].sessid for call in disconnect.call_args_list) == [42, 43]
        for call in disconnect.call_args_list:
            assert call.kwargs["reason"] == QUIT_REASON
        assert QUIT_REASON == "quit"

    def test_the_endpoint_reports_what_it_closed(self):
        self._puppet(42)
        with patch("evennia.SESSION_HANDLER.disconnect", autospec=True):
            response = self.client.post(f"/api/roster/entries/{self.entry.pk}/disconnect/")
        assert response.status_code == 200, response.content
        assert response.data == {"closed": 1}

    def test_nothing_to_close_is_not_an_error(self):
        response = self.client.post(f"/api/roster/entries/{self.entry.pk}/disconnect/")
        assert response.status_code == 200, response.content
        assert response.data == {"closed": 0}
        assert session_count(self.entry.character_sheet.character) == 0

    def test_a_strangers_character_is_refused(self):
        self._puppet(42)
        self.client.force_authenticate(user=self.stranger)
        with patch("evennia.SESSION_HANDLER.disconnect", autospec=True) as disconnect:
            response = self.client.post(f"/api/roster/entries/{self.entry.pk}/disconnect/")
        assert response.status_code == 400
        assert "one of your characters" in response.content.decode()
        disconnect.assert_not_called()
