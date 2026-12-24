"""Tests for Account puppet_changed broadcast on @ic swaps."""

from unittest.mock import MagicMock, Mock, create_autospec, patch

from django.test import TestCase, tag
import evennia
from evennia.server.serversession import ServerSession

from evennia_extensions.factories import AccountFactory, CharacterFactory
from typeclasses.accounts import Account
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models import RosterType
from world.vitals.factories import CharacterVitalsFactory


def _patch_super_puppet(account, fake) -> object:
    """Replace the parent class's puppet_object with `fake`; return the original.

    The Account override calls `super().puppet_object(...)`. To exercise the
    override (and its post-call broadcast) without a real Evennia session,
    we stub the parent's puppet_object on the MRO. Returns the original
    callable so callers can restore it.
    """
    parent = type(account).__mro__[1]
    original = parent.puppet_object
    parent.puppet_object = fake
    return original


def _restore_super_puppet(account, original) -> None:
    """Restore the parent class's puppet_object to `original`."""
    parent = type(account).__mro__[1]
    parent.puppet_object = original


def _session_mock(sessid, puppet=None):
    """A stand-in session that is NOT iterable, like a real Evennia session.

    Deliberately `Mock`, not `MagicMock`. MagicMock auto-creates `__iter__`,
    and Evennia's `make_iter` dispatches on `hasattr(obj, "__iter__")` — so a
    MagicMock session is silently treated as an empty sequence by every
    make_iter caller, including the base `unpuppet_object`. That made the
    single-session assertions pass for the wrong reason and hid the list-form
    bug in #3195. A plain Mock has no `__iter__`, so make_iter wraps it exactly
    as it wraps a real session.
    """
    sess = Mock(sessid=sessid)
    sess.puppet = puppet
    return sess


def _patch_super_unpuppet(account, fake) -> object:
    """Replace the parent class's unpuppet_object with `fake`; return the original.

    The unpuppet tests assert what the OVERRIDE broadcasts. Stubbing the parent
    keeps Evennia's real teardown (tag removal, signals, `del obj.account`) out
    of a test that is not about it.
    """
    parent = type(account).__mro__[1]
    original = parent.unpuppet_object
    parent.unpuppet_object = fake
    return original


def _restore_super_unpuppet(account, original) -> None:
    """Restore the parent class's unpuppet_object to `original`."""
    parent = type(account).__mro__[1]
    parent.unpuppet_object = original


