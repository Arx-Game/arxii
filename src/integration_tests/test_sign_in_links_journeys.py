"""Journeys around signing in, and the links that lead there (#5788).

Wren registers under a name with an ``@`` in it, opens the link in her mail twice, and signs
in by name and by address, on the web and on telnet. A visitor filters the roster by gender.
Every address that a mail or a setting names is compared with the routes of the web client.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlparse

from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal import auth as totp_auth
from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.test import override_settings, tag
from evennia import SESSION_HANDLER
from evennia.accounts.models import AccountDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from server.conf.serversession import ServerSession
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.registration.models import get_registration_config
from world.registration.services import issue_invite
from world.roster.email_service import RosterEmailService
from world.roster.factories import (
    RosterApplicationFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import RosterType

REPO_ROOT = Path(__file__).resolve().parents[2]
AUTH = "/api/auth/browser/v1/auth/"
PASSWORD = "Sturdy-pass-5788"  # noqa: S105 - a throwaway password for a test account
WRONG = "The username, email address or password is wrong."
#: What Evennia says at the login screen when the name or the password is wrong.
TELNET_REFUSAL = "Username and/or password is incorrect."
STAFF_ADDRESS = "steward@example.com"

#: Where each provider signs people in. The site has a button for each of them.
PROVIDER_HOSTS = {
    "google": "accounts.google.com",
    "discord": "discord.com",
    "facebook": "www.facebook.com",
}


def with_made_up_clients() -> dict[str, dict[str, Any]]:
    """The game's own provider settings, with a made-up client for each. Nothing here sends a
    request to a provider."""
    return {
        name: {
            **settings.SOCIALACCOUNT_PROVIDERS[name],
            "APP": {"client_id": f"made-up-{name}-client", "secret": "made-up-secret"},
        }
        for name in PROVIDER_HOSTS
    }


def web_client_routes() -> list[re.Pattern[str]]:
    """The addresses that ``App.tsx`` draws a page for, without its "not found" route."""
    app = (REPO_ROOT / "frontend/src/App.tsx").read_text(encoding="utf-8")
    routes = [route for route in re.findall(r'\bpath="([^"]+)"', app) if route.startswith("/")]
    patterns = []
    for route in routes:
        pattern = re.sub(r":\w+", "[^/]+", re.escape(route).replace(r"\:", ":"))
        patterns.append(re.compile(pattern.replace(r"/\*", "(/.*)?") + "/?"))
    return patterns


def addresses_in_the_source() -> dict[str, str]:
    """Every path that server code joins to the site's address, with the file that does."""
    joined = re.compile(r"\{(?:settings\.)?(?:SITE_URL|FRONTEND_URL|frontend_url)\}(/[^\"'\s]*)")
    found = {}
    for path in (REPO_ROOT / "src").rglob("*.py"):
        if "tests" in path.parts or "integration_tests" in path.parts:
            continue
        for address in joined.findall(path.read_text(encoding="utf-8")):
            found[re.sub(r"\{[^}]*\}", "1", address)] = path.name
    return found


