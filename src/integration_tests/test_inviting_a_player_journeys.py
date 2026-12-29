"""Journeys for bringing a new player in: staff account invites and a player's own invites.

While registration is closed staff decide who gets in, with an invite bound to one email
address (#3054) or a link for the first person who uses it (#6087). While it is open any
player may invite a friend with a note (#2483, #3182). Both are walked from the invite
being made to the friend's account being tied to it, through the endpoints the pages use.
Every refusal of a staff invite reads the same, so nobody can probe which addresses hold
one.
"""

from __future__ import annotations

from datetime import timedelta
from itertools import count
import re
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.template import TemplateDoesNotExist
from django.test import override_settings, tag
from django.utils import timezone
from evennia.accounts.models import AccountDB
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.registration.models import AccountInvite, get_registration_config
from world.roster.factories import PlayerDataFactory
from world.roster.models import GameInvite

SITE = "https://arx2.example"
STAFF_INVITES = "/api/staff/invites/"
STATUS = "/api/registration/status/"
SIGNUP = "/api/auth/browser/v1/auth/signup"
GAME_INVITES = "/api/roster/invites/"
GOOGLE_SIGN_IN = "/api/auth/browser/v1/auth/provider/token"
GOOGLE_ANSWER = "allauth.socialaccount.providers.google.views._verify_and_decode"
SEND = "django.core.mail.backends.locmem.EmailBackend.send_messages"
VISITORS = count(1)
TEMPLATE = "world.registration.email_service.render_to_string"


def open_registration(is_open: bool) -> None:
    config = get_registration_config()
    config.registration_open = is_open
    config.save(update_fields=["registration_open"])