class PuppetCharacterBroadcastTests(TestCase):
    """puppet_character_in_session should broadcast puppet_changed to all sessions."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.character = CharacterFactory(db_key="Bob")
        sheet = CharacterSheetFactory(character=self.character)
        entry = RosterEntryFactory(
            character_sheet=sheet,
            roster=RosterFactory(name=RosterType.ACTIVE, roster_type=RosterType.ACTIVE),
        )
        RosterTenureFactory(
            player_data=self.account.player_data,
            roster_entry=entry,
        )

    def test_puppet_swap_broadcasts_to_all_sessions(self) -> None:
        sess1 = MagicMock(sessid=10, puppet=None)
        sess2 = MagicMock(sessid=11, puppet=None)
        self.account.sessions.all = lambda: [sess1, sess2]

        # Stub super().puppet_object to simulate Evennia setting session.puppet
        def fake_super_puppet(self_, session, obj):
            session.puppet = obj

        original = _patch_super_puppet(self.account, fake_super_puppet)
        try:
            success, _msg = self.account.puppet_character_in_session(self.character, sess1)
        finally:
            _restore_super_puppet(self.account, original)

        assert success

        # Both sessions should have received a puppet_changed message
        for sess in (sess1, sess2):
            puppet_calls = [
                call for call in sess.msg.call_args_list if "puppet_changed" in call.kwargs
            ]
            assert len(puppet_calls) >= 1, f"sess {sess.sessid} got no puppet_changed"
            payload = puppet_calls[0].kwargs["puppet_changed"][1]
            assert payload["session_id"] == 10
            assert payload["character_id"] == self.character.id
            assert payload["character_name"] == self.character.key

    @tag("regression")
    def test_asking_again_for_the_character_a_session_holds_changes_nothing(self) -> None:
        """Regression for #5759. The web client asks again until it is answered, so a repeat
        must neither let go of the character nor tell anyone it was taken up again."""
        holds, sibling = _session_mock(10, puppet=self.character), _session_mock(11)
        self.account.sessions.all = lambda: [holds, sibling]

        for _ in range(3):
            success, _msg = self.account.puppet_character_in_session(self.character, holds)
            assert success

        assert holds.puppet is self.character
        holds.msg.assert_not_called()
        sibling.msg.assert_not_called()

    def test_failed_puppet_does_not_broadcast(self) -> None:
        sess1 = MagicMock(sessid=10, puppet=None)
        self.account.sessions.all = lambda: [sess1]
        # Force can_puppet_character to return False
        self.account.can_puppet_character = lambda _c: (False, "nope")
        success, _msg = self.account.puppet_character_in_session(self.character, sess1)
        assert not success
        puppet_calls = [
            call for call in sess1.msg.call_args_list if "puppet_changed" in call.kwargs
        ]
        assert puppet_calls == []


class PuppetObjectDirectCallBroadcastTests(TestCase):
    """Calling puppet_object directly (not via puppet_character_in_session)
    should still broadcast puppet_changed. This covers Evennia's internal
    paths: multisession takeover, session reuse, etc."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.character = CharacterFactory(db_key="Bob")
        sheet = CharacterSheetFactory(character=self.character)
        entry = RosterEntryFactory(
            character_sheet=sheet,
            roster=RosterFactory(name=RosterType.ACTIVE, roster_type=RosterType.ACTIVE),
        )
        RosterTenureFactory(
            player_data=self.account.player_data,
            roster_entry=entry,
        )

    def test_direct_puppet_object_call_broadcasts(self) -> None:
        sess = MagicMock(sessid=10, puppet=None)
        self.account.sessions.all = lambda: [sess]

        # Stub super().puppet_object to simulate Evennia setting session.puppet
        def fake_super_puppet(self_, session, obj):
            session.puppet = obj

        original = _patch_super_puppet(self.account, fake_super_puppet)
        try:
            self.account.puppet_object(sess, self.character)
        finally:
            _restore_super_puppet(self.account, original)

        puppet_calls = [c for c in sess.msg.call_args_list if "puppet_changed" in c.kwargs]
        assert len(puppet_calls) == 1
        payload = puppet_calls[0].kwargs["puppet_changed"][1]
        assert payload["character_id"] == self.character.id
        assert payload["character_name"] == self.character.key

    def test_failed_puppet_object_does_not_broadcast(self) -> None:
        """If super().puppet_object early-returns without setting puppet,
        broadcast is suppressed."""
        sess = MagicMock(sessid=10, puppet=None)
        self.account.sessions.all = lambda: [sess]

        def fake_super_puppet_fails(self_, session, obj):
            # session.puppet stays None — simulates an early-return path
            pass

        original = _patch_super_puppet(self.account, fake_super_puppet_fails)
        try:
            self.account.puppet_object(sess, self.character)
        finally:
            _restore_super_puppet(self.account, original)

        puppet_calls = [c for c in sess.msg.call_args_list if "puppet_changed" in c.kwargs]
        assert puppet_calls == []


