"""Journeys: staff keep a player out with ``ban``, and end a session with ``boot`` (#5679).

Ysmay is a player with a password and a character. A staff member signs in on telnet and
types the commands; Ysmay comes in by the web sign-in page, by the game websocket her
browser opens with its cookie, and by telnet. Every websocket here goes through the real
Portal protocol with the headers production's proxy sends (``game_wire``).
"""

from __future__ import annotations

from unittest import mock

from allauth.account.models import EmailAddress
from allauth.core.context import request_context
from allauth.headless.socialaccount.internal import complete_login
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import Client, RequestFactory, tag
from evennia.accounts.models import AccountDB
from evennia.utils.utils import class_from_module

from integration_tests.game_wire import GameSocket, GameWire
from integration_tests.harness import JourneyCase
from world.registration.models import RegistrationConfig
from world.roster.services.staff_characters import ensure_playable_lock

PASSWORD = "LanternLight9!"  # noqa: S105 - a throwaway password for a test account
HOME_ADDRESS = "203.0.113.7"
OTHER_ADDRESS = "198.51.100.4"
STAFF_ADDRESS = "192.0.2.50"
SIGN_IN = "/api/auth/browser/v1/auth/login"
ACCOUNT = "/api/user/"
OWN_CHARACTERS = "/api/roster/entries/mine/"

REFUSED = "This account is not allowed to sign in."


