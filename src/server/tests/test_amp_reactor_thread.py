"""Regression for server-to-portal sends writing to the socket off the reactor thread."""

import threading
from types import SimpleNamespace
from unittest.mock import patch
import zlib

from django.conf import settings
from django.test import SimpleTestCase, tag
from evennia.server.portal import amp
from evennia.utils.utils import class_from_module
from twisted.application.service import MultiService
from twisted.internet import reactor
from twisted.internet.testing import StringTransport
from twisted.protocols.amp import parseString
from twisted.python import threadable


class RecordingTransport(StringTransport):
    """A transport that notes which thread made each write."""

    def __init__(self) -> None:
        super().__init__()
        self.writers: list[int] = []

    def write(self, data: bytes) -> None:
        self.writers.append(threading.get_ident())
        super().write(data)


class ServerToPortalSendThreadTests(SimpleTestCase):
    """The configured Server service's real AMP link, from factory to socket."""

    def _connect(self):
        """Build the AMP protocol as the Server does, on a recording transport."""
        service_class = class_from_module(settings.EVENNIA_SERVER_SERVICE_CLASS)
        service = object.__new__(service_class)
        MultiService.__init__(service)
        service.info_dict = {}
        service.register_amp()  # not started, so nothing dials the Portal
        protocol = service.amp_service.args[2].buildProtocol(None)
        transport = RecordingTransport()
        with (
            patch.object(service, "get_info_dict", return_value={}, create=True),
            patch.object(service, "run_initial_setup", create=True),
        ):
            protocol.makeConnection(transport)
        transport.clear()  # drop the connection handshake
        transport.writers.clear()
        return protocol, transport

    def _sent(self, transport):
        """Decode every AMP box on the wire into (command, sessid, kwargs)."""
        sent = []
        for box in parseString(transport.value()):
            sessid, kwargs = amp.loads(zlib.decompress(box[b"packed_data"]))
            sent.append((box[b"_command"], sessid, kwargs))
        return sent

    @tag("regression")
    def test_send_from_a_web_thread_is_written_by_the_reactor_thread(self):
        """Regression for #3771.

        Twisted's write buffer is not thread safe, so a message sent during a web
        request could sit unsent until the next write.
        """
        protocol, transport = self._connect()
        session = SimpleNamespace(sessid=7)
        reactor_thread = threading.get_ident()
        queued = []
        line = ["Resist: Failure"]

        def send_from_a_web_request():
            protocol.send_MsgServer2Portal(session, text=line)
            line[0] = "changed after the send"
            protocol.send_AdminServer2Portal(session, operation=amp.SDISCONN, reason="bye")

        with (
            patch.object(threadable, "ioThread", reactor_thread),
            patch.object(reactor, "running", True),
            patch.object(
                reactor,
                "callFromThread",
                side_effect=lambda call, *args: queued.append((call, args)),
            ),
        ):
            web_thread = threading.Thread(target=send_from_a_web_request)
            web_thread.start()
            web_thread.join()
            self.assertEqual(transport.writers, [], "the web thread wrote to the socket")

            for call, args in queued:  # the reactor draining its queue, in order
                call(*args)
            self.assertEqual(transport.writers, [reactor_thread] * 2)
            self.assertEqual(
                self._sent(transport),
                [
                    (b"MsgServer2Portal", 7, {"text": ["Resist: Failure"]}),
                    (b"AdminServer2Portal", 7, {"operation": amp.SDISCONN, "reason": "bye"}),
                ],
            )

            # Already on the reactor thread: written at once, nothing queued.
            protocol.send_MsgServer2Portal(session, text=["now"])
            self.assertEqual(len(queued), 2)
            self.assertEqual(transport.writers, [reactor_thread] * 3)

        # No running reactor (tests, management commands): written by the caller.
        transport.writers.clear()
        with patch.object(reactor, "running", False):
            caller = threading.Thread(
                target=protocol.send_MsgServer2Portal, args=(session,), kwargs={"text": ["x"]}
            )
            caller.start()
            caller.join()
        self.assertEqual(transport.writers, [caller.ident])