@override_settings(SITE_URL=SITE)
class StaffInviteANewPlayer(JourneyCase):
    """Registration is closed, the way the game ships, and staff write to a friend."""

    def setUp(self) -> None:
        super().setUp()
        self.staff = AccountFactory(username="warden", is_staff=True)

    def _issue(self, email: str) -> dict:
        body = {"email": email, "note": "Met at the con."}
        response = self.api(self.staff).post(STAFF_INVITES, body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def _sign_up(self, username: str, email: str, token: str | None) -> Response:
        """A signup from a browser nobody is signed in on."""
        payload = {"username": username, "email": email, "password": "LanternMeadow!853"}
        if token is not None:
            payload["invite_token"] = token
        # Each visitor has an address of their own, as Caddy reports it: signups are limited
        # per address, and the count outlives the test in the process's cache.
        address = f"203.0.113.{next(VISITORS)}"
        return self.api().post(SIGNUP, payload, format="json", HTTP_X_REAL_IP=address)

    def _listed(self, **query: str) -> dict[str, str]:
        rows = self.api(self.staff).get(STAFF_INVITES, query).json()["results"]
        return {row["email"]: row["status"] for row in rows}

    def _resend(self, invite_id: int) -> Response:
        return self.api(self.staff).post(f"{STAFF_INVITES}{invite_id}/resend/")

    def _mailed_token(self) -> str:
        """The token in the newest mail's link to the signup page."""
        body = mail.outbox[-1].body
        link = re.search(rf"{re.escape(SITE)}/register\?invite=([\w-]+)", body)
        self.assertIsNotNone(link, body)
        return link.group(1)

    def test_nobody_needs_an_invite_once_staff_open_registration(self) -> None:
        # A visitor with no account can ask, and the game ships closed.
        asked = self.api().get(STATUS)
        self.assertEqual((asked.status_code, asked.json()), (200, {"open": False}))
        refused = self._sign_up("walk_in", "walk-in@example.com", None)
        self.assertEqual(refused.status_code, 403)

        open_registration(True)
        self.assertEqual(self.api().get(STATUS).json(), {"open": True})
        accepted = self._sign_up("walk_in", "walk-in@example.com", None)
        self.assertEqual(accepted.status_code, 401, accepted.content)

    def test_an_invite_is_on_record_and_its_link_is_mailed(self) -> None:
        # The address is stored in lower case, and the link in the mail is the signup page's.
        invite = self._issue("Newcomer@Example.com")
        self.assertEqual((invite["email"], invite["status"]), ("newcomer@example.com", "pending"))
        # Staff can later see who let this person in, and why.
        self.assertEqual(
            (invite["invited_by_username"], invite["note"]), ("warden", "Met at the con.")
        )
        self.assertEqual(self._listed(), {"newcomer@example.com": "pending"})
        self.assertEqual([sent.to for sent in mail.outbox], [["newcomer@example.com"]])
        self.assertEqual(self._mailed_token(), invite["token"])

    def test_inviting_again_or_resending_mails_the_same_link(self) -> None:
        invite = self._issue("newcomer@example.com")
        mail.outbox.clear()
        self.assertEqual(self._issue("newcomer@example.com")["id"], invite["id"])
        rows = self.api(self.staff).get(STAFF_INVITES).json()["results"]
        self.assertEqual([row["id"] for row in rows], [invite["id"]])
        self.assertEqual([sent.to for sent in mail.outbox], [["newcomer@example.com"]])
        self.assertEqual(self._mailed_token(), invite["token"])

        mail.outbox.clear()
        self.assertEqual(self._resend(invite["id"]).status_code, 200)
        self.assertEqual([sent.to for sent in mail.outbox], [["newcomer@example.com"]])
        self.assertEqual(self._mailed_token(), invite["token"])

    def test_the_mailed_link_lets_exactly_the_invited_address_in_once(self) -> None:
        invite = self._issue("newcomer@example.com")
        token = self._mailed_token()

        # Another address, a made-up token and no token at all are refused alike.
        refusals = [
            self._sign_up("thief", "thief@example.com", token),
            self._sign_up("guesser", "newcomer@example.com", "not-a-real-token"),
            self._sign_up("walk_in", "newcomer@example.com", None),
        ]
        self.assertEqual([r.status_code for r in refusals], [403, 403, 403])
        self.assertEqual({r.content for r in refusals}, {refusals[0].content})

        # The invited address is matched whatever its capitals; 401 is "now verify".
        accepted = self._sign_up("newcomer", "NEWCOMER@example.com", token)
        self.assertEqual(accepted.status_code, 401, accepted.content)
        row = self.api(self.staff).get(STAFF_INVITES).json()["results"][0]
        self.assertEqual((row["status"], row["redeemed_by_username"]), ("redeemed", "newcomer"))

        # A used invite opens nothing more and cannot be mailed again.
        used = self._sign_up("second", "newcomer@example.com", token)
        self.assertEqual((used.status_code, used.content), (403, refusals[0].content))
        sent = len(mail.outbox)
        self.assertEqual(self._resend(invite["id"]).status_code, 400)
        self.assertEqual(len(mail.outbox), sent)

    def _link(self, note: str = "Kit from Discord") -> dict:
        """An invite made with no address, for staff to send themselves (#6087)."""
        response = self.api(self.staff).post(
            STAFF_INVITES, {"email": "", "note": note}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_a_link_with_no_address_lets_the_first_person_in_and_nobody_after(self) -> None:
        uninvited = self._sign_up("walk_in", "walk-in@example.com", None).content
        link, other = self._link(), self._link("Robin")
        self.assertNotEqual(link["token"], other["token"])
        self.assertEqual((link["email"], link["status"]), ("", "pending"))
        self.assertEqual(mail.outbox, [])
        self.assertEqual(self._resend(link["id"]).status_code, 400)

        # A signup that fails does not use the link up.
        self.assertEqual(
            self._sign_up("bad name!", "kit@example.com", link["token"]).status_code, 400
        )
        accepted = self._sign_up("kit", "kit@example.com", link["token"])
        self.assertEqual(accepted.status_code, 401, accepted.content)
        passed_on = self._sign_up("friend", "friend@example.com", link["token"])
        self.assertEqual((passed_on.status_code, passed_on.content), (403, uninvited))
        self.assertFalse(AccountDB.objects.filter(username="friend").exists())

        rows = self.api(self.staff).get(STAFF_INVITES).json()["results"]
        made = {row["note"]: (row["status"], row["redeemed_by_username"]) for row in rows}
        self.assertEqual(
            made, {"Kit from Discord": ("redeemed", "kit"), "Robin": ("pending", None)}
        )

    def test_two_people_on_one_link_at_once_make_one_account(self) -> None:
        """The second passes the gate while the first is still signing up."""
        uninvited = self._sign_up("walk_in", "walk-in@example.com", None).content
        link = self._link()
        self.assertEqual(
            self._sign_up("first", "first@example.com", link["token"]).status_code, 401
        )
        with patch("world.registration.services.signup_allowed", return_value=True):
            late = self._sign_up("late", "late@example.com", link["token"])
        self.assertEqual((late.status_code, late.content), (403, uninvited))
        self.assertFalse(AccountDB.objects.filter(username="late").exists())

    def _sign_up_with_google(self, name: str, token: str) -> Response:
        """A Google sign-in by somebody new, with an invite written into the request.

        Only Google's own answer is made up, so nothing here reaches Google.
        """
        email = f"{name}@example.com"
        google = {
            **settings.SOCIALACCOUNT_PROVIDERS["google"],
            "APP": {"client_id": "made-up-client", "secret": "made-up-secret"},
        }
        body = {
            "provider": "google",
            "process": "login",
            "token": {"client_id": "made-up-client", "id_token": "made-up"},
            "email": email,
            "invite_token": token,
        }
        answer = {"sub": name, "email": email, "email_verified": True, "given_name": name}
        with (
            override_settings(SOCIALACCOUNT_PROVIDERS={"google": google}),
            patch(GOOGLE_ANSWER, return_value=answer),
        ):
            return self.api().post(GOOGLE_SIGN_IN, body, format="json")

    @tag("regression")
    def test_a_link_makes_no_account_through_another_site(self) -> None:
        """Regression for #6087. Signing up through Google never used the invite up, so one
        link made an account for everybody who sent it that way."""
        token = self._link()["token"]
        for name in ("first", "second"):
            with self.subTest(name=name):
                self.assertEqual(self._sign_up_with_google(name, token).status_code, 403)
                self.assertFalse(AccountDB.objects.filter(email=f"{name}@example.com").exists())

        open_registration(True)
        self.assertEqual(self._sign_up_with_google("third", "").status_code, 200)
        self.assertTrue(AccountDB.objects.filter(email="third@example.com").exists())

    def test_a_revoked_link_lets_nobody_in(self) -> None:
        link = self._link()
        self.api(self.staff).post(f"{STAFF_INVITES}{link['id']}/revoke/")
        refused = self._sign_up("kit", "kit@example.com", link["token"])
        self.assertEqual(refused.status_code, 403)

    def test_a_dead_invite_is_replaced_by_a_fresh_one(self) -> None:
        revoked = self._issue("revoked@example.com")
        response = self.api(self.staff).post(f"{STAFF_INVITES}{revoked['id']}/revoke/")
        self.assertEqual(response.json()["status"], "revoked")
        expired = self._issue("expired@example.com")
        row = AccountInvite.objects.get(pk=expired["id"])
        row.expires_at = timezone.now() - timedelta(days=1)
        row.save(update_fields=["expires_at"])

        self.assertEqual(self._listed(status="revoked"), {"revoked@example.com": "revoked"})
        self.assertEqual(self._listed(status="expired"), {"expired@example.com": "expired"})
        uninvited = self._sign_up("walk_in", "walk-in@example.com", None).content
        for dead, state in ((revoked, "revoked"), (expired, "expired")):
            with self.subTest(state=state):
                sent = len(mail.outbox)
                resent = self._resend(dead["id"])
                self.assertEqual((resent.status_code, resent.json()["status"]), (400, state))
                self.assertEqual(len(mail.outbox), sent)
                name = dead["email"].split("@", maxsplit=1)[0]
                refused = self._sign_up(name, dead["email"], dead["token"])
                self.assertEqual((refused.status_code, refused.content), (403, uninvited))

                fresh = self._issue(dead["email"])
                self.assertNotEqual(fresh["id"], dead["id"])
                self.assertEqual(fresh["status"], "pending")
                accepted = self._sign_up(name, dead["email"], fresh["token"])
                self.assertEqual(accepted.status_code, 401, accepted.content)

    def test_an_invite_stands_when_its_mail_cannot_be_sent(self) -> None:
        """The staff page keeps Copy Link, so a dead mail server never costs the invite."""
        with patch(SEND, side_effect=TimeoutError("timed out")):
            invite = self._issue("bounced@example.com")
            resent = self._resend(invite["id"])
        self.assertEqual(invite["status"], "pending")
        self.assertEqual(resent.status_code, 502)
        self.assertEqual(
            resent.json()["detail"], "The invite could not be emailed. Use Copy Link instead."
        )
        with (
            self.assertLogs("world.registration.email_service", level="ERROR"),
            patch(TEMPLATE, side_effect=TemplateDoesNotExist("account_invite.html")),
        ):
            self.assertEqual(self._issue("untemplated@example.com")["status"], "pending")
        self.assertEqual(mail.outbox, [])

        copied = self._sign_up("bounced", "bounced@example.com", invite["token"])
        self.assertEqual(copied.status_code, 401, copied.content)


class APlayerInvitesAFriend(JourneyCase):
    """Registration is open; Ysmay's player asks a friend to join the group."""

    def setUp(self) -> None:
        super().setUp()
        open_registration(True)
        self.ysmay = PlayerDataFactory().account
        self.friend = AccountFactory()

    def _invite(self, message: str = "We need a healer!") -> dict:
        response = self.api(self.ysmay).post(GAME_INVITES, {"message": message}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def _read(self, token: str) -> Response:
        """The register page reading the link, before the friend has an account."""
        return self.api().get(f"{GAME_INVITES}resolve/", {"token": token})

    def _claim(self, token: str) -> Response:
        return self.api(self.friend).post(f"{GAME_INVITES}claim/", {"token": token}, format="json")

    def test_the_friend_reads_the_note_before_they_have_an_account(self) -> None:
        self.assertEqual(self.api().get(STATUS).json(), {"open": True})
        invite = self._invite()
        self.assertEqual((invite["status"], invite["expires_at"]), ("pending", None))
        page = self._read(invite["token"])
        self.assertEqual((page.status_code, page.json()["message"]), (200, "We need a healer!"))

    def test_the_friend_claims_the_invite_once(self) -> None:
        invite = self._invite()
        claimed = self._claim(invite["token"])
        self.assertEqual((claimed.status_code, claimed.json()["status"]), (200, "claimed"))
        self.assertIsNotNone(claimed.json()["claimed_at"])
        self.assertEqual(GameInvite.objects.get(pk=invite["id"]).invited_account, self.friend)

        # A claimed link says nothing and works for nobody else.
        self.assertEqual(self._read(invite["token"]).status_code, 404)
        somebody = self.api(AccountFactory()).post(
            f"{GAME_INVITES}claim/", {"token": invite["token"]}, format="json"
        )
        self.assertEqual(somebody.status_code, 400)
        self.assertEqual(GameInvite.objects.get(pk=invite["id"]).invited_account, self.friend)

    def test_a_player_sees_and_revokes_only_their_own_invites(self) -> None:
        invite = self._invite()
        other = PlayerDataFactory().account
        self.api(other).post(GAME_INVITES, {"message": "Join mine."}, format="json")
        listed = self.api(self.ysmay).get(GAME_INVITES).json()["results"]
        self.assertEqual([row["id"] for row in listed], [invite["id"]])

        url = f"{GAME_INVITES}{invite['id']}/revoke/"
        self.assertEqual(self.api(other).post(url).status_code, 404)
        self.assertEqual(self._read(invite["token"]).status_code, 200)
        self.assertEqual(self.api(self.ysmay).post(url).status_code, 200)
        row = GameInvite.objects.get(pk=invite["id"])
        self.assertEqual((row.status, row.revoked_by), ("revoked", self.ysmay))
        self.assertIsNotNone(row.revoked_at)
        self.assertEqual(self._read(invite["token"]).status_code, 404)
        self.assertEqual(self._claim(invite["token"]).status_code, 400)
        self.assertEqual(self._read("nonexistent-token").status_code, 404)

    def test_a_closed_game_turns_player_invites_off(self) -> None:
        """A player's invite is never a way around the staff gate (#3182)."""
        invite = self._invite()
        open_registration(False)
        refused = self.api(self.ysmay).post(GAME_INVITES, {"message": "Come!"}, format="json")
        self.assertEqual(refused.status_code, 403)
        self.assertIn("registration is closed", refused.json()["detail"])
        self.assertEqual(self._read(invite["token"]).status_code, 404)
        self.assertEqual(self._claim(invite["token"]).status_code, 403)

        # The invite was not spent: it works again once the game opens.
        open_registration(True)
        self.assertEqual(self._claim(invite["token"]).status_code, 200)
