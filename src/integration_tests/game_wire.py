"""The game's two processes joined in one test, from socket bytes to session (#5679).

In production the Portal holds the sockets and the Server holds the sessions, and an AMP
link carries pickled messages between them. ``GameWire`` runs the real session handler of
each side in the test process and stands in for the AMP link alone. A test opens a real
``SecureWebSocketClient`` with the handshake a browser sends through the production proxy,
or a telnet window, and reads back what reached the player: the frames, the close code and
the close reason.
"""

from __future__ import annotations

import base64
from contextlib import ExitStack, contextmanager
import json
import os
import pickle
import secrets
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Self
from unittest.mock import patch

from allauth.account.models import EmailAddress
from autobahn.twisted.websocket import WebSocketServerFactory
from django.test import Client
import evennia
from evennia.server.portal import amp
from evennia.server.portal.portalsessionhandler import PortalSessionHandler
from evennia.server.session import Session
from evennia.utils.ansi import strip_ansi
from twisted.test.proto_helpers import StringTransport

from integration_tests.harness import JourneyCase
from server.portal.secure_websocket import SecureWebSocketClient
from world.roster.services.staff_characters import ensure_playable_lock

#: A throwaway password for the test accounts, new on every run.
PASSWORD = secrets.token_urlsafe(18)
HOME_ADDRESS = "203.0.113.7"
SIGN_IN = "/api/auth/browser/v1/auth/login"
ACCOUNT = "/api/user/"

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The address the proxy itself connects from, as production's Caddy does.
PROXY_ADDRESS = "127.0.0.1"
#: What Caddy puts in ``X-Forwarded-For``: the public edge that reached it, not the player.
EDGE_ADDRESS = "172.68.10.20"

_TEXT_OPCODE = 0x1
_CLOSE_OPCODE = 0x8
_LENGTH_16 = 126
_LENGTH_64 = 127


class _SocketTransport(StringTransport):
    """A transport with the extras the Portal and autobahn read off a real TCP one."""

    def __init__(self, peer: str) -> None:
        super().__init__()
        self.client = (peer, 50000)

    def setTcpKeepAlive(self, enabled: bool) -> None:  # noqa: N802 - Twisted's name
        """Accept the keepalive flag a real TCP transport takes."""

    def unregisterProducer(self) -> None:  # noqa: N802 - Twisted's name
        """Autobahn unregisters on drop; a real transport is lenient about it."""
        self.producer = None


def _frames(sent: bytes) -> list[tuple[int, bytes]]:
    """Every websocket frame in what the Portal wrote after the handshake answer."""
    rest = sent.partition(b"\r\n\r\n")[2]
    frames = []
    while rest:
        opcode, length, start = rest[0] & 0x0F, rest[1] & 0x7F, 2
        if length == _LENGTH_16:
            length, start = int.from_bytes(rest[2:4], "big"), 4
        elif length == _LENGTH_64:
            length, start = int.from_bytes(rest[2:10], "big"), 10
        frames.append((opcode, rest[start : start + length]))
        rest = rest[start + length :]
    return frames


class GameSocket:
    """One game websocket as the browser that opened it sees it."""

    def __init__(self, protocol: SecureWebSocketClient, transport: _SocketTransport) -> None:
        self.protocol = protocol
        self.transport = transport

    def received(self, kind: str) -> list[tuple[list[Any], dict[str, Any]]]:
        """The ``[kind, args, kwargs]`` messages the browser was sent, in order."""
        messages = [
            json.loads(payload)
            for opcode, payload in _frames(self.transport.value())
            if opcode == _TEXT_OPCODE
        ]
        return [(args, kwargs) for name, args, kwargs in messages if name == kind]

    def type(self, line: str) -> None:
        """Send one line the way the web client's composer does."""
        self.protocol.onMessage(json.dumps(["text", [line], {}]).encode(), False)

    @property
    def close(self) -> tuple[int, str] | None:
        """The close code and reason the browser reads, or None while the socket is open."""
        for opcode, payload in _frames(self.transport.value()):
            if opcode == _CLOSE_OPCODE:
                return int.from_bytes(payload[:2], "big"), payload[2:].decode()
        return None

    @property
    def signed_in(self) -> bool:
        """Whether the Server holds a signed-in session for this socket."""
        session = evennia.SESSION_HANDLER.get(self.protocol.sessid)
        return bool(session and session.logged_in)