class UnpuppetBroadcastTests(TestCase):
    """unpuppet_object should broadcast puppet_changed to all sessions."""

    def setUp(self) -> None:
        super().setUp()
        self.account = AccountFactory()
        self.character = CharacterFactory(db_key="Bob")
        sheet = CharacterSheetFactory(character=self.character)
        entry = RosterEntryFactory(
            character_sheet=sheet,
            roster=RosterFactory(name=RosterType.ACTIVE, roster_type=RosterType.ACTIVE),
        )
        RosterTenureFactory(
            player_data=self.account.player_data,
            roster_entry=entry,
        )

    def test_unpuppet_broadcasts_with_null_character(self) -> None:
        sess1 = _session_mock(10, puppet=self.character)
        sess2 = _session_mock(11)
        self.account.sessions.all = lambda: [sess1, sess2]

        fake_super = MagicMock()
        original = _patch_super_unpuppet(self.account, fake_super)
        try:
            self.account.unpuppet_object(sess1)
        finally:
            _restore_super_unpuppet(self.account, original)

        assert fake_super.call_args.args[0] is sess1

        for sess in (sess1, sess2):
            puppet_calls = [
                call for call in sess.msg.call_args_list if "puppet_changed" in call.kwargs
            ]
            assert len(puppet_calls) >= 1, f"sess {sess.sessid} got no puppet_changed"
            payload = puppet_calls[-1].kwargs["puppet_changed"][1]
            assert payload["session_id"] == 10
            assert payload["character_id"] is None
            assert payload["character_name"] is None

    def test_unpuppet_all_passes_a_list_and_broadcasts_per_session(self) -> None:
        """`unpuppet_all` hands `unpuppet_object` a LIST of sessions.

        This is the reload/shutdown path: the Server calls `unpuppet_all` on
        every cached account. The override used to read `.sessid` straight off
        the argument, so the list form raised AttributeError, killed the
        shutdown Deferred, and left `evennia reload` hanging until systemd
        timed it out (#3195). One broadcast is expected per unpuppeted session.
        """
        sess1 = _session_mock(10, puppet=self.character)
        sess2 = _session_mock(11)
        self.account.sessions.all = lambda: [sess1, sess2]

        fake_super = MagicMock()
        original = _patch_super_unpuppet(self.account, fake_super)
        try:
            self.account.unpuppet_all()
        finally:
            _restore_super_unpuppet(self.account, original)

        # The parent must receive the list unchanged — it does its own make_iter.
        assert fake_super.call_args.args[0] == [sess1, sess2]

        broadcast_session_ids = {
            call.kwargs["puppet_changed"][1]["session_id"]
            for call in sess1.msg.call_args_list
            if "puppet_changed" in call.kwargs
        }
        assert broadcast_session_ids == {10, 11}


class CanPuppetForSeanceTests(TestCase):
    """Account.can_puppet_for_seance (#2393) — narrow retired-login bypass."""

    def test_denies_non_retired_character(self) -> None:
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=sheet)
        can_puppet, _reason = account.can_puppet_for_seance(sheet.character)
        self.assertFalse(can_puppet)

    def _retired_sheet_with_accepted_open_offer(self):
        """Build a retired, dead CharacterSheet owned (via tenure) by a real
        account, with an ACCEPTED SeanceManifestationOffer whose ceremony is
        still OPEN. Mirrors RespondToSeanceOfferTests in
        world/ceremonies/tests/test_services.py."""
        from django.utils import timezone

        from world.ceremonies.constants import CeremonyTypeKey
        from world.ceremonies.factories import CeremonyTypeFactory
        from world.ceremonies.services import open_ceremony, respond_to_seance_offer
        from world.roster.factories import PlayerDataFactory
        from world.vitals.constants import CharacterLifeState
        from world.worship.factories import WorshippedBeingFactory
        from world.worship.models import WorshipDeclaration

        sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=sheet, life_state=CharacterLifeState.DEAD)
        sheet.vitals.retired_at = timezone.now()
        sheet.vitals.save(update_fields=["retired_at"])

        player_data = PlayerDataFactory()
        entry = RosterEntryFactory(character_sheet=sheet)
        RosterTenureFactory(roster_entry=entry, player_data=player_data)
        account = player_data.account

        CeremonyTypeFactory(key=CeremonyTypeKey.SEANCE, name="Seance")
        from evennia_extensions.factories import RoomProfileFactory

        location = RoomProfileFactory()

        officiant_sheet = CharacterSheetFactory()
        officiant_persona = officiant_sheet.primary_persona
        being = WorshippedBeingFactory()
        WorshipDeclaration.objects.create(character_sheet=officiant_sheet, public_being=being)

        ceremony = open_ceremony(
            officiant_persona=officiant_persona,
            type_key=CeremonyTypeKey.SEANCE,
            honoree_sheets=[sheet],
            location_profile=location,
        )
        offer = ceremony.honorees.get(honoree_sheet=sheet).seance_offer
        respond_to_seance_offer(offer, account=account, accept=True)

        return sheet, account

    def test_grants_retired_character_with_accepted_open_offer(self) -> None:
        sheet, account = self._retired_sheet_with_accepted_open_offer()
        can_puppet, reason = account.can_puppet_for_seance(sheet.character)
        self.assertTrue(can_puppet)
        self.assertEqual(reason, "")

    def test_denies_wrong_account(self) -> None:
        from world.roster.factories import PlayerDataFactory

        sheet, _account = self._retired_sheet_with_accepted_open_offer()
        stranger = PlayerDataFactory().account
        can_puppet, _reason = stranger.can_puppet_for_seance(sheet.character)
        self.assertFalse(can_puppet)


