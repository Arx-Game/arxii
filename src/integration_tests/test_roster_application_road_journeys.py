"""Journeys on the road from applying for a roster character to an answer (#5751).

A player applies, staff read about it in their mail and their inbox, staff answer, and
a player who changed their mind withdraws. Every request goes to the real endpoint and
every mail is read from the outbox, as the person who got it would read it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.test import override_settings, tag
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status

from evennia_extensions.factories import AccountFactory, CharacterFactory, EmailAddressFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.gm.factories import GMRosterInviteFactory, GMTableFactory
from world.gm.models import GMProfile, GMRosterInvite
from world.registration.services import issue_invite
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterFactory
from world.roster.models import ApplicationStatus, RosterApplication, RosterEntry, RosterTenure
from world.roster.models.choices import ActivityRequirement, RosterType
from world.stories.factories import StoryFactory, StoryParticipationFactory

SITE = "https://arx.test"
STAFF_ADDRESS = "staff@example.com"
APPLICATION_TEXT = "Her quarrel with the harbor guild is the story I'd most like to play out."

#: Prints the staff addresses that the server's settings hold, as JSON.
READ_THE_SETTING = (
    "import json; from server.conf import settings; "
    "print(json.dumps(getattr(settings, 'STAFF_NOTIFICATION_EMAILS', None)))"
)


def staff_addresses_read_from(value: str) -> list[str] | None:
    """What `settings.py` makes of STAFF_NOTIFICATION_EMAILS=``value``, in a fresh process."""
    read = subprocess.run(
        [sys.executable, "-c", READ_THE_SETTING],
        cwd=settings.GAME_DIR,
        env={
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "server.conf.settings",
            "STAFF_NOTIFICATION_EMAILS": value,
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(read.stdout.splitlines()[-1])


@override_settings(SITE_URL=SITE, STAFF_NOTIFICATION_EMAILS=[STAFF_ADDRESS])
class TheRoadToARosterCharacter(JourneyCase):
    """Corin and Hobb apply for characters, and a staff member answers."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        RosterFactory(roster_type=RosterType.AVAILABLE)
        RosterFactory(roster_type=RosterType.ACTIVE)
        staff = AccountFactory(username="warden", is_staff=True)
        PlayerDataFactory(account=staff)
        cls.staff_pk = staff.pk
        cls.corin_pk = cls._player("corin")
        cls.hobb_pk = cls._player("hobb")
        flush_cache()

    @staticmethod
    def _player(username: str) -> int:
        account = AccountFactory(username=username, email=f"{username}@example.com")
        PlayerDataFactory(account=account)
        EmailAddressFactory(user=account, email=account.email, verified=True, primary=True)
        return account.pk

    # -- helpers --------------------------------------------------------------

    @property
    def staff(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.staff_pk)

    @property
    def corin(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.corin_pk)

    @property
    def hobb(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.hobb_pk)

    def _on_offer(self, name: str, requirement=ActivityRequirement.NONE) -> RosterEntry:
        return RosterEntryFactory(
            character_sheet=CharacterSheetFactory(character=CharacterFactory(db_key=name)),
            roster=RosterFactory(roster_type=RosterType.AVAILABLE),
            activity_requirement=requirement,
        )

    def _apply(self, account, entry: RosterEntry, text: str = APPLICATION_TEXT):
        return self.api(account).post(
            f"/api/roster/entries/{entry.pk}/apply/", {"message": text}, format="json"
        )

    def _applied(self, account, entry: RosterEntry) -> RosterApplication:
        response = self._apply(account, entry)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT, response.content)
        return RosterApplication.objects.get(
            player_data__account=account, character=entry.character_sheet
        )

    def _withdraw(self, client, application: RosterApplication):
        return client.post(f"/api/roster/applications/{application.pk}/withdraw/")

    def _mail_to(self, address: str) -> EmailMultiAlternatives:
        """The latest mail ``address`` got."""
        return [message for message in mail.outbox if message.to == [address]][-1]

    def _inbox(self) -> list[dict]:
        response = self.api(self.staff).get("/api/staff-inbox/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()["results"]

    def _button_address(self, message: EmailMultiAlternatives) -> str:
        found = re.search(r'<a href="([^"]+)" class="review-button"', message.alternatives[0][0])
        self.assertIsNotNone(found, "the staff mail has no button")
        return found.group(1)

    # -- the whole road -------------------------------------------------------

    def test_applying_answering_and_withdrawing(self) -> None:
        ysmay = self._on_offer("Ysmay")
        tamsin = self._on_offer("Tamsin")

        corins = self._applied(self.corin, ysmay)
        button = self._button_address(self._mail_to(STAFF_ADDRESS))
        hobbs = self._applied(self.hobb, tamsin)

        # The mail leads to the staff page of Corin's application, and the inbox lists both.
        self.assertEqual(button, f"{SITE}/staff/roster-applications/{corins.pk}")
        self.assertEqual(
            {item["title"] for item in self._inbox()},
            {"Application: Ysmay", "Application: Tamsin"},
        )

        self.assertEqual(
            self._withdraw(self.api(self.hobb), hobbs).status_code, status.HTTP_204_NO_CONTENT
        )
        self.assertEqual([item["title"] for item in self._inbox()], ["Application: Ysmay"])

        item = self._inbox()[0]
        opened = self.api(self.staff).get(item["detail_url"])
        self.assertEqual(opened.status_code, status.HTTP_200_OK, opened.content)
        self.assertEqual(opened.json()["application_text"], APPLICATION_TEXT)
        answered = self.api(self.staff).post(
            f"{item['detail_url']}review/", {"action": "approve"}, format="json"
        )
        self.assertEqual(answered.status_code, status.HTTP_200_OK, answered.content)

        self.assertEqual(self._inbox(), [])
        self.assertEqual(
            self._mail_to(self.corin.email).subject, "[Arx II] Application Approved for Ysmay"
        )
        self.assertTrue(
            RosterTenure.objects.filter(
                roster_entry=ysmay, player_data__account=self.corin, end_date__isnull=True
            ).exists()
        )
        self.assertFalse(RosterTenure.objects.filter(roster_entry=tamsin).exists())

    # -- staff ----------------------------------------------------------------

    @tag("regression")
    def test_a_waiting_application_is_listed_in_the_staff_inbox(self) -> None:
        """Regression for #5751. One waiting application made the whole inbox answer 500."""
        application = self._applied(self.corin, self._on_offer("Ysmay"))

        response = self.api(self.staff).get("/api/staff-inbox/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        (item,) = response.json()["results"]
        self.assertEqual(item["title"], "Application: Ysmay")
        self.assertEqual(item["reporter_summary"], "Applicant: corin")
        self.assertEqual(item["detail_url"], f"/api/roster/applications/{application.pk}/")

    @tag("regression")
    def test_an_applicants_history_lists_the_application(self) -> None:
        """Regression for #5751. The history of an account that applied answered 500."""
        self._applied(self.corin, self._on_offer("Ysmay"))

        response = self.api(self.staff).get(f"/api/staff-inbox/accounts/{self.corin.pk}/history/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        applications = response.json()["character_applications"]
        self.assertEqual(applications["total"], 1)
        self.assertEqual(applications["items"][0]["title"], "Application: Ysmay")

    @tag("regression")
    def test_the_button_in_the_staff_mail_opens_the_review_page(self) -> None:
        """Regression for #5751. The button led to an admin address that does not exist."""
        application = self._applied(self.corin, self._on_offer("Ysmay"))

        self.assertEqual(
            self._button_address(self._mail_to(STAFF_ADDRESS)),
            f"{SITE}/staff/roster-applications/{application.pk}",
        )

    @tag("regression")
    def test_the_staff_mail_reaches_every_address_in_the_environment(self) -> None:
        """Regression for #5751. The server never read the addresses the operator set."""
        named = staff_addresses_read_from(" warden@example.com , steward@example.com,")
        self.assertEqual(named, ["warden@example.com", "steward@example.com"])

        with override_settings(STAFF_NOTIFICATION_EMAILS=named):
            self._applied(self.corin, self._on_offer("Ysmay"))

        (staff_mail,) = [m for m in mail.outbox if m.to != [self.corin.email]]
        self.assertEqual(staff_mail.subject, "[Arx II Staff] New Application: Ysmay")
        self.assertEqual(staff_mail.to, ["warden@example.com", "steward@example.com"])

    @tag("regression")
    def test_with_no_staff_address_set_only_the_applicant_gets_mail(self) -> None:
        """Regression for #5751. An empty setting is an empty list, and nothing fails."""
        named = staff_addresses_read_from("")
        self.assertEqual(named, [])

        with override_settings(STAFF_NOTIFICATION_EMAILS=named):
            self._applied(self.corin, self._on_offer("Ysmay"))

        self.assertEqual([m.to for m in mail.outbox], [[self.corin.email]])

    @tag("regression")
    def test_the_text_part_of_every_mail_holds_only_the_message(self) -> None:
        """Regression for #5751. The text part began with the style rules of the HTML part."""
        first = self._applied(self.corin, self._on_offer("Ysmay"))
        read = {
            "Arx II - Application Received": self._mail_to(self.corin.email),
            "📋 New Character Application": self._mail_to(STAFF_ADDRESS),
        }
        second = self._applied(self.hobb, self._on_offer("Tamsin"))
        for application, answer in ((first, "approve"), (second, "deny")):
            self.api(self.staff).post(
                f"/api/roster/applications/{application.pk}/review/",
                {"action": answer},
                format="json",
            )
        read["🎉 Application Approved!"] = self._mail_to(self.corin.email)
        read["Application Update"] = self._mail_to(self.hobb.email)
        issue_invite("newcomer@example.com", self.staff)
        read["Arx II - You Are Invited"] = self._mail_to("newcomer@example.com")

        for heading, message in read.items():
            with self.subTest(heading=heading):
                self.assertEqual(message.body.splitlines()[0], heading)
                self.assertNotIn("font-family", message.body)
                self.assertNotIn("{", message.body)
        # A reader of the text part has no button, so the address stands in it.
        staff_mail = read["📋 New Character Application"].body
        self.assertIn(f"{SITE}/staff/roster-applications/{first.pk}", staff_mail)
        # Words written by a person read as typed, not as HTML codes.
        self.assertIn(APPLICATION_TEXT, staff_mail)

    def test_staff_hear_about_an_application_on_discord(self) -> None:
        with (
            override_settings(STAFF_ALERT_DISCORD_WEBHOOK="https://discord.test/hook"),
            patch("world.staff_inbox.alerts.requests.post") as post,
        ):
            application = self._applied(self.corin, self._on_offer("Ysmay"))

        (sent,) = post.call_args_list
        self.assertEqual(
            sent.kwargs["json"]["content"],
            f"New roster application: Ysmay\n<{SITE}/staff/roster-applications/{application.pk}>",
        )

    # -- the player -----------------------------------------------------------

    @tag("regression")
    @override_settings(CHARACTER_SLOTS_BASELINE=1)
    def test_withdrawing_frees_the_slot_the_refusal_names(self) -> None:
        """Regression for #5751. The refusal said to withdraw, and no request could."""
        application = self._applied(self.corin, self._on_offer("Ysmay"))
        tamsin = self._on_offer("Tamsin")

        refused = self._apply(self.corin, tamsin)
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertIn("withdraw a pending application", refused.content.decode())

        withdrawn = self._withdraw(self.api(self.corin), application)
        self.assertEqual(withdrawn.status_code, status.HTTP_204_NO_CONTENT, withdrawn.content)
        application.refresh_from_db()
        self.assertEqual(application.status, ApplicationStatus.WITHDRAWN)
        self._applied(self.corin, tamsin)

    @tag("regression")
    def test_only_the_applicant_can_withdraw(self) -> None:
        """Regression for #5751. Another player, staff and a visitor are all refused."""
        application = self._applied(self.corin, self._on_offer("Ysmay"))

        for who, client in (
            ("another player", self.api(self.hobb)),
            ("staff", self.api(self.staff)),
            ("a signed-out visitor", self.client),
        ):
            with self.subTest(who=who):
                response = self._withdraw(client, application)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response.content)
                application.refresh_from_db()
                self.assertEqual(application.status, ApplicationStatus.PENDING)

    @tag("regression")
    def test_an_answered_application_cannot_be_withdrawn(self) -> None:
        """Regression for #5751. A withdrawal never undoes an answer staff already gave."""
        application = self._applied(self.corin, self._on_offer("Ysmay"))
        self.api(self.staff).post(
            f"/api/roster/applications/{application.pk}/review/", {"action": "deny"}, format="json"
        )

        response = self._withdraw(self.api(self.corin), application)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(
            response.json()["detail"],
            "Only a pending application can be withdrawn. This one is denied.",
        )
        application.refresh_from_db()
        self.assertEqual(application.status, ApplicationStatus.DENIED)

    @tag("regression")
    def test_the_activity_refusal_names_a_waiting_application_as_one(self) -> None:
        """Regression for #5751. A waiting application was called a character already held."""
        self._applied(self.corin, self._on_offer("Ysmay", ActivityRequirement.HIGH))

        refused = self._apply(self.corin, self._on_offer("Tamsin", ActivityRequirement.LOW))

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(
            refused.json()["message"],
            [
                "Only one character with an activity requirement is allowed at a time; "
                "withdraw the pending application for Ysmay."
            ],
        )

    # -- the character's GM ---------------------------------------------------

    def _gm_of(self, entry: RosterEntry) -> GMProfile:
        """A GM whose table runs a story ``entry``'s character takes part in."""
        table = GMTableFactory(name="The Lantern")
        StoryParticipationFactory(
            story=StoryFactory(primary_table=table), character=entry.character_sheet
        )
        return table.gm

    def _claim(self, account: AccountDB, invite: GMRosterInvite):
        return self.api(account).post(
            "/api/gm/invites/claim/", {"code": invite.code}, format="json"
        )

    @tag("regression")
    def test_a_gms_invite_can_be_claimed_after_a_withdrawal(self) -> None:
        """Regression for #5751. A withdrawal closed the character's invites to that player."""
        ysmay = self._on_offer("Ysmay")
        gm = self._gm_of(ysmay)
        withdrawn = self._applied(self.corin, ysmay)
        self._withdraw(self.api(self.corin), withdrawn)

        claimed = self._claim(self.corin, GMRosterInviteFactory(roster_entry=ysmay, created_by=gm))

        self.assertIn(claimed.status_code, (200, 201), claimed.content)
        withdrawn.refresh_from_db()
        self.assertEqual(withdrawn.status, ApplicationStatus.WITHDRAWN)
        waiting = RosterApplication.objects.get(
            player_data__account=self.corin, status=ApplicationStatus.PENDING
        )
        self.assertEqual(waiting.character, ysmay.character_sheet)

    @tag("regression")
    def test_a_gms_invite_joins_the_application_sent_after_a_withdrawal(self) -> None:
        """Regression for #5751. With a withdrawn and a waiting one, the claim answered 500."""
        ysmay = self._on_offer("Ysmay")
        gm = self._gm_of(ysmay)
        self._withdraw(self.api(self.corin), self._applied(self.corin, ysmay))
        self.assertEqual(self._apply(self.corin, ysmay).status_code, status.HTTP_204_NO_CONTENT)

        claimed = self._claim(self.corin, GMRosterInviteFactory(roster_entry=ysmay, created_by=gm))

        self.assertIn(claimed.status_code, (200, 201), claimed.content)
        waiting = RosterApplication.objects.get(
            player_data__account=self.corin, status=ApplicationStatus.PENDING
        )
        self.assertIn(APPLICATION_TEXT, waiting.application_text)
        self.assertIn("Claimed invite from", waiting.application_text)

    @tag("regression")
    def test_a_gms_invite_joins_the_application_sent_after_a_refusal(self) -> None:
        """Regression for #5751. An older refusal closed the invite while a new one waited."""
        ysmay = self._on_offer("Ysmay")
        gm = self._gm_of(ysmay)
        denied = self._applied(self.corin, ysmay)
        self.api(self.staff).post(
            f"/api/roster/applications/{denied.pk}/review/", {"action": "deny"}, format="json"
        )
        first, second = (GMRosterInviteFactory(roster_entry=ysmay, created_by=gm) for _ in range(2))

        # With nothing waiting, the answer stands.
        refused = self._claim(self.corin, first)
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertIn("already have a finalized application", refused.content.decode())

        self.assertEqual(self._apply(self.corin, ysmay).status_code, status.HTTP_204_NO_CONTENT)
        claimed = self._claim(self.corin, second)

        self.assertIn(claimed.status_code, (200, 201), claimed.content)
        waiting = RosterApplication.objects.get(
            player_data__account=self.corin, status=ApplicationStatus.PENDING
        )
        self.assertIn(APPLICATION_TEXT, waiting.application_text)
        self.assertIn("Claimed invite from", waiting.application_text)
        denied.refresh_from_db()
        self.assertEqual(denied.status, ApplicationStatus.DENIED)

    @tag("regression")
    def test_the_gms_list_names_the_character_applied_for(self) -> None:
        """Regression for #5751. The GM's list of applications showed no character name."""
        ysmay = self._on_offer("Ysmay")
        gm = self._gm_of(ysmay)
        self._applied(self.corin, ysmay)

        for reader in (gm.account, self.staff):
            with self.subTest(reader=reader.username):
                listed = self.api(reader).get("/api/gm/queue/")
                self.assertEqual(listed.status_code, status.HTTP_200_OK, listed.content)
                (row,) = listed.json()["results"]
                self.assertEqual(row["character_key"], "Ysmay")
