"""A player who reconnects shows up to the others in the room as a character (#5363)."""

from unittest.mock import Mock, patch

from django.test import TestCase, tag
import evennia
from evennia.server.serversession import ServerSession

from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.staff_characters import ensure_playable_lock


class ReconnectRoomStateTests(TestCase):
    def setUp(self) -> None:
        handler = evennia.SESSION_HANDLER
        for name in ("data_out", "disconnect"):
            patcher = patch.object(handler, name, Mock())
            patcher.start()
            self.addCleanup(patcher.stop)
        self.room = ObjectDBFactory(db_key="The Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.watcher, self.watcher_session = self._player("Watcher", 7101)
        self.visitor, self.visitor_session = self._player("Visitor", 7102)

    def _player(self, name: str, sessid: int):
        account = AccountFactory(typeclass="typeclasses.accounts.Account")
        character = CharacterFactory(db_key=name, location=self.room)
        sheet = CharacterSheetFactory(character=character)
        entry = RosterEntryFactory(character_sheet=sheet)
        RosterTenureFactory(player_data=account.player_data, roster_entry=entry, end_date=None)
        ensure_playable_lock(character)
        handler = evennia.SESSION_HANDLER
        dummy = ServerSession()
        dummy.init_session("websocket", ("localhost", "testmode"), handler)
        dummy.sessid = sessid
        handler.portal_connect(dummy.get_sync_data())
        session = handler.session_from_sessid(sessid)
        self.addCleanup(handler.pop, sessid, None)
        handler.login(session, account, testmode=True)
        account.puppet_object(session, character)
        return character, session

    @staticmethod
    def _room_states(character) -> list[dict]:
        return [
            c.kwargs["room_state"][1]
            for c in character.msg.call_args_list
            if "room_state" in c.kwargs
        ]

    @tag("regression")
    def test_a_reconnecting_player_is_listed_as_a_character_not_an_object(self) -> None:
        """Regression for #5363. The room state the others were sent when a player came
        back listed that player's character under objects, until the page was reloaded."""
        self.visitor_session.account.unpuppet_object(self.visitor_session)
        self.assertIsNone(self.visitor.location)
        self.watcher.msg = Mock()
        self.visitor_session.account.puppet_object(self.visitor_session, self.visitor)

        states = self._room_states(self.watcher)
        self.assertTrue(states, "the watcher was sent no room state")
        last = states[-1]
        self.assertIn("Visitor", [c["name"] for c in last["characters"]])
        self.assertNotIn("Visitor", [o["name"] for o in last["objects"]])

    @tag("regression")
    def test_a_player_who_quits_is_gone_from_the_others_room_panel(self) -> None:
        """Regression for #5363. The room state the others were sent when a player quit
        still listed that player, until the page was reloaded."""
        self.watcher.msg = Mock()
        self.visitor_session.account.unpuppet_object(self.visitor_session)

        states = self._room_states(self.watcher)
        self.assertTrue(states, "the watcher was sent no room state")
        last = states[-1]
        listed = [c["name"] for c in last["characters"]] + [o["name"] for o in last["objects"]]
        self.assertNotIn("Visitor", listed)