# Silence unused-import warning for Account; imported for IDE/type clarity.
_ = Account


class PuppetWireFormatTests(TestCase):
    def test_broadcast_serializes_as_one_control_frame(self):
        """Exercise Evennia's serializer, which treats each msg keyword as a frame."""
        import json
        from types import SimpleNamespace

        from evennia.server.portal.webclient import WebSocketClient
        from evennia.server.sessionhandler import ServerSessionHandler

        from typeclasses.accounts import Account

        session = MagicMock(sessid=162, protocol_flags={"ENCODING": "utf-8"})
        account = MagicMock()
        account.sessions.all.return_value = [session]
        character = SimpleNamespace(id=18, key="Tehom")
        Account._broadcast_puppet_changed(account, session, character)

        messages = ServerSessionHandler().clean_senddata(session, session.msg.call_args.kwargs)
        portal = MagicMock()
        for message_type, (args, kwargs) in messages.items():
            WebSocketClient.send_default(portal, message_type, *args, **kwargs)

        portal.sendLine.assert_called_once()
        frame = json.loads(portal.sendLine.call_args.args[0])
        self.assertEqual(frame[0], "puppet_changed")
        self.assertEqual(frame[1], [])
        self.assertEqual(frame[2]["session_id"], 162)
        self.assertEqual(frame[2]["character_id"], 18)
        self.assertEqual(frame[2]["character_name"], "Tehom")


class PuppetSyncsToPortalTests(TestCase):
    """A crashed Server's replacement can only restore what the Portal was told (#4999)."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.character = CharacterFactory()
        self.session = _session_mock(1)
        self.handler = create_autospec(type(evennia.SESSION_HANDLER), instance=True)

    def _connected(self, connected: bool = True):
        service = Mock(amp_protocol=Mock() if connected else None)
        return (
            patch("typeclasses.accounts.evennia.EVENNIA_SERVER_SERVICE", service),
            patch("typeclasses.accounts.evennia.SESSION_HANDLER", self.handler),
        )

    def _puppet(self, *, connected: bool = True, succeeds: bool = True) -> None:
        def fake(_self, sess, obj) -> None:
            if succeeds:
                sess.puppet = obj

        original = _patch_super_puppet(self.account, fake)
        self.addCleanup(_restore_super_puppet, self.account, original)
        service_patch, handler_patch = self._connected(connected)
        with service_patch, handler_patch:
            self.account.puppet_object(self.session, self.character)

    def test_taking_up_a_character_tells_the_portal(self) -> None:
        self._puppet()
        self.handler.session_portal_sync.assert_called_once_with(self.session)

    def test_a_refused_puppet_tells_the_portal_nothing(self) -> None:
        self._puppet(succeeds=False)
        self.handler.session_portal_sync.assert_not_called()

    def test_no_portal_connection_is_not_an_error(self) -> None:
        self._puppet(connected=False)
        self.handler.session_portal_sync.assert_not_called()

    def test_letting_go_of_a_character_tells_the_portal(self) -> None:
        original = _patch_super_unpuppet(self.account, lambda _self, _sess: None)
        self.addCleanup(_restore_super_unpuppet, self.account, original)
        other = _session_mock(2)
        service_patch, handler_patch = self._connected()
        with service_patch, handler_patch:
            self.account.unpuppet_object([self.session, other])
        synced = [c.args[0] for c in self.handler.session_portal_sync.call_args_list]
        self.assertEqual(synced, [self.session, other])

    def test_the_sync_carries_the_character(self) -> None:
        """What the sync sends is what a restarted Server restores the puppet from."""
        session = ServerSession()
        session.puid = self.character.id
        self.assertEqual(session.get_sync_data()["puid"], self.character.id)