@tag("regression")
class BanAndBootJourney(JourneyCase):
    """Ysmay at home, and staff at a telnet window."""

    def setUp(self) -> None:
        super().setUp()
        self.wire = self.enterContext(GameWire())
        room = self.make_room("The Lantern")
        self.ysmay = self._player("Ysmay", room)
        warden = self._player("Warden", room)
        warden.is_superuser = True
        warden.save()
        self.staff = self.wire.open_telnet(address=STAFF_ADDRESS)
        self.staff.type(f"connect {warden.username} {PASSWORD}")

    def _player(self, name: str, room):
        character = self.make_player(name, room=room)
        ensure_playable_lock(character)
        account = self.account_of(character)
        account.set_password(PASSWORD)
        account.save()
        EmailAddress.objects.create(user=account, email=account.email, primary=True, verified=True)
        return account

    # -- what staff type ------------------------------------------------------

    def ban(self, who: str) -> None:
        """Staff type ``ban``, or ``ban/ip`` for an address, and answer its question."""
        command = "ban/ip" if who[0].isdigit() else "ban"
        self.assertIn("[Y]/N?", self.staff.type(f"{command} {who}"))
        self.assertIn("was added", self.staff.type("y"))

    def unban(self) -> None:
        """Staff lift the one ban on the list."""
        self.assertIn("[Y]/N?", self.staff.type("unban 1"))
        self.assertIn("Cleared ban 1", self.staff.type("y"))

    # -- how Ysmay comes in ---------------------------------------------------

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

    @staticmethod
    def signed_in_as(browser: Client) -> str | None:
        """The account name the site gives this browser, or None: the answer is then empty."""
        answer = browser.get(ACCOUNT)
        return answer.json()["username"] if answer.content else None

    @staticmethod
    def told_at_the_end(socket: GameSocket) -> list[str]:
        """The lines the web client shows for a session the Server ended."""
        return [kwargs["message"] for _args, kwargs in socket.received("session_ended")]

    def assert_plays(self, socket: GameSocket) -> None:
        self.assertIsNone(socket.close)
        self.assertTrue(socket.signed_in)

    def assert_refused(self, socket: GameSocket) -> None:
        self.assertFalse(socket.signed_in)
        self.assertEqual(self.told_at_the_end(socket), [REFUSED])
        self.assertEqual(socket.close, (1000, "ban"))

    # -- ban, one journey for each way in -------------------------------------

    def test_ban_refuses_the_web_sign_in_page(self) -> None:
        """Regression for #5679. Web sign-in never read the ban list."""
        self.ban(f"{self.ysmay.username}: harassment")

        refused = self.sign_in(self.browser())
        self.assertEqual(refused.status_code, 403)
        self.assertEqual([error["message"] for error in refused.json()["errors"]], [REFUSED])
        self.assertNotIn("harassment", refused.content.decode())
        # A wrong password reads as it always did, so the page never confirms a ban to a
        # stranger who only knows the name.
        self.assertEqual(self.sign_in(self.browser(), "not it").status_code, 400)

        self.unban()
        browser = self.browser()
        self.assertEqual(self.sign_in(browser).status_code, 200)
        self.assertEqual(self.signed_in_as(browser), self.ysmay.username)

    def test_ban_refuses_the_game_socket_a_signed_in_browser_opens(self) -> None:
        """Regression for #5679. The socket signed in from the cookie with no ban check."""
        browser = self.browser()
        self.sign_in(browser)
        self.assert_plays(self.open_game(browser))

        self.ban(f"{self.ysmay.username}: harassment")
        self.assert_refused(self.open_game(browser))

        self.unban()
        self.assert_plays(self.open_game(browser))

    def test_ban_treats_a_signed_in_browser_as_signed_out(self) -> None:
        """Regression for #5679. Every signed-in web request went on working after a ban."""
        browser = self.browser()
        self.sign_in(browser)
        self.assertEqual(browser.get(OWN_CHARACTERS).status_code, 200)

        self.ban(f"{self.ysmay.username}")
        self.assertIsNone(self.signed_in_as(browser))
        self.assertEqual(browser.get(OWN_CHARACTERS).status_code, 403)

        self.unban()
        self.assertEqual(self.signed_in_as(browser), self.ysmay.username)
        self.assertEqual(browser.get(OWN_CHARACTERS).status_code, 200)

    def test_ban_refuses_telnet_by_name_and_by_email(self) -> None:
        """Regression for #5679. ``connect <email>`` passed the check, which knew only names."""
        self.ban(f"{self.ysmay.username}: harassment")
        by_name = self.wire.open_telnet(address=HOME_ADDRESS)
        self.assertIn(REFUSED, by_name.type(f"connect {self.ysmay.username} {PASSWORD}"))
        by_email = self.wire.open_telnet(address=HOME_ADDRESS)
        told = by_email.type(f"connect {self.ysmay.email} {PASSWORD}")
        self.assertEqual(told, REFUSED)
        self.assertTrue(by_email.closed)

        # Refused tries are not failed passwords, so they do not lock the address out.
        for _ in range(6):
            by_name = self.wire.open_telnet(address=HOME_ADDRESS)
            self.assertIn(REFUSED, by_name.type(f"connect {self.ysmay.username} {PASSWORD}"))

        self.unban()
        let_in = self.wire.open_telnet(address=HOME_ADDRESS)
        self.assertIn("Ysmay", let_in.type(f"connect {self.ysmay.username} {PASSWORD}"))
        self.assertFalse(let_in.closed)

    def test_a_banned_name_is_matched_however_staff_spaced_the_line(self) -> None:
        """Regression for #5679. A space or a colon in the line stored a name nothing matched."""
        for line in ("{name} : harassment", "{name}: harassment: three times"):
            with self.subTest(line=line):
                self.ban(line.format(name=self.ysmay.username.upper()))
                self.assertEqual(self.sign_in(self.browser()).status_code, 403)
                self.unban()

    def test_an_address_ban_reads_the_players_address_behind_the_proxy(self) -> None:
        """Regression for #5679. The game socket took the public edge's address for the player's."""
        home, away = self.browser(HOME_ADDRESS), self.browser(OTHER_ADDRESS)
        self.sign_in(home)
        self.ban("203.0.113.*: harassment")

        self.assertEqual(self.sign_in(self.browser(HOME_ADDRESS)).status_code, 403)
        self.assertIsNone(self.signed_in_as(home))
        self.assert_refused(self.open_game(home, HOME_ADDRESS))
        self.assertEqual(self.sign_in(away).status_code, 200)
        self.assert_plays(self.open_game(away, OTHER_ADDRESS))
        # The header is the proxy's to set. A client that reaches the Portal by itself and
        # claims another address is known by the one it connected from.
        claimed = self.wire.open_socket(
            address=OTHER_ADDRESS, cookie=away.cookies["sessionid"].value, peer=HOME_ADDRESS
        )
        self.assert_refused(claimed)

        # One address is one address: the pattern for .7 used to match .77 as well.
        self.unban()
        self.ban("203.0.113.7")
        neighbour = self.browser("203.0.113.77")
        self.assertEqual(self.sign_in(neighbour).status_code, 200)

    def test_ban_ends_the_sessions_that_are_already_open(self) -> None:
        """Regression for #5679. A banned player who was in the game stayed in it."""
        browser = self.browser()
        self.sign_in(browser)
        socket = self.open_game(browser)
        window = self.wire.open_telnet(address=HOME_ADDRESS)
        window.type(f"connect {self.ysmay.username} {PASSWORD}")

        self.ban(f"{self.ysmay.username}: harassment")
        self.assert_refused(socket)
        self.assertEqual(window.lines[-1], REFUSED)
        self.assertTrue(window.closed)

    def test_a_colon_or_a_newer_address_never_bans_something_else(self) -> None:
        """Regression for #5679. A reason with an address in it banned that address instead."""
        self.ban(f"{self.ysmay.username}: from {OTHER_ADDRESS}: again")
        self.assertEqual(self.sign_in(self.browser(HOME_ADDRESS)).status_code, 403)
        self.unban()
        self.assertIn("IPv6 address by account name", self.staff.type("ban/ip 2001:db8::1"))
        self.assertNotIn("2001", self.staff.type("ban"))

    def test_nobody_signs_up_from_a_banned_address(self) -> None:
        """Regression for #5679. The account was made and the invite spent, then refused."""
        RegistrationConfig.objects.update_or_create(pk=1, defaults={"registration_open": True})
        self.ban("203.0.113.*")
        self.assertEqual(self.sign_up("hobb").status_code, 403)
        self.assertFalse(AccountDB.objects.filter(username="hobb").exists())

        self.unban()
        self.assertEqual(self.sign_up("hobb").status_code, 401)  # signed up; now verify the email
        self.assertTrue(AccountDB.objects.filter(username="hobb").exists())

    def sign_up(self, name: str):
        return self.browser().post(
            "/api/auth/browser/v1/auth/signup",
            {"username": name, "email": f"{name}@example.com", "password": PASSWORD},
            content_type="application/json",
        )

    def test_the_sign_in_addresses_for_phone_apps_are_not_there(self) -> None:
        """Regression for #5679. They load an account after the ban check has run."""
        self.assertEqual(self.browser().post("/api/auth/app/v1/auth/login").status_code, 404)

    def test_ban_refuses_a_sign_in_through_another_site(self) -> None:
        """Regression for #5679. Google and the others came back signed in after a ban."""
        self.ban(f"{self.ysmay.username}: harassment")
        back = self.come_back_from_google()
        self.assertFalse(back.request.user.is_authenticated)
        self.assertEqual(
            back.url,
            "https://arx.example/auth/callback?error=sign_in_refused&error_process=login",
        )

        self.unban()
        self.assertEqual(self.come_back_from_google().request.user, self.ysmay)

    def come_back_from_google(self):
        """allauth's last step, once Google has said who the browser belongs to."""
        request = RequestFactory().get("/accounts/google/login/callback/")
        request.META["HTTP_X_REAL_IP"] = HOME_ADDRESS
        request.user = AnonymousUser()
        SessionMiddleware(lambda _request: None).process_request(request)
        MessageMiddleware(lambda _request: None).process_request(request)
        google = {"provider": "google", "uid": "1"}
        SocialAccount.objects.get_or_create(user=self.ysmay, **google)
        login = SocialLogin(user=AccountDB(), account=SocialAccount(**google))
        login.state = {
            "process": "login",
            "next": "https://arx.example/auth/callback",
            "headless": True,
        }
        with request_context(request):
            answer = complete_login(request, login)
        answer.request = request
        return answer

    def test_web_staff_who_ban_their_own_address_can_still_lift_the_ban(self) -> None:
        """Regression for #5679. The web client needs its web requests to stay in the game."""
        self.ysmay.is_superuser = True
        self.ysmay.save()
        browser, other = self.browser(), self.browser()
        self.sign_in(browser)
        socket = self.open_game(browser)
        for line in ("ban/ip 203.0.113.*", "y"):
            socket.type(line)
        self.assertEqual(self.sign_in(other).status_code, 403)
        self.assertEqual(self.signed_in_as(browser), self.ysmay.username)
        self.assert_plays(socket)

        for line in ("unban 1", "y"):
            socket.type(line)
        self.assertEqual(self.sign_in(other).status_code, 200)

    def test_the_game_has_no_second_connection_for_browsers(self) -> None:
        """Regression for #5679. Evennia's long-polling client had none of these checks."""
        request = mock.Mock(method=b"POST", args={b"mode": [b"init"]})
        resource = class_from_module(settings.AJAX_CLIENT_CLASS)()
        self.assertEqual(resource.render(request), b"")
        request.setResponseCode.assert_called_once_with(404)

    def test_staff_who_ban_their_own_address_can_still_lift_the_ban(self) -> None:
        """Ending every banned session must not lock staff out."""
        self.ban("192.0.2.*")
        self.assertFalse(self.staff.closed)
        self.unban()

    # -- boot -----------------------------------------------------------------

    def test_boot_ends_a_web_session_with_a_reason_the_client_stays_out_on(self) -> None:
        """Regression for #5679. ``boot`` gave no close reason, so the client came straight back."""
        browser = self.browser()
        self.sign_in(browser)
        socket = self.open_game(browser)

        self.staff.type(f"boot {self.ysmay.username}: Shouting: twice")
        self.assertEqual(
            self.told_at_the_end(socket),
            ["Staff ended this session. Reason given: Shouting: twice"],
        )
        self.assertEqual(socket.close, (1000, "boot"))
        self.assertFalse(socket.signed_in)
        # A boot is not a ban: she may come back when she chooses to.
        self.assert_plays(self.open_game(browser))

    def test_quiet_boot_says_nothing_and_still_stays_out(self) -> None:
        """Regression for #5679. ``boot/quiet`` was undone by the reconnect too."""
        browser = self.browser()
        self.sign_in(browser)
        socket = self.open_game(browser)

        self.staff.type(f"boot/quiet {self.ysmay.username}: Shouting")
        self.assertEqual(self.told_at_the_end(socket), [])
        self.assertEqual(socket.close, (1000, "boot"))

    def test_boot_by_session_id_ends_a_telnet_session_in_plain_words(self) -> None:
        """Regression for #5679. ``boot/sid`` raised an error after it closed the session."""
        window = self.wire.open_telnet(address=HOME_ADDRESS)
        window.type(f"connect {self.ysmay.username} {PASSWORD}")
        seen = len(window.lines)

        told = self.staff.type(f"boot/sid {window.sessid}: Shouting")
        self.assertEqual(window.lines[seen:], ["Staff ended this session. Reason given: Shouting"])
        self.assertTrue(window.closed)
        self.assertIn(self.ysmay.username, told)
        self.assertIn("not the id of a connected session", self.staff.type("boot/sid Ysmay"))
