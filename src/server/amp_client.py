"""The Server's AMP link to the Portal, written only from the reactor thread (#3771).

Django views run in Evennia's web thread pool, so a ``msg()`` during a REST request
reaches the AMP connection from a pool thread. Twisted's transport write buffer and
AMP's request bookkeeping are not thread safe: the tail of a message could sit unsent
until the next write. Every send from the Server to the Portal (game output and admin
operations) passes through ``data_to_portal``, so the handoff lives there.

Evennia's factory builds its own protocol class whatever
``AMP_CLIENT_PROTOCOL_CLASS`` says, so ``ArxServerService.register_amp`` installs
this factory. Only the Server loads this module.
"""

from evennia.server.amp_client import AMPClientFactory, AMPServerClientProtocol
from evennia.server.portal import amp
from twisted.internet import reactor
from twisted.internet.defer import Deferred
from twisted.internet.interfaces import IAddress
from twisted.python.threadable import isInIOThread


class ArxAMPServerClientProtocol(AMPServerClientProtocol):
    """Hand a send made off the reactor thread to the reactor."""

    def data_to_portal(
        self, command: type[amp.amp.Command], sessid: int, **kwargs: object
    ) -> Deferred | None:
        """Send to the Portal, from the reactor thread when one is running.

        With no running reactor (tests, management commands) the caller sends, as in
        Evennia. A handed-off send returns None: its Deferred belongs to the reactor
        thread. The reactor runs handed-off calls in the order they were queued.
        """
        if not reactor.running or isInIOThread():
            return super().data_to_portal(command, sessid, **kwargs)
        # Pickle now: the caller may change these objects before the reactor runs,
        # and anything pickling loads belongs on the caller's database connection.
        packed_data = amp.dumps((sessid, kwargs))
        reactor.callFromThread(self._send_packed, command, packed_data)
        return None

    def _send_packed(self, command: type[amp.amp.Command], packed_data: bytes) -> None:
        self.callRemote(command, packed_data=packed_data).addErrback(self.errback, command.key)


class ArxAMPClientFactory(AMPClientFactory):
    """Evennia's reconnecting factory, building the Arx protocol."""

    def buildProtocol(  # noqa: N802 - Twisted's name
        self,
        addr: IAddress | None,  # noqa: ARG002 - Twisted's signature
    ) -> ArxAMPServerClientProtocol:
        """Create the protocol for a new connection to the Portal."""
        self.resetDelay()
        self.server.amp_protocol = ArxAMPServerClientProtocol()
        self.server.amp_protocol.factory = self
        return self.server.amp_protocol
