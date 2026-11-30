"""Regression coverage for the Server's listener handoff."""

from unittest.mock import patch

from django.test import SimpleTestCase, tag
from evennia.server.service import EvenniaServerService
from evennia.server.webserver import WSGIWebServer
from twisted.internet.error import CannotListenError
from twisted.internet.protocol import Factory
from twisted.internet.selectreactor import SelectReactor
from twisted.python.threadpool import ThreadPool

from server.service import ArxServerService


class PortalDisconnectReactor(SelectReactor):
    """Model AMP disconnecting before reactor cleanup reaches HTTP."""

    def disconnectAll(self):  # noqa: N802 - Twisted lifecycle override
        self.on_portal_disconnect()


class ReloadListenerTests(SimpleTestCase):
    @tag("regression")
    def test_replacement_can_bind_when_reactor_disconnects_amp(self):
        """Regression for #5364. The listener closes before the Portal can launch."""
        reactor = PortalDisconnectReactor()
        with patch.object(EvenniaServerService, "sqlite3_prep"):
            server = ArxServerService()
        listener = WSGIWebServer(
            ThreadPool(minthreads=0), 0, Factory(), interface="127.0.0.1", reactor=reactor
        )
        listener.setName("EvenniaWebServer0")
        listener.startService()
        self.addCleanup(reactor.iterate, 0)
        self.addCleanup(listener.stopService)
        old_port = listener._port.getHost().port
        replacement_ports = []

        def register_listener(service):
            listener.setServiceParent(service)

        def launch_replacement():
            try:
                replacement = reactor.listenTCP(old_port, Factory(), interface="127.0.0.1")
            except CannotListenError:
                return
            replacement_ports.append(replacement)
            self.addCleanup(replacement.stopListening)

        with (
            patch.object(EvenniaServerService, "register_webserver", register_listener),
            patch("server.service.reactor", reactor, create=True),
        ):
            server.register_webserver()
        # During shutdown the AMP connection can be lost before reactor cleanup
        # reaches the HTTP listener. The Portal can start the replacement then.
        reactor.on_portal_disconnect = launch_replacement
        reactor.fireSystemEvent("shutdown")
        reactor.iterate(0)
        self.assertEqual(len(replacement_ports), 1, "Old Server still owns the web listener")
