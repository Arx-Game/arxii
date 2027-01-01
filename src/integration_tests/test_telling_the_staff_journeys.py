"""Journeys for reaching staff: feedback, bugs, reports, check ideas, petitions, errors.

Ysmay's player writes to staff and Wren, who is staff, works through the inbox. Each
journey goes from the player's request to what Wren reads and does with it. The queue
holds what is still open, newest first, and the player never learns how staff rate them
(#1164, #1279, #2288, #3295).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import override_settings
from evennia.objects.models import ObjectDB
import requests
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.checks.models import CheckType
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.gm.factories import CatalogSuggestionFactory, GMApplicationFactory
from world.player_submissions.models import (
    BugReport,
    CheckProposal,
    Petition,
    PlayerFeedback,
    PlayerReport,
    SubmitterStanding,
    SystemErrorReport,
)
from world.player_submissions.services import run_safely
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import PersonaFactory

SUBMIT = "/api/player-submissions/"
INBOX = "/api/staff-inbox/"
GITHUB_POST = "world.player_submissions.github_issues.requests.post"
DISCORD_POST = "world.staff_inbox.alerts.requests.post"
WEBHOOK = "https://discord.test/hook"
CHECK_IDEA = {
    "proposed_name": "Riverside Tracking",
    "intent": "Following a trail along the riverbank.",
    "situation_text": "Chasing somebody through wetlands.",
}
#: What a player reads when something breaks behind their action.
SOMETHING_BROKE = (
    "Something went wrong. Staff have been notified. You can also leave a bug report "
    "from the account menu."
)


class StaffContactCase(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.player = self.account_of(self.ysmay)
        self.wren = AccountFactory(username="wren", is_staff=True)
        self.face = self.ysmay.sheet_data.primary_persona
        self.hobbs_face = self.hobb.sheet_data.primary_persona
        # A face whose character nobody plays, and one whose character is on no roster.
        self.unplayed = RosterEntryFactory().character_sheet.primary_persona
        self.unlisted = PersonaFactory()

    def _send(self, kind: str, body: dict, *, account=None) -> Response:
        return self.api(account or self.player).post(f"{SUBMIT}{kind}/", body, format="json")

    def _propose(self, **changed: object) -> Response:
        return self._send(
            "check-proposals", {**CHECK_IDEA, "submitted_by_persona": self.face.pk, **changed}
        )

    def _inbox(self, **query: object) -> dict:
        response = self.api(self.wren).get(INBOX, query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _open(self, category: str) -> list[dict]:
        return self._inbox(categories=category)["results"]

    def _listed(self, kind: str) -> list[int]:
        """The ids staff read on the page that lists one kind of submission."""
        response = self.api(self.wren).get(f"{SUBMIT}{kind}/")
        self.assertEqual(response.status_code, 200, response.content)
        return [row["id"] for row in response.json()["results"]]

    def _history(self, account) -> dict:
        return self.api(self.wren).get(f"{INBOX}accounts/{account.pk}/history/").json()

    def _standing(self) -> tuple[int, int]:
        """How many of her submissions staff acted on, and how many they dismissed."""
        counts = SubmitterStanding.objects.filter(account=self.player).values_list(
            "actioned_count", "dismissed_count"
        )
        return counts.first() or (0, 0)


class APlayerWritesToStaff(StaffContactCase):
    def test_feedback_is_sent_only_as_a_face_you_play(self) -> None:
        body = {"reporter_persona": self.face.pk, "description": "Love the new combat!"}
        for face, reason in (
            (self.hobbs_face, "You are not currently playing this persona."),
            (self.unplayed, "This persona's character has no active tenure."),
            (self.unlisted, "This persona's character has no roster entry."),
        ):
            with self.subTest(reason=reason):
                refused = self._send("feedback", {**body, "reporter_persona": face.pk})
                self.assertEqual(refused.status_code, 400)
                self.assertEqual(refused.json(), {"reporter_persona": [reason]})
        self.assertIn(self.api().post(f"{SUBMIT}feedback/", body).status_code, (401, 403))
        self.assertFalse(PlayerFeedback.objects.exists())

        # The server says where she stands; what the client claims is ignored.
        elsewhere = self.make_room("The Quay")
        sent = self._send("feedback", {**body, "location": elsewhere.pk})
        self.assertEqual(sent.status_code, 201, sent.content)
        feedback = PlayerFeedback.objects.get()
        self.assertEqual(
            (feedback.reporter_account, feedback.reporter_persona), (self.player, self.face)
        )
        self.assertEqual(feedback.location_id, self.room.pk)

    def test_a_player_making_a_first_character_says_which_step_is_unclear(self) -> None:
        """No face yet (#6180): staff read the account and the step, and can pick a step."""
        newcomer = AccountFactory(username="newcomer")
        sent = self._send(
            "feedback",
            {"description": "What is a resonance?", "creation_stage": 6},
            account=newcomer,
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        self._send("feedback", {"description": "Love it."}, account=newcomer)
        no_such_step = {"description": "Hm.", "creation_stage": 4}
        self.assertEqual(self._send("feedback", no_such_step, account=newcomer).status_code, 400)

        general, on_gift = self._open("player_feedback")
        self.assertEqual(
            (on_gift["title"], on_gift["reporter_summary"]),
            ("Feedback on Gift: What is a resonance?", "Account newcomer"),
        )
        self.assertEqual(general["title"], "Feedback: Love it.")
        picked = self.api(self.wren).get(f"{SUBMIT}feedback/", {"creation_stage": 6}).json()
        (row,) = picked["results"]
        self.assertEqual(
            (row["id"], row["creation_stage"], row["reporter_persona_name"]),
            (on_gift["source_pk"], 6, None),
        )

    def test_feedback_reaches_the_inbox_and_leaves_it_when_read(self) -> None:
        self._send(
            "feedback", {"reporter_persona": self.face.pk, "description": "Love the new combat!"}
        )
        feedback = PlayerFeedback.objects.get()
        (row,) = self._open("player_feedback")
        self.assertEqual(row["source_pk"], feedback.pk)
        self.assertEqual(row["title"], "Feedback: Love the new combat!")
        self.assertEqual(
            row["reporter_summary"], f"{self.face.name} (Account {self.player.username})"
        )
        self.assertEqual(self._listed("feedback"), [feedback.pk])

        # Reading it takes it off the queue, counts for her, and stays in her history.
        read = self.api(self.wren).patch(row["detail_url"], {"status": "reviewed"}, format="json")
        self.assertEqual(read.status_code, 200, read.content)
        self.assertEqual(self._open("player_feedback"), [])
        kept = self._history(self.player)["feedback"]
        self.assertEqual([item["source_pk"] for item in kept["items"]], [feedback.pk])
        self.assertEqual((kept["total"], kept["truncated"]), (1, False))
        self.assertEqual(
            self._history(self.account_of(self.hobb))["feedback"],
            {"items": [], "total": 0, "truncated": False},
        )
        self.assertEqual(self._standing(), (1, 0))

    def test_location_picks_up_out_of_band_updates(self) -> None:
        """Another process moved her; the shared character object still says the Lantern."""
        quay = self.make_room("The Quay")
        self.assertEqual(self.ysmay.db_location, self.room)
        ObjectDB.objects.filter(pk=self.ysmay.pk).update(db_location=quay)
        self._send("feedback", {"reporter_persona": self.face.pk, "description": "Here."})
        self.assertEqual(PlayerFeedback.objects.get().location_id, quay.pk)

    def test_a_player_reports_another_by_name(self) -> None:
        body = {
            "reporter_persona": self.face.pk,
            "reported_persona_name": self.hobbs_face.name,
            "behavior_description": "Followed me between scenes.",
            "asked_to_stop": True,
            "blocked_or_muted": True,
        }
        myself = self._send("player-reports", {**body, "reported_persona_name": self.face.name})
        self.assertEqual(myself.status_code, 400)
        self.assertIn("You cannot report yourself.", myself.content.decode())
        for face, reason in (
            (self.unplayed, "Reported persona has no active player."),
            (self.unlisted, "Reported persona's character has no roster entry."),
        ):
            with self.subTest(reason=reason):
                nobody = self._send("player-reports", {**body, "reported_persona_name": face.name})
                self.assertEqual(nobody.status_code, 400)
                self.assertEqual(nobody.json(), {"non_field_errors": [reason]})
        self.assertFalse(PlayerReport.objects.exists())

        sent = self._send("player-reports", body)
        self.assertEqual(sent.status_code, 201, sent.content)
        (row,) = self._open("player_report")
        self.assertEqual(self._listed("player-reports"), [row["source_pk"]])
        detail = self.api(self.wren).get(row["detail_url"]).json()
        hobbs_player = self.account_of(self.hobb)
        self.assertEqual(detail["reporter_account_username"], self.player.username)
        self.assertEqual(detail["reported_account_username"], hobbs_player.username)
        self.assertEqual(
            (detail["reporter_persona"], detail["reported_persona"]),
            (self.face.pk, self.hobbs_face.pk),
        )
        self.assertTrue(detail["asked_to_stop"])
        self.assertTrue(detail["blocked_or_muted"])

        # Each side's history shows it from their side only.
        hers, his = self._history(self.player), self._history(hobbs_player)
        empty = {"items": [], "total": 0, "truncated": False}
        self.assertEqual(
            [item["source_pk"] for item in hers["reports_submitted"]["items"]], [row["source_pk"]]
        )
        self.assertEqual((hers["reports_submitted"]["total"], hers["reports_against"]), (1, empty))
        self.assertEqual(
            [item["source_pk"] for item in his["reports_against"]["items"]], [row["source_pk"]]
        )
        self.assertEqual((his["reports_against"]["total"], his["reports_submitted"]), (1, empty))

    def test_a_player_proposes_a_check_and_none_goes_live(self) -> None:
        as_hobb = self._propose(submitted_by_persona=self.hobbs_face.pk)
        self.assertEqual(as_hobb.status_code, 400)
        self.assertEqual(
            as_hobb.json(),
            {"submitted_by_persona": ["You are not currently playing this persona."]},
        )
        signed_out = self.api().post(
            f"{SUBMIT}check-proposals/", {**CHECK_IDEA, "submitted_by_persona": self.face.pk}
        )
        self.assertIn(signed_out.status_code, (401, 403))
        self.assertFalse(CheckProposal.objects.exists())

        sent = self._propose()
        self.assertEqual(sent.status_code, 201, sent.content)
        proposal = CheckProposal.objects.get()
        self.assertEqual(
            (proposal.submitted_by_account, proposal.proposed_name, proposal.status),
            (self.player, "Riverside Tracking", "open"),
        )
        (row,) = self._open("check_proposal")
        self.assertEqual(
            (row["source_pk"], row["title"]), (proposal.pk, "Check Proposal: Riverside Tracking")
        )
        self.assertIn(self.player.username, row["reporter_summary"])
        self.assertEqual(self._open("player_feedback"), [])
        # Staff author a check by hand; an idea for one is only ever an idea.
        self.assertFalse(CheckType.objects.filter(name="Riverside Tracking").exists())

    def test_staff_judge_an_idea_for_a_check_without_rewriting_it(self) -> None:
        for verdict, notes in (("reviewed", "Adopted."), ("dismissed", "Athletics covers it.")):
            with self.subTest(verdict=verdict):
                self._propose()
                (row,) = self._open("check_proposal")
                self.api(self.wren).patch(
                    row["detail_url"],
                    {"status": verdict, "review_notes": notes, "proposed_name": "Rewritten"},
                    format="json",
                )
                proposal = CheckProposal.objects.get(pk=row["source_pk"])
                self.assertEqual(
                    (proposal.status, proposal.review_notes, proposal.reviewer),
                    (verdict, notes, self.wren),
                )
                self.assertIsNotNone(proposal.resolved_at)
                self.assertEqual(proposal.proposed_name, "Riverside Tracking")
                self.assertEqual(self._open("check_proposal"), [])
        self.assertEqual(len(self._listed("check-proposals")), 2)


@override_settings(GITHUB_ISSUE_TOKEN="tok", GITHUB_ISSUE_REPO="o/r")
class ABugBecomesAPublicIssue(StaffContactCase):
    """Wren files Ysmay's bug where the developers read it (#1164)."""

    def setUp(self) -> None:
        super().setUp()
        sent = self._send(
            "bug-reports", {"reporter_persona": self.face.pk, "description": "The timer drifts."}
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        self.bug = BugReport.objects.get()
        self.assertEqual(self.bug.reporter_account, self.player)
        self.url = f"{SUBMIT}bug-reports/{self.bug.pk}/"

    def _file(self, url: str | None = None, body: dict | None = None) -> Response:
        payload = {"title": "Timer drifts", "body": "Edited."} if body is None else body
        return self.api(self.wren).post(f"{url or self.url}file-issue/", payload, format="json")

    @staticmethod
    def _github(status_code: int, number: int = 42) -> MagicMock:
        answer = MagicMock(status_code=status_code)
        answer.json.return_value = {"number": number, "html_url": f"https://gh/{number}"}
        return answer

    def test_it_is_filed_once_with_the_words_staff_edited(self) -> None:
        (row,) = self._open("bug_report")
        self.assertEqual(row["title"], "Bug: The timer drifts.")
        self.assertEqual(self._listed("bug-reports"), [self.bug.pk])
        draft = self.api(self.wren).get(self.url).json()["issue_draft"]
        self.assertEqual(draft["title"], f"Player bug report #{self.bug.pk}")
        self.assertIn("The timer drifts.", draft["body"])
        self.assertNotIn("The timer drifts.", draft["stub_body"])
        self.assertEqual(self._file(body={}).status_code, 400)

        with patch(GITHUB_POST, return_value=self._github(201)) as post:
            filed = self._file()
            again = self._file()
        link = {"github_issue_number": 42, "github_issue_url": "https://gh/42"}
        self.assertEqual((filed.status_code, filed.json()), (201, link))
        self.assertEqual((again.status_code, again.json()), (200, link))
        # Filing twice would open a second public issue, so the one post is the outcome.
        self.assertEqual(post.call_count, 1)
        self.assertEqual(
            self.api(self.wren).get(self.url).json()["github_issue_url"], link["github_issue_url"]
        )

    def test_a_refusal_is_explained_and_can_be_retried(self) -> None:
        with patch(GITHUB_POST, return_value=self._github(422)):
            rejected = self._file()
        self.assertEqual(rejected.status_code, 502)
        self.assertEqual(rejected.json()["detail"], "GitHub rejected the issue (HTTP 422).")
        with override_settings(GITHUB_ISSUE_TOKEN=""):
            unset = self._file()
        self.assertEqual(unset.status_code, 502)
        self.assertEqual(
            unset.json()["detail"], "GitHub issue filing is not configured on this server."
        )
        with patch(GITHUB_POST, side_effect=requests.ConnectionError("no route to host")):
            unreached = self._file()
        self.assertEqual(unreached.status_code, 502)
        self.assertEqual(
            unreached.json()["detail"],
            "Could not reach GitHub to file the issue. Please try again.",
        )
        with patch(GITHUB_POST, return_value=self._github(201)):
            self.assertEqual(self._file().status_code, 201)


class APlayersPetition(StaffContactCase):
    """One emergency at a time, and a track record only staff can see (#2288)."""

    def _petition(self, **extra: object) -> Response:
        return self._send(
            "petitions", {"category": "other_emergency", "description": "Fire!", **extra}
        )

    def _act(self, petition_id: int, verb: str, **body: object) -> Response:
        return self.api(self.wren).post(
            f"{SUBMIT}petitions/{petition_id}/{verb}/", body, format="json"
        )

    def test_a_player_has_one_open_petition_at_a_time(self) -> None:
        # Three of the four kinds have to say what they are about.
        for category in ("unfair_death", "stuck_unplayable", "scene_conduct"):
            with self.subTest(category=category):
                vague = self._petition(category=category)
                self.assertEqual(vague.status_code, 400)
                self.assertEqual(
                    vague.json()["detail"],
                    "That kind of petition needs the thing it is about attached.",
                )
        self.assertEqual(self._petition(description="x" * 1001).status_code, 400)

        first = self._petition(category="unfair_death", subject_character=self.ysmay.pk)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(
            (first.json()["status"], first.json()["subject_character"]),
            ("open", self.ysmay.sheet_data.pk),
        )
        self.assertIsNone(first.json()["sender_context"])
        self.assertEqual(Petition.objects.get().account, self.player)

        second = self._petition()
        self.assertEqual(second.status_code, 400)
        self.assertEqual(
            second.json()["detail"],
            "You already have an open petition. You can only have one at a time.",
        )
        self.assertEqual(Petition.objects.count(), 1)

    def test_an_answer_closes_the_petition_for_good_and_frees_the_slot(self) -> None:
        first = self._petition().json()["id"]
        self.assertEqual(self._act(first, "resolve", status="open").status_code, 400)
        answered = self._act(first, "resolve", status="reviewed", staff_notes="Restored.").json()
        self.assertEqual(answered["status"], "reviewed")
        self.assertIsNotNone(answered["resolved_at"])
        self.assertEqual(self._standing(), (1, 0))
        self.assertEqual(self._open("petition"), [])
        twice = self._act(first, "resolve", status="dismissed")
        self.assertEqual(twice.status_code, 400)
        self.assertEqual(twice.json()["detail"], "That petition is already resolved.")
        self.assertEqual(self._standing(), (1, 0))

        again = self._petition()
        self.assertEqual((again.status_code, again.json()["status"]), (201, "open"))
        self.assertEqual(Petition.objects.filter(account=self.player).count(), 2)
        dismissed = self._act(again.json()["id"], "resolve", status="dismissed")
        self.assertEqual(dismissed.json()["status"], "dismissed")
        self.assertEqual(self._standing(), (1, 1))

    def test_staff_see_the_senders_track_record_beside_the_petition(self) -> None:
        dismissed = self._petition().json()["id"]
        self._act(dismissed, "resolve", status="dismissed")
        petition_id = self._petition().json()["id"]
        record = {
            "kudos_total": 0,
            "actioned_count": 0,
            "dismissed_count": 1,
            "is_ignored": False,
        }
        (row,) = self._open("petition")
        self.assertEqual((row["source_pk"], row["sender_context"]), (petition_id, record))
        detail = self.api(self.wren).get(row["detail_url"]).json()
        self.assertEqual(detail["sender_context"], record)

    def test_an_ignored_sender_is_left_out_until_staff_ask(self) -> None:
        petition_id = self._petition().json()["id"]
        ignored = self._act(petition_id, "ignore-sender", ignored=True).json()["sender_context"]
        self.assertTrue(ignored["is_ignored"])
        self.assertEqual(self._open("petition"), [])
        self.assertEqual(self._inbox()["category_counts"]["petition"], 0)
        revealed = self._inbox(categories="petition", include_ignored=True)
        self.assertEqual(revealed["category_counts"]["petition"], 1)
        shown = revealed["results"]
        self.assertEqual([row["source_pk"] for row in shown], [petition_id])
        self.assertTrue(shown[0]["sender_context"]["is_ignored"])
        # She still reads her petition, and nothing on it says so.
        hers = self.api(self.player).get(f"{SUBMIT}petitions/{petition_id}/").json()
        self.assertEqual((hers["status"], hers["sender_context"]), ("open", None))
        # Changing their mind brings the petition back, and the count of times stays 1.
        self._act(petition_id, "ignore-sender", ignored=False)
        self.assertEqual([row["source_pk"] for row in self._open("petition")], [petition_id])
        self.assertEqual(self.player.submitter_standing.ignored_count, 1)


@override_settings(SITE_URL="https://arx.test", STAFF_ALERT_DISCORD_WEBHOOK=WEBHOOK)
class StaffHearOnDiscord(StaffContactCase):
    """The urgent kinds reach the staff channel as a link that gives nobody away (#6242)."""

    def _petition(self) -> Response:
        return self._send("petitions", {"category": "other_emergency", "description": "Fire!"})

    def _report(self) -> Response:
        return self._send(
            "player-reports",
            {
                "reporter_persona": self.face.pk,
                "reported_persona_name": self.hobbs_face.name,
                "behavior_description": "Followed me.",
            },
        )

    def test_a_petition_and_a_report_arrive_as_a_bare_link(self) -> None:
        with patch(DISCORD_POST) as post:
            self._send("feedback", {"reporter_persona": self.face.pk, "description": "Nice."})
            petition = self._petition().json()
            self._report()
        report = PlayerReport.objects.get()
        self.assertEqual(
            [sent.kwargs["json"]["content"] for sent in post.call_args_list],
            [
                f"New emergency petition\n<https://arx.test/staff/petitions/{petition['id']}>",
                f"New player report\n<https://arx.test/staff/player-reports/{report.pk}>",
            ],
        )
        # A name in the line, such as "@everyone", cannot ping the channel.
        for sent in post.call_args_list:
            self.assertEqual(sent.kwargs["json"]["allowed_mentions"], {"parse": []})

    def test_a_report_of_hidden_people_is_one_alert(self) -> None:
        concealed = ConditionTemplateFactory(
            category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        for lurker in (self.hobb, self.make_player("Corin", room=self.room)):
            ConditionInstanceFactory(target=lurker, condition=concealed)
        with patch(DISCORD_POST) as post:
            filed = self._send(
                "player-reports/hidden-presence",
                {"reporter_persona": self.face.pk, "behavior_description": "Lurking."},
            )
        self.assertEqual(filed.json(), {"filed": 2})
        (sent,) = post.call_args_list
        self.assertEqual(
            sent.kwargs["json"]["content"],
            "New player report\n<https://arx.test/staff/player-reports>",
        )

    def test_an_ignored_sender_alerts_nobody(self) -> None:
        SubmitterStanding.objects.create(account=self.player, is_ignored=True)
        with patch(DISCORD_POST) as post:
            self.assertEqual(self._petition().status_code, 201)
        post.assert_not_called()

    def test_a_silent_discord_fails_nothing_and_its_address_is_not_logged(self) -> None:
        unreachable = requests.ConnectionError(f"no route to {WEBHOOK}")
        with (
            patch(DISCORD_POST, side_effect=unreachable),
            self.assertLogs("world.staff_inbox.alerts", "ERROR") as logs,
        ):
            self.assertEqual(self._petition().status_code, 201)
        self.assertNotIn(WEBHOOK, "".join(logs.output))

    def test_a_refusal_from_discord_fails_nothing_and_is_logged(self) -> None:
        refused = requests.Response()
        refused.status_code, refused.url = 404, WEBHOOK
        with (
            patch(DISCORD_POST, return_value=refused),
            self.assertLogs("world.staff_inbox.alerts", "ERROR") as logs,
        ):
            self.assertEqual(self._petition().status_code, 201)
        self.assertEqual(
            [record.getMessage() for record in logs.records],
            ["Discord refused a staff alert (HTTP 404)"],
        )


class AnErrorReachesStaff(StaffContactCase):
    """Something breaks behind Ysmay's action; she is told, and staff get one report."""

    @staticmethod
    def _boom() -> None:
        msg = "nope"
        raise RuntimeError(msg)

    def test_repeats_are_counted_on_one_report(self) -> None:
        self.assertEqual(run_safely("lantern.light", lambda: 42, actor=self.ysmay), 42)
        self.assertFalse(SystemErrorReport.objects.exists())

        self.watch(self.ysmay)
        for _ in range(3):
            self.assertIsNone(run_safely("lantern.light", self._boom, actor=self.ysmay))
        # The fourth has nobody behind it: it is counted, and she hears nothing more.
        self.assertIsNone(run_safely("lantern.light", self._boom))
        self.assertEqual(self.mailbox(self.ysmay).lines, [SOMETHING_BROKE] * 3)

        (row,) = self._open("system_error")
        self.assertEqual(row["title"], "Error: RuntimeError in lantern.light")
        self.assertEqual(row["reporter_summary"], "System · seen ×4")
        self.assertEqual(self._open("bug_report"), [])
        detail = self.api(self.wren).get(row["detail_url"]).json()
        self.assertEqual((detail["exception_type"], detail["message"]), ("RuntimeError", "nope"))
        self.assertIn("RuntimeError: nope", detail["traceback"])

    def test_staff_close_a_report_and_cannot_rewrite_one(self) -> None:
        for _ in range(3):
            run_safely("lantern.light", self._boom)
        (row,) = self._open("system_error")
        detail = self.api(self.wren).get(row["detail_url"]).json()
        self.assertEqual(
            (detail["exception_type"], detail["occurrence_count"]), ("RuntimeError", 3)
        )
        self.assertIn("Traceback", detail["traceback"])
        # An error nobody caused names nobody.
        self.assertIsNone(detail["actor_persona_name"])

        self.api(self.wren).patch(
            row["detail_url"],
            {"status": "reviewed", "exception_type": "Tampered", "occurrence_count": 999},
            format="json",
        )
        closed = self.api(self.wren).get(row["detail_url"]).json()
        self.assertEqual(closed["status"], "reviewed")
        self.assertEqual(
            (closed["exception_type"], closed["occurrence_count"]), ("RuntimeError", 3)
        )
        self.assertEqual(self._open("system_error"), [])

        # Only the game writes one.
        forged = {"label": "x", "exception_type": "y", "traceback": "z"}
        self.assertEqual(self._send("system-errors", forged, account=self.wren).status_code, 405)
        self.assertEqual(self._listed("system-errors"), [row["source_pk"]])


class StaffWorkThroughTheInbox(StaffContactCase):
    """One thing of every kind is waiting, sent in the order of ``SENT``.

    A pending roster application is left out: the inbox answers 500 while one waits
    (listed as a bug in the pull request for #5697).
    """

    SENT = (
        "player_feedback",
        "bug_report",
        "player_report",
        "catalog_suggestion",
        "gm_application",
        "system_error",
        "check_proposal",
        "petition",
    )

    def _fill(self) -> None:
        said = {"reporter_persona": self.face.pk, "description": "Look at this."}
        self._send("feedback", said)
        self._send("bug-reports", said)
        self._send(
            "player-reports",
            {
                "reporter_persona": self.face.pk,
                "reported_persona_name": self.hobbs_face.name,
                "behavior_description": "Followed me.",
            },
        )
        self.suggestion = CatalogSuggestionFactory()
        self.gm_application = GMApplicationFactory(account=self.player)
        run_safely("weekly.sweep", lambda: {}["gone"])
        self._propose()
        self._send("petitions", {"category": "other_emergency", "description": "Fire!"})
        CatalogSuggestionFactory(status="dismissed")

    def test_everything_open_is_there_newest_first(self) -> None:
        self._fill()
        inbox = self._inbox()
        self.assertEqual(inbox["count"], 8)
        self.assertEqual([row["source_type"] for row in inbox["results"]], [*reversed(self.SENT)])
        by_type = {row["source_type"]: row for row in inbox["results"]}
        self.assertEqual(by_type["gm_application"]["source_pk"], self.gm_application.pk)
        self.assertEqual(by_type["catalog_suggestion"]["source_pk"], self.suggestion.pk)
        self.assertIn(
            self.suggestion.submitted_by.username,
            by_type["catalog_suggestion"]["reporter_summary"],
        )

        history = self._history(self.player)
        for kind, source_type in (
            ("bug_reports", "bug_report"),
            ("gm_applications", "gm_application"),
        ):
            with self.subTest(history=kind):
                self.assertEqual(
                    [item["source_pk"] for item in history[kind]["items"]],
                    [by_type[source_type]["source_pk"]],
                )
                self.assertEqual(history[kind]["total"], 1)

    def test_one_kind_is_read_on_its_own(self) -> None:
        self._fill()
        # Each category's filter shows how many of its kind wait, whichever is chosen.
        waiting = {**dict.fromkeys(self.SENT, 1), "character_application": 0}
        self.assertEqual(self._inbox()["category_counts"], waiting)
        for category in self.SENT:
            with self.subTest(category=category):
                chosen = self._inbox(categories=category)
                self.assertEqual([r["source_type"] for r in chosen["results"]], [category])
                self.assertEqual((chosen["count"], chosen["category_counts"]), (1, waiting))
        unknown = self.api(self.wren).get(INBOX, {"categories": "not_a_real_category"})
        self.assertEqual(unknown.status_code, 400)

    def test_the_inbox_is_read_a_page_at_a_time(self) -> None:
        empty = self._inbox()
        self.assertEqual((empty["count"], empty["results"]), (0, []))

        self._fill()
        rows = self._inbox()["results"]
        first = self._inbox(page_size=3)
        self.assertEqual(
            (first["count"], first["num_pages"], first["page_size"], first["current_page"]),
            (8, 3, 3, 1),
        )
        self.assertEqual(first["results"], rows[:3])
        self.assertIsNone(first["previous"])
        second = self.api(self.wren).get(first["next"]).json()
        self.assertEqual((second["current_page"], second["results"]), (2, rows[3:6]))
        # Past the end is the last page, not an error.
        last = self._inbox(page_size=3, page=999)
        self.assertEqual((last["current_page"], last["next"]), (3, None))
        self.assertEqual(last["results"], rows[6:])
