"""A websocket the browser closes on purpose ends its session on the Server (#5363).

The web client's "Disconnect Character" calls ``WebSocket.close()`` with no status code, which
puts a close frame with an empty body on the wire. Evennia's ``WebSocketClient.onClose`` only
ends the session for close codes 1000 and 1001, so an empty close was kept as a dropped
connection: the Portal never told the Server, the character stayed logged in, and the session
ended only when the Server next tried to write to it (another player's pose in the room).
These tests send real close frames through autobahn's parser into the real protocol class.
"""

from unittest import mock

from autobahn.twisted.websocket import WebSocketServerFactory
from django.test import SimpleTestCase, tag
from twisted.internet.error import ConnectionDone
from twisted.python.failure import Failure
from twisted.test.proto_helpers import StringTransport

from server.portal.secure_websocket import SecureWebSocketClient

HANDSHAKE = (
    b"GET /ws/game/ HTTP/1.1\r\n"
    b"Host: localhost\r\n"
    b"Upgrade: websocket\r\n"
    b"Connection: Upgrade\r\n"
    b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
    b"Sec-WebSocket-Version: 13\r\n\r\n"
)
MASK = b"\x00\x00\x00\x00"
CLOSE_FRAME_EMPTY_BODY = b"\x88\x80" + MASK
CLOSE_FRAME_NORMAL = b"\x88\x82" + MASK + (1000).to_bytes(2, "big")
CLOSE_FRAME_GOING_AWAY = b"\x88\x82" + MASK + (1001).to_bytes(2, "big")
CLOSE_FRAME_APP_RESUME = b"\x88\x82" + MASK + (4000).to_bytes(2, "big")


class _Transport(StringTransport):
    """A transport with the two extras the Portal's ``onOpen`` reads."""

    client = ("127.0.0.1", 50000)

    def setTcpKeepAlive(self, enabled):  # noqa: N802 - Twisted's name
        """Accept the keepalive flag a real TCP transport takes."""

    def unregisterProducer(self):  # noqa: N802 - Twisted's name
        """Autobahn unregisters on drop; a real transport is lenient about it."""
        self.producer = None


@tag("regression")
class WebSocketCloseEndsServerSessionTests(SimpleTestCase):
    """What the Portal does with each close frame a browser can send."""

    def _open_connection(self):
        """A protocol past the websocket handshake, wired to a recording session handler."""
        handler = mock.Mock()
        handler.sessions_from_csessid.return_value = []
        factory = WebSocketServerFactory()
        factory.sessionhandler = handler
        protocol = SecureWebSocketClient()
        protocol.factory = factory
        protocol.makeConnection(_Transport())
        protocol.dataReceived(HANDSHAKE)
        self.addCleanup(self._stop_timers, protocol)
        handler.connect.assert_called_once_with(protocol)
        return protocol, handler

    @staticmethod
    def _stop_timers(protocol):
        """Cancel the auto-ping timer autobahn armed so the reactor is left clean."""
        if protocol.autoPingPendingCall is not None:
            protocol.autoPingPendingCall.cancel()
            protocol.autoPingPendingCall = None

    def test_close_with_no_status_code_ends_the_session(self):
        """Regression for #5363. ``WebSocket.close()`` sends an empty close frame."""
        protocol, handler = self._open_connection()

        protocol.dataReceived(CLOSE_FRAME_EMPTY_BODY)
        protocol.connectionLost(Failure(ConnectionDone()))

        handler.disconnect.assert_called_once_with(protocol)

    def test_normal_close_ends_the_session(self):
        protocol, handler = self._open_connection()

        protocol.dataReceived(CLOSE_FRAME_NORMAL)
        protocol.connectionLost(Failure(ConnectionDone()))

        handler.disconnect.assert_called_once_with(protocol)

    def test_going_away_close_ends_the_session(self):
        protocol, handler = self._open_connection()

        protocol.dataReceived(CLOSE_FRAME_GOING_AWAY)
        protocol.connectionLost(Failure(ConnectionDone()))

        handler.disconnect.assert_called_once_with(protocol)

    def test_page_resume_close_keeps_the_session_for_the_reconnect(self):
        """The client's wake-resume close (4000) leaves the old session to its replacement."""
        protocol, handler = self._open_connection()

        protocol.dataReceived(CLOSE_FRAME_APP_RESUME)
        protocol.connectionLost(Failure(ConnectionDone()))

        handler.disconnect.assert_not_called()

    def test_empty_close_is_logged_as_a_clean_close(self):
        """Regression for #5363. Telemetry named a deliberate empty close a transport loss."""
        protocol, _handler = self._open_connection()

        with mock.patch.object(protocol, "_emit_portal_event") as emit:
            protocol.dataReceived(CLOSE_FRAME_EMPTY_BODY)
            protocol.connectionLost(Failure(ConnectionDone()))

        by_event = {call.args[0]: call.kwargs for call in emit.call_args_list}
        for event in ("close_frame_received", "close_callback"):
            self.assertEqual(by_event[event]["close_code"], 1000, event)
            self.assertEqual(by_event[event]["category"], "clean", event)

    def test_a_dropped_connection_with_no_close_frame_keeps_the_session(self):
        """A network blip sends no close frame; the session waits for the reconnect."""
        from twisted.internet.error import ConnectionLost

        protocol, handler = self._open_connection()

        protocol.connectionLost(Failure(ConnectionLost()))

        handler.disconnect.assert_not_called()
