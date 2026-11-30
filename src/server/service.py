"""Arx lifecycle guards around Evennia's Server service."""

from django.conf import settings
from django.db import close_old_connections
from evennia.server.service import EvenniaServerService
from evennia.server.webserver import WSGIWebServer
from twisted.application import internet
from twisted.internet import reactor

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

    def register_webserver(self) -> None:
        """Release HTTP listeners before reactor shutdown disconnects AMP."""
        super().register_webserver()
        for service in self:
            if isinstance(service, WSGIWebServer):
                # The Portal can launch the replacement as soon as AMP drops.
                # Await the TCP listener close before that happens. Evennia's
                # normal service teardown still stops the WSGI thread pool.
                reactor.addSystemEventTrigger(
                    "before", "shutdown", internet.TCPServer.stopService, service
                )

    def server_maintenance(self) -> None:
        """Discard stale connections before maintenance performs any query."""
        close_old_connections()
        super().server_maintenance()
