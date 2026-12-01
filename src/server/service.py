"""Arx lifecycle guards around Evennia's Server service."""

from django.conf import settings
from django.db import close_old_connections
from evennia.server.service import EvenniaServerService
from evennia.server.webserver import WSGIWebServer
from twisted.application import internet
from twisted.internet.defer import Deferred, DeferredList, maybeDeferred

from server.amp_client import ArxAMPClientFactory


class ArxServerService(EvenniaServerService):
    """Evennia's Server service with the Arx maintenance and Portal-link guards."""

    def register_amp(self) -> None:
        """Connect to the Portal through ``ArxAMPClientFactory`` (#3771).

        Evennia's method with the factory replaced; it has no setting for that.
        """
        interface = ""
        if settings.AMP_INTERFACE != "127.0.0.1":
            interface = f"-{settings.AMP_INTERFACE}"
        self.info_dict["amp"] = f"amp {interface}: {settings.AMP_PORT}"
        factory = ArxAMPClientFactory(self)  # noqa: SEED_FACTORY - Twisted's, not test data
        self.amp_service = internet.TCPClient(settings.AMP_HOST, settings.AMP_PORT, factory)
        self.amp_service.setName("ServerAMPClient")
        self.amp_service.setServiceParent(self)

    def stopService(self) -> Deferred:  # noqa: N802 - Twisted's IService method name
        """Stop every child service and wait until each web port's socket is closed (#5364).

        Evennia's ``WSGIWebServer.stopService`` drops the Deferred that fires when its
        socket closes, so the reactor stopped before the close ran and the old Server
        held its web port until the process exited. The Portal starts the replacement
        as soon as AMP drops, and that replacement could not bind the port (Sentry
        ARX2-5). Closing the ports here first, and returning their Deferreds, keeps
        the reactor running until every socket is closed. The parent call then stops
        the thread pools; closing a port twice does nothing.
        """
        closing = [
            maybeDeferred(internet.TCPServer.stopService, child)
            for child in self
            if isinstance(child, WSGIWebServer)
        ]
        return DeferredList([*closing, super().stopService()])

    def server_maintenance(self) -> None:
        """Discard stale connections before maintenance performs any query."""
        close_old_connections()
        super().server_maintenance()
