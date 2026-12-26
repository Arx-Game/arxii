"""A browser's saved sign-in opens the game signed in only while it is still good (#5699).

A real sign-in through Django writes the browser session, and the real protocol class reads it
back from the cookie of a websocket handshake.
"""

from __future__ import annotations

from unittest import mock

from autobahn.twisted.websocket import WebSocketServerFactory
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.test import Client, TestCase, tag

from evennia_extensions.factories import AccountFactory
from server.portal.secure_websocket import SecureWebSocketClient
from server.portal.tests.test_websocket_close import HANDSHAKE, _Transport

PASSWORD = "LanternLight9!"  # noqa: S105 - a throwaway password for a test account


@tag("regression")
class SavedSignInTests(TestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.account.set_password(PASSWORD)
        self.account.save()
        self.browser = Client()
        self.browser.force_login(self.account, backend="django.contrib.auth.backends.ModelBackend")
        session = self.browser.session
        session["webclient_authenticated_uid"] = self.account.pk
        session.save()

    def _open_game(self) -> SecureWebSocketClient:
        """The browser opens the game connection with the cookie it holds."""
        cookie = f"Cookie: sessionid={self.browser.session.session_key}\r\n".encode()
        handler = mock.Mock()
        handler.sessions_from_csessid.return_value = []
        factory = WebSocketServerFactory()
        factory.sessionhandler = handler
        protocol = SecureWebSocketClient()
        protocol.factory = factory
        protocol.makeConnection(_Transport())
        protocol.dataReceived(HANDSHAKE.replace(b"\r\n\r\n", b"\r\n" + cookie + b"\r\n"))
        self.addCleanup(self._stop_timers, protocol)
        handler.connect.assert_called_once_with(protocol)
        return protocol

    @staticmethod
    def _stop_timers(protocol: SecureWebSocketClient) -> None:
        if protocol.autoPingPendingCall is not None:
            protocol.autoPingPendingCall.cancel()
            protocol.autoPingPendingCall = None

    def _assert_signed_out(self) -> None:
        protocol = self._open_game()
        self.assertFalse(protocol.logged_in)
        self.assertFalse(protocol.uid)

    def test_a_good_sign_in_opens_the_game_signed_in(self) -> None:
        protocol = self._open_game()
        self.assertTrue(protocol.logged_in)
        self.assertEqual(protocol.uid, self.account.pk)

    def test_a_password_changed_since_opens_it_signed_out(self) -> None:
        """Regression for #5699. The Portal asks the database each time, because its own
        copy of the account is never told of a change the Server makes."""
        self._open_game()
        stale = self.account.password
        self.account.set_password("AnotherLantern9!")
        type(self.account).objects.filter(pk=self.account.pk).update(password=self.account.password)
        self.account.password = stale
        self._assert_signed_out()

    def test_an_account_that_is_not_active_opens_it_signed_out(self) -> None:
        """Regression for #5699."""
        self._open_game()
        type(self.account).objects.filter(pk=self.account.pk).update(is_active=False)
        self._assert_signed_out()

    def test_a_session_the_website_never_signed_in_opens_it_signed_out(self) -> None:
        """Regression for #5699."""
        session = self.browser.session
        for key in (SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY):
            del session[key]
        session.save()
        self._assert_signed_out()

    def test_a_session_signed_in_as_somebody_else_opens_it_signed_out(self) -> None:
        """Regression for #5699."""
        session = self.browser.session
        session["webclient_authenticated_uid"] = AccountFactory().pk
        session.save()
        self._assert_signed_out()

    def test_a_typed_connect_does_not_sign_the_browser_in(self) -> None:
        """Regression for #5699. The website reads the game's sign-in back from the session."""
        session = self.browser.session
        for key in (
            SESSION_KEY,
            BACKEND_SESSION_KEY,
            HASH_SESSION_KEY,
            "webclient_authenticated_uid",
        ):
            del session[key]
        session.save()
        protocol = self._open_game()
        protocol.uid = self.account.pk
        protocol.at_login()
        self.assertIsNone(self.browser.session.get("webclient_authenticated_uid"))
