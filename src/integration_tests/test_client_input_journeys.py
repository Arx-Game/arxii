"""Journeys: the game checks what a client sends before it uses it (#5699).

A saved sign-in, a screen size, a nick and ``who``, each over the connection a player has: the
browser's websocket with its cookie, or a telnet window (``game_wire``).
"""

from __future__ import annotations

from django.test import tag
import evennia

from evennia_extensions.factories import AccountFactory
from integration_tests.game_wire import HOME_ADDRESS, PASSWORD, GameWireCase, TelnetWindow

NEW_PASSWORD = "AnotherLantern9!"  # noqa: S105 - a throwaway password for a test account


@tag("regression")
class CheckedClientInput(GameWireCase):
    def telnet_in(self, account) -> TelnetWindow:
        """``account`` signs in at a new telnet window."""
        window = self.wire.open_telnet(address=HOME_ADDRESS)
        window.type(f"connect {account.username} {PASSWORD}")
        return window

    @staticmethod
    def size_of(window: TelnetWindow) -> tuple[int, int]:
        """The width and height the Server draws to for this window."""
        return evennia.SESSION_HANDLER.get(window.sessid).get_client_size()

    def test_a_password_changed_in_another_browser_opens_the_game_signed_out(self) -> None:
        """Regression for #5699. The game connection never looked at the password again."""
        old, new = self.browser(), self.browser()
        self.sign_in(old)
        self.sign_in(new)
        self.assert_plays(self.open_game(old))

        # The old browser's page is already open: its next request is the game connection.
        cookie = old.cookies["sessionid"].value
        changed = new.post(
            "/api/auth/browser/v1/account/password/change",
            {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
            content_type="application/json",
        )
        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertFalse(self.wire.open_socket(address=HOME_ADDRESS, cookie=cookie).signed_in)
        # The browser the change was made in is still signed in, and so is a new sign-in.
        self.assert_plays(self.open_game(new))
        self.assertEqual(self.sign_in(old, NEW_PASSWORD).status_code, 200)
        self.assert_plays(self.open_game(old))

    def test_an_account_that_was_switched_off_opens_the_game_signed_out(self) -> None:
        """Regression for #5699. The game connection never asked whether it was active."""
        browser = self.browser()
        self.sign_in(browser)
        self.assert_plays(self.open_game(browser))
        self.ysmay.is_active = False
        self.ysmay.save()
        cookie = browser.cookies["sessionid"].value
        self.assertFalse(self.wire.open_socket(address=HOME_ADDRESS, cookie=cookie).signed_in)

    def test_a_player_with_no_character_reads_who_as_everybody_does(self) -> None:
        """Regression for #5699. They got Evennia's list, which names accounts."""
        reader = AccountFactory(username="reader")
        reader.set_password(PASSWORD)
        reader.save()
        playing = self.telnet_in(self.ysmay)
        waiting = self.telnet_in(reader)
        listed = waiting.type("who")
        self.assertIn("Ysmay", listed)
        self.assertNotIn(self.ysmay.username, listed)
        self.assertNotIn(HOME_ADDRESS, listed)
        self.assertEqual(playing.type("who"), listed)

    def test_a_size_an_account_saved_earlier_is_moved_into_range(self) -> None:
        """Regression for #5699. The saved size was used as it was at every sign-in."""
        self.ysmay.attributes.add(
            "_saved_protocol_flags", {"SCREENWIDTH": {0: 100_000}, "SCREENHEIGHT": {0: 1}}
        )
        window = self.telnet_in(self.ysmay)
        self.assertEqual(self.size_of(window), (500, 5))
        told = window.type("option SCREENWIDTH = 3")
        self.assertIn("20", told)
        self.assertEqual(self.size_of(window), (20, 5))

    def test_a_nick_is_typed_used_and_refused_past_a_limit(self) -> None:
        """Regression for #5699. A nick of any length was saved."""
        window = self.telnet_in(self.ysmay)
        window.type("nick greet $1 = say Hello, $1!")
        self.assertIn('You say "Hello, Hobb!"', window.type("greet Hobb"))
        self.assertIn("at most 80 characters", window.type(f"nick {'a' * 81} = look"))