class SigningInAndTheLinksThatLeadThere(JourneyCase):
    """Wren, an account called ``wren@keep``, and the mails and pages around her."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        config = get_registration_config()
        config.registration_open = True
        config.save(update_fields=["registration_open"])
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        cache.clear()  # the counts of sent mails and failed sign-ins
        self.addCleanup(cache.clear)  # and the sign-ups counted here, for the next module

    # -- helpers --------------------------------------------------------------

    def _post(self, step: str, client: APIClient | None = None, **fields: str):
        return (client or self.api()).post(f"{AUTH}{step}", fields, format="json")

    def _register(self, username: str = "wren@keep", email: str = "wren@example.com"):
        return self._post("signup", username=username, email=email, password=PASSWORD)

    def _verified(self) -> None:
        self._register()
        EmailAddress.objects.filter(email="wren@example.com").update(verified=True)
        flush_cache()

    def _said(self, response) -> list[str]:
        return [error["message"] for error in response.json()["errors"]]

    @staticmethod
    def _links(message) -> list[str]:
        """Every address in the mail, from the text part and from the HTML part."""
        parts = [message.body]
        if isinstance(message, EmailMultiAlternatives):
            parts += [part[0] for part in message.alternatives]
        return re.findall(r"https?://[^\s\"'<>]+", "\n".join(parts))

    def _verification_key(self) -> str:
        links = [link for link in self._links(mail.outbox[-1]) if "/verify-email/" in link]
        return unquote(links[0].rsplit("/", 1)[1])

    # -- the verification link ------------------------------------------------

    @tag("regression")
    def test_opening_the_verification_link_again_is_a_success(self) -> None:
        """Regression for #5788. The second click answered 400, "already verified"."""
        self._register()
        key = self._verification_key()

        for click in ("first", "second"):
            with self.subTest(click=click):
                response = self._post("email/verify", key=key)
                self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertTrue(EmailAddress.objects.get(email="wren@example.com").verified)

        for wrong in (key[:-4] + "abcd", "no-key-at-all"):
            with self.subTest(wrong=wrong):
                response = self._post("email/verify", key=wrong)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(
                    response.json()["detail"], "Invalid or expired email confirmation key"
                )

    def test_a_verification_link_that_is_too_old_says_so(self) -> None:
        """An expired link is refused, even when the address is verified already."""
        self._verified()
        key = self._verification_key()
        with override_settings(ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS=0):
            response = self._post("email/verify", key=key)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(response.json()["detail"], "Invalid or expired email confirmation key")

    # -- the box "Username or Email" ------------------------------------------

    def test_one_box_takes_a_name_with_an_at_sign_and_an_address(self) -> None:
        self._verified()
        for typed in ("wren@keep", "wren@example.com", "WREN@example.com"):
            with self.subTest(typed=typed):
                client = self.api()
                response = self._post("login", client, username=typed, password=PASSWORD)
                self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
                self.assertEqual(client.get("/api/user/").json()["username"], "wren@keep")

    def test_a_refused_sign_in_reads_the_same_for_every_name(self) -> None:
        """One box takes both, so the answer names both, whether or not an account has it."""
        self._verified()
        for typed in ("wren@keep", "wren@example.com", "nobody", "nobody@keep", "no@example.com"):
            with self.subTest(typed=typed):
                response = self._post("login", username=typed, password="mistyped")
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(self._said(response), [WRONG])

    def test_telnet_signs_in_a_name_with_an_at_sign(self) -> None:
        """Wren types ``connect wren@keep <password>`` at the login screen of a telnet client.
        Her line goes in as the Portal hands it to the Server, and what she reads is what the
        Server hands back to the Portal. The Portal itself is the one part that is not here."""
        self._verified()
        wire = patch("evennia.EVENNIA_SERVER_SERVICE")
        sent = wire.start().amp_protocol.send_MsgServer2Portal
        self.addCleanup(wire.stop)
        session = ServerSession()
        session.init_session("telnet", "127.0.0.1", SESSION_HANDLER)
        session.at_sync()  # an unsigned session gets the commands of the login screen

        def typed(line: str) -> str:
            """What the client is sent in answer to *line*."""
            sent.reset_mock()
            session.data_in(text=[[line], {}])
            frames = [call.kwargs for call in sent.call_args_list]
            lines = [frame["text"][0][0] for frame in frames if "text" in frame]
            return strip_ansi("\n".join(lines))

        self.assertIn(TELNET_REFUSAL, typed("connect wren@keep mistyped"))
        self.assertFalse(session.logged_in)

        told = typed(f"connect wren@keep {PASSWORD}")
        self.assertTrue(session.logged_in)
        self.assertEqual(session.account.username, "wren@keep")
        self.assertIn("You have no available characters. Visit ", told)

    # -- the buttons of the other providers -----------------------------------

    def test_the_form_of_a_provider_button_leads_to_the_provider(self) -> None:
        """The fields are the ones ``initiateSocialLogin`` posts. The redirect is read and not
        followed, so nothing leaves this machine."""
        for name, host in PROVIDER_HOSTS.items():
            with (
                self.subTest(provider=name),
                override_settings(SOCIALACCOUNT_PROVIDERS=with_made_up_clients()),
            ):
                browser = APIClient(enforce_csrf_checks=True)
                browser.get("/api/user/")
                offered = browser.get("/api/social-providers/").json()["providers"]
                self.assertIn(name, [provider["id"] for provider in offered])
                fields = {
                    "provider": name,
                    "callback_url": "http://testserver/auth/callback?next=%2Fadmin%2F",
                    "process": "login",
                    "csrfmiddlewaretoken": browser.cookies["csrftoken"].value,
                }
                response = browser.post(f"{AUTH}provider/redirect", fields, format="multipart")

                self.assertEqual(response.status_code, status.HTTP_302_FOUND, response.content)
                provider = urlparse(response.headers["Location"])
                self.assertEqual((provider.scheme, provider.netloc), ("https", host))
                client = parse_qs(provider.query)["client_id"]
                self.assertEqual(client, [f"made-up-{name}-client"])

    def test_the_session_names_the_step_a_sign_in_waits_for(self) -> None:
        """The page a provider sends the player back to asks this address when nobody is
        signed in: ``AuthCallbackPage`` then shows the form for the code or the mail page."""

        def waiting(client: APIClient) -> list[str]:
            session = client.get(f"{AUTH}session")
            self.assertEqual(session.status_code, status.HTTP_401_UNAUTHORIZED, session.content)
            flows = session.json()["data"]["flows"]
            return [flow["id"] for flow in flows if flow.get("is_pending")]

        self.assertEqual(waiting(self.api()), [])
        self._register()
        client = self.api()
        self._post("login", client, username="wren@keep", password=PASSWORD)
        self.assertEqual(waiting(client), ["verify_email"])

        EmailAddress.objects.filter(email="wren@example.com").update(verified=True)
        flush_cache()
        wren = AccountDB.objects.get(username="wren@keep")
        totp_auth.TOTP.activate(wren, totp_auth.generate_totp_secret())
        client = self.api()
        self._post("login", client, username="wren@keep", password=PASSWORD)
        self.assertEqual(waiting(client), ["mfa_authenticate"])

    # -- the roster's gender filter -------------------------------------------

    @tag("regression")
    def test_each_gender_lists_exactly_its_own_characters(self) -> None:
        """Regression for #5788. "Male" listed women, and "Non-Binary" listed nobody."""
        shelf = RosterFactory(roster_type=RosterType.AVAILABLE)
        people = {"male": "Aldous", "female": "Berenice", "non_binary": "Quill", None: "Vesper"}
        labels = {"male": "Male", "female": "Female", "non_binary": "Non-Binary"}
        for key, name in people.items():
            gender = GenderFactory(key=key, display_name=labels[key]) if key else None
            sheet = CharacterSheetFactory(character=CharacterFactory(db_key=name), gender=gender)
            RosterEntryFactory(character_sheet=sheet, roster=shelf)

        def listed(**query: str) -> list[str]:
            response = self.api().get("/api/roster/entries/", query)
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
            return sorted(row["character"]["name"] for row in response.json()["results"])

        self.assertEqual(listed(), sorted(people.values()))
        for key in labels:
            with self.subTest(gender=key):
                self.assertEqual(listed(gender=key), [people[key]])

    # -- the addresses --------------------------------------------------------

    def _send_every_mail(self) -> None:
        """Every mail of the game that can name an address."""
        self._register()  # the address to verify
        cache.clear()  # an address gets one such mail in three minutes
        self._register(username="wren2")  # an account with that address exists
        for email in ("wren@example.com", "nobody@example.com"):
            self._post("password/request", email=email)
        wren = AccountDB.objects.get(username="wren@keep")
        issue_invite("newcomer@example.com", AccountFactory(username="warden", is_staff=True))
        application = RosterApplicationFactory(
            player_data=PlayerData.objects.get(account=wren),
            character=RosterEntryFactory().character_sheet,
        )
        RosterEmailService.handle_new_application(application)
        RosterEmailService.send_application_approved(application, RosterTenureFactory())
        RosterEmailService.send_application_denied(application)

    @tag("regression")
    @override_settings(STAFF_NOTIFICATION_EMAILS=[STAFF_ADDRESS])
    def test_every_address_we_hand_out_is_a_page_of_the_web_client(self) -> None:
        """Regression for #5788. The sign-up link opened ``/signup``, which is no page."""
        named = {
            urlparse(address.format(key="1")).path: f"HEADLESS_FRONTEND_URLS[{name}]"
            for name, address in settings.HEADLESS_FRONTEND_URLS.items()
        }
        named |= addresses_in_the_source()
        self._send_every_mail()
        self.assertEqual(len(mail.outbox), 9, [message.subject for message in mail.outbox])
        for message in mail.outbox:
            named |= dict.fromkeys(
                (urlparse(link).path for link in self._links(message)), message.subject
            )

        routes = web_client_routes()
        self.assertFalse(any(route.fullmatch("/no-such-page") for route in routes))
        for address, source in named.items():
            path = urlparse(address).path or "/"
            with self.subTest(address=address, source=source):
                self.assertTrue(any(route.fullmatch(path) for route in routes))
