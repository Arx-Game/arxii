"""Regression coverage for the Server's web port during a reload."""

from unittest.mock import patch

from django.test import SimpleTestCase, tag
from evennia.server.service import EvenniaServerService
from evennia.server.webserver import WSGIWebServer
from twisted.internet.error import CannotListenError
from twisted.internet.protocol import Factory
from twisted.internet.selectreactor import SelectReactor
from twisted.python.threadpool import ThreadPool

from server.service import ArxServerService


class MainLoopEndReactor(SelectReactor):
    """A reactor that reports the moment its main loop is about to end.

    Twisted sweeps every remaining reader during the shutdown phase that ends the
    main loop. By then the Portal link is gone and the Portal is starting the
    replacement Server, so this is the last moment the old Server can free its port.
    """

    def disconnectAll(self) -> None:  # noqa: N802 - Twisted's method name
        self.on_main_loop_end()
        super().disconnectAll()


class ReloadListenerTests(SimpleTestCase):
    @tag("regression")
    def test_web_port_is_free_when_the_old_server_main_loop_ends(self) -> None:
        """Regression for #5364. Shutdown closes the web port before the main loop ends."""
        reactor = MainLoopEndReactor()
        with patch.object(EvenniaServerService, "sqlite3_prep"):
            server = ArxServerService()
        listener = WSGIWebServer(
            ThreadPool(minthreads=0), 0, Factory(), interface="127.0.0.1", reactor=reactor
        )
        listener.setName("EvenniaWebServer0")
        listener.setServiceParent(server)
        listener.startService()
        self.addCleanup(listener.stopService)
        port = listener._port.getHost().port
        # twistd registers exactly this hook in production (app.startApplication).
        reactor.addSystemEventTrigger("before", "shutdown", server.stopService)
        bound = []

        def start_replacement() -> None:
            try:
                replacement = reactor.listenTCP(port, Factory(), interface="127.0.0.1")
            except CannotListenError:
                bound.append(False)
                return
            self.addCleanup(replacement.stopListening)
            bound.append(True)

        reactor.on_main_loop_end = start_replacement
        reactor.fireSystemEvent("shutdown")
        for _ in range(5):
            if bound:
                break
            reactor.iterate(0)
        self.assertEqual(bound, [True], "The old Server still held its web port")