class TelnetWindow(Session):
    """A telnet client's side of the Portal: the lines printed, and whether it was closed.

    ``disconnect`` prints the reason it is given and closes, as Evennia's
    ``TelnetProtocol.disconnect`` does.
    """

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.closed = False

    def at_login(self) -> None:
        """The Server signed this window in; Evennia's telnet protocol sets a flag here."""

    def send_text(self, text: str | None = None, *_args: Any, **_kwargs: Any) -> None:
        if text:
            self.lines.append(strip_ansi(text))

    def send_default(self, cmdname: str, *_args: Any, **_kwargs: Any) -> None:
        """A plain telnet client is shown nothing for a structured message."""

    def disconnect(self, reason: str | None = None) -> None:
        self.send_text(reason)
        self.closed = True
        self.sessionhandler.disconnect(self)

    def type(self, line: str) -> str:
        """Send one line and return what was printed in answer.

        A command that raises prints its traceback, which no journey should pass over.
        """
        start = len(self.lines)
        self.sessionhandler.data_in(self, text=[[line], {}])
        printed = "\n".join(self.lines[start:])
        if "Traceback (most recent call last)" in printed:
            raise AssertionError(printed)
        return printed


class GameWire(ExitStack):
    """Both session handlers with the AMP link between them run in place.

    Use it as a context manager. Everything crossing the link is pickled and unpickled, as
    the real one does, so nothing reaches the other side by sharing an object.
    """

    def __enter__(self) -> Self:
        super().__enter__()
        self.portal = PortalSessionHandler()
        self._server_is_up = True
        server_service = evennia.EVENNIA_SERVER_SERVICE
        self.enter_context(patch.object(server_service, "amp_protocol", self, create=True))
        self.enter_context(
            patch.object(evennia, "EVENNIA_PORTAL_SERVICE", SimpleNamespace(amp_protocol=self))
        )
        # A command that asks "[Y]/N?" goes on one reactor turn after the answer. No reactor
        # runs in a test, so the turn is taken at once.
        self.enter_context(
            patch(
                "evennia.commands.cmdhandler.deferLater",
                lambda _reactor, _seconds, run, *args, **kwargs: run(*args, **kwargs),
            )
        )
        self.callback(self._close_all)
        return self

    def _close_all(self) -> None:
        for window in list(self.portal.values()):
            window.disconnect("")

    @contextmanager
    def server_restart(self, *, stopped: bool = False) -> Iterator[None]:
        """Restart the Server around the body, which runs while the Portal is up alone.

        A reload tells the Portal about every session first. A Server that was ``stopped``
        does not, so what comes back is what the Portal already knew. The new Server gets
        what the real Portal sessions give, through Evennia's own sync.
        """
        handler = evennia.SESSION_HANDLER
        if not stopped:
            handler.all_sessions_portal_sync()
        handler.clear()
        self._server_is_up = False
        try:
            yield
        finally:
            self._server_is_up = True
        # The hook starts the game's scripts and tickers, which no reactor runs in a test.
        with patch.object(evennia.EVENNIA_SERVER_SERVICE, "at_post_portal_sync"):
            handler.portal_sessions_sync(self._across(self.portal.get_all_sync_data()))

    # -- the player's side ----------------------------------------------------

    def open_socket(
        self, *, address: str, cookie: str = "", peer: str = PROXY_ADDRESS
    ) -> GameSocket:
        """The web client opens the game socket from ``address``, behind the proxy.

        ``peer`` is who holds the other end of the connection, for a client that reaches the
        Portal by itself and only claims to come from ``address``.
        """
        headers = [
            "GET /ws/game/ HTTP/1.1",
            "Host: localhost",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}",
            "Sec-WebSocket-Version: 13",
            f"X-Forwarded-For: {EDGE_ADDRESS}",
            f"X-Real-IP: {address}",
        ]
        if cookie:
            headers.append(f"Cookie: sessionid={cookie}")
        factory = WebSocketServerFactory()
        factory.sessionhandler = self.portal
        protocol = SecureWebSocketClient()
        protocol.factory = factory
        transport = _SocketTransport(peer)
        self._skip_connection_throttle()
        protocol.makeConnection(transport)
        self.callback(self._stop_ping, protocol)
        protocol.dataReceived("\r\n".join([*headers, "", ""]).encode())
        return GameSocket(protocol, transport)

    def open_telnet(self, *, address: str) -> TelnetWindow:
        """A telnet client connects straight to the Portal from ``address``."""
        window = TelnetWindow()
        window.init_session("telnet", address, self.portal)
        self._skip_connection_throttle()
        self.portal.connect(window)
        return window

    def _skip_connection_throttle(self) -> None:
        """The Portal takes two connections a second; a test opens them faster."""
        self.portal.connection_last = 0

    @staticmethod
    def _stop_ping(protocol: SecureWebSocketClient) -> None:
        if protocol.autoPingPendingCall is not None:
            protocol.autoPingPendingCall.cancel()
            protocol.autoPingPendingCall = None

    # -- the AMP link, both directions ----------------------------------------

    @staticmethod
    def _across(data: dict[str, Any]) -> dict[str, Any]:
        return pickle.loads(pickle.dumps(data))  # noqa: S301 - this test's own data

    def send_AdminPortal2Server(  # noqa: N802 - Evennia's name
        self, session: Session, operation: str = "", **kwargs: Any
    ) -> None:
        if not self._server_is_up:
            return
        handler = evennia.SESSION_HANDLER
        if operation == amp.PCONN:
            handler.portal_connect(self._across(kwargs["sessiondata"]))
        elif operation == amp.PDISCONN and session.sessid in handler:
            handler.portal_disconnect(handler[session.sessid])

    def send_MsgPortal2Server(self, session: Session, **kwargs: Any) -> None:  # noqa: N802
        handler = evennia.SESSION_HANDLER
        if session.sessid in handler:
            handler.data_in(handler[session.sessid], **self._across(kwargs))

    def send_AdminServer2Portal(  # noqa: N802 - Evennia's name
        self, session: Session, operation: str = "", **kwargs: Any
    ) -> None:
        if operation == amp.SSYNC:
            self.portal.server_session_sync(
                self._across(kwargs["sessiondata"]), kwargs.get("clean", True)
            )
            return
        window = self.portal.get(session.sessid)
        if operation == amp.SDISCONN:
            self.portal.server_disconnect(window, reason=kwargs["reason"])
        elif operation == amp.SLOGIN and window:
            self.portal.server_logged_in(window, self._across(kwargs["sessiondata"]))

    def send_MsgServer2Portal(self, session: Session, **kwargs: Any) -> None:  # noqa: N802
        window = self.portal.get(session.sessid)
        if window:
            self.portal.data_out(window, **self._across(kwargs))


