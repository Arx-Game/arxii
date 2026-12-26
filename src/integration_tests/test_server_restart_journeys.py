"""What an open game page meets when the game server alone is stopped and started."""

from __future__ import annotations

from django.test import tag
import evennia

from integration_tests.game_wire import GameWireCase
from server.conf.at_server_startstop import at_server_cold_start


class GameServerStoppedAndStartedTests(GameWireCase):
    """Ysmay's page is open and idle while the game server is stopped and started."""

    @tag("regression")
    def test_an_idle_page_is_brought_back_into_the_world(self) -> None:
        """Regression for an idle page that missed new lines while it still said "In world".

        A stopped Server takes every character out of play, and the Portal keeps the socket.
        The page only takes its character up again on a new socket, so the old one closes,
        with no reason, which the web client answers by connecting again.
        """
        browser = self.browser()
        self.sign_in(browser)
        socket = self.open_game(browser)
        self.assertIsNotNone(evennia.SESSION_HANDLER[socket.protocol.sessid].puppet)

        # What the Server does as it stops, and the hook it runs as it comes up again.
        self.ysmay.unpuppet_all()
        with self.wire.server_restart(stopped=True):
            at_server_cold_start()

        self.assertEqual(socket.close, (1000, ""))
        again = self.open_game(browser)
        self.assert_plays(again)
        self.assertIsNotNone(evennia.SESSION_HANDLER[again.protocol.sessid].puppet)

    def test_a_page_that_kept_its_character_stays_connected(self) -> None:
        """A Server that was killed never let go of the character, so the socket stands."""
        browser = self.browser()
        self.sign_in(browser)
        socket = self.open_game(browser)

        with self.wire.server_restart(stopped=True):
            at_server_cold_start()

        self.assert_plays(socket)
        self.assertIsNotNone(evennia.SESSION_HANDLER[socket.protocol.sessid].puppet)