class GameWireCase(JourneyCase):
    """Ysmay, a player who can sign in every way there is, and the wire she plays over."""

    def setUp(self) -> None:
        super().setUp()
        self.wire = self.enterContext(GameWire())
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_signed_up_player("Ysmay")

    def make_signed_up_player(self, name: str):
        """A player with a character in the Lantern, a password and a verified email address."""
        character = self.make_player(name, room=self.room)
        ensure_playable_lock(character)
        account = self.account_of(character)
        account.set_password(PASSWORD)
        account.save()
        EmailAddress.objects.create(user=account, email=account.email, primary=True, verified=True)
        return account

    @staticmethod
    def browser(address: str = HOME_ADDRESS) -> Client:
        """A browser whose requests reach the site through the proxy from ``address``."""
        return Client(HTTP_X_REAL_IP=address)

    def sign_in(self, browser: Client, password: str = PASSWORD):
        return browser.post(
            SIGN_IN,
            {"username": self.ysmay.username, "password": password},
            content_type="application/json",
        )

    def open_game(self, browser: Client, address: str = HOME_ADDRESS) -> GameSocket:
        """The page is loaded, then the web client opens its game socket with the cookie."""
        browser.get(ACCOUNT)
        return self.wire.open_socket(address=address, cookie=browser.cookies["sessionid"].value)

    def assert_plays(self, socket: GameSocket) -> None:
        self.assertIsNone(socket.close)  # noqa: PT009 - unittest style
        self.assertTrue(socket.signed_in)  # noqa: PT009 - unittest style
