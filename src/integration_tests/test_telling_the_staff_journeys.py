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
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.checks.models import CheckType
from world.gm.factories import CatalogSuggestionFactory, GMApplicationFactory
from world.player_submissions.models import (
    BugReport,
    CheckProposal,
    Petition,
    PlayerFeedback,
    PlayerReport,
    SystemErrorReport,
)
from world.player_submissions.services import PLAYER_ERROR_MESSAGE, run_safely
from world.roster.factories import RosterEntryFactory

SUBMIT = "/api/player-submissions/"
INBOX = "/api/staff-inbox/"
GITHUB_POST = "world.player_submissions.github_issues.requests.post"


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
        # A face whose character nobody plays.
        self.unplayed = RosterEntryFactory().character_sheet.primary_persona

    def _send(self, kind: str, body: dict, *, account=None) -> Response:
        return self.api(account or self.player).post(f"{SUBMIT}{kind}/", body, format="json")

    def _inbox(self, **query: object) -> dict:
        response = self.api(self.wren).get(INBOX, query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _open(self, category: str) -> list[dict]:
        return self._inbox(categories=category)["results"]

    def _history(self, account) -> dict:
        return self.api(self.wren).get(f"{INBOX}accounts/{account.pk}/history/").json()


class APlayerWritesToStaff(StaffContactCase):
    def test_feedback_reaches_the_inbox_and_leaves_it_when_read(self) -> None:
        body = {"reporter_persona": self.face.pk, "description": "Love the new combat!"}
        # Only as a face you play right now, and only signed in.
        for face in (self.hobbs_face, self.unplayed):
            refused = self._send("feedback", {**body, "reporter_persona": face.pk})
            self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn(self.api().post(f"{SUBMIT}feedback/", body).status_code, (401, 403))
        self.assertFalse(PlayerFeedback.objects.exists())

        # The server says where she stands; what the client claims is ignored.
        elsewhere = self.make_room("The Quay")
        sent = self._send("feedback", {**body, "location": elsewhere.pk})
        self.assertEqual(sent.status_code, 201, sent.content)
        feedback = PlayerFeedback.objects.get()
        self.assertEqual(feedback.reporter_account, self.player)
        self.assertEqual(feedback.location_id, self.room.pk)

        (row,) = self._open("player_feedback")
        self.assertEqual(row["source_pk"], feedback.pk)
        self.assertEqual(row["title"], "Feedback: Love the new combat!")
        self.assertEqual(
            row["reporter_summary"], f"{self.face.name} (Account {self.player.username})"
        )

        # Reading it takes it off the queue, counts for her, and stays in her history.
        read = self.api(self.wren).patch(row["detail_url"], {"status": "reviewed"}, format="json")
        self.assertEqual(read.status_code, 200, read.content)
        self.assertEqual(self._open("player_feedback"), [])
        kept = self._history(self.player)["feedback"]
        self.assertEqual([item["source_pk"] for item in kept["items"]], [feedback.pk])
        self.assertEqual((kept["total"], kept["truncated"]), (1, False))
        self.assertEqual(self._history(self.account_of(self.hobb))["feedback"]["total"], 0)
        self.assertEqual(self.player.submitter_standing.actioned_count, 1)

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
        nobody = self._send("player-reports", {**body, "reported_persona_name": self.unplayed.name})
        self.assertEqual(nobody.status_code, 400)
        self.assertIn("Reported persona has no active player.", nobody.content.decode())
        self.assertFalse(PlayerReport.objects.exists())

        sent = self._send("player-reports", body)
        self.assertEqual(sent.status_code, 201, sent.content)
        (row,) = self._open("player_report")
        detail = self.api(self.wren).get(row["detail_url"]).json()
        hobbs_player = self.account_of(self.hobb)
        self.assertEqual(detail["reporter_account_username"], self.player.username)
        self.assertEqual(detail["reported_account_username"], hobbs_player.username)
        self.assertEqual(detail["reported_persona"], self.hobbs_face.pk)
        self.assertTrue(detail["asked_to_stop"])
        self.assertTrue(detail["blocked_or_muted"])

        # Each side's history shows it from their side only.
        self.assertEqual(self._history(self.player)["reports_submitted"]["total"], 1)
        self.assertEqual(self._history(self.player)["reports_against"]["total"], 0)
        self.assertEqual(self._history(hobbs_player)["reports_against"]["total"], 1)
        self.assertEqual(self._history(hobbs_player)["reports_submitted"]["total"], 0)

    def test_an_idea_for_a_check_is_judged_by_staff_and_never_goes_live_by_itself(self) -> None:
        body = {
            "submitted_by_persona": self.face.pk,
            "proposed_name": "Riverside Tracking",
            "intent": "Following a trail along the riverbank.",
            "situation_text": "Chasing somebody through wetlands.",
        }
        as_hobb = self._send(
            "check-proposals", {**body, "submitted_by_persona": self.hobbs_face.pk}
        )
        self.assertEqual(as_hobb.status_code, 400)
        self.assertIn(self.api().post(f"{SUBMIT}check-proposals/", body).status_code, (401, 403))

        for verdict, notes in (("reviewed", "Adopted."), ("dismissed", "Athletics covers it.")):
            with self.subTest(verdict=verdict):
                sent = self._send("check-proposals", body)
                self.assertEqual(sent.status_code, 201, sent.content)
                (row,) = self._open("check_proposal")
                self.assertEqual(row["title"], "Check Proposal: Riverside Tracking")
                self.assertIn(self.player.username, row["reporter_summary"])
                # Staff answer it; they cannot rewrite what the player wrote.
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
        self.assertFalse(CheckType.objects.filter(name="Riverside Tracking").exists())
        listed = self.api(self.wren).get(f"{SUBMIT}check-proposals/").json()
        self.assertEqual(listed["count"], 2)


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
        listed = self.api(self.wren).get(f"{SUBMIT}bug-reports/").json()["results"]
        self.assertEqual([report["id"] for report in listed], [self.bug.pk])
        draft = self.api(self.wren).get(self.url).json()["issue_draft"]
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

    def test_one_open_petition_until_staff_answer(self) -> None:
        # A death petition has to say whose death.
        vague = self._petition(category="unfair_death")
        self.assertEqual(vague.status_code, 400)
        self.assertEqual(
            vague.json()["detail"],
            "That kind of petition needs the thing it is about attached.",
        )
        self.assertEqual(self._petition(description="x" * 1001).status_code, 400)

        first = self._petition(category="unfair_death", subject_character=self.ysmay.pk)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.json()["subject_character"], self.ysmay.sheet_data.pk)
        self.assertIsNone(first.json()["sender_context"])
        second = self._petition()
        self.assertEqual(second.status_code, 400)
        self.assertEqual(
            second.json()["detail"], "You already have an open petition — one at a time."
        )

        self.assertEqual(self._act(first.json()["id"], "resolve", status="open").status_code, 400)
        answered = self._act(
            first.json()["id"], "resolve", status="reviewed", staff_notes="Restored."
        )
        self.assertEqual(answered.json()["status"], "reviewed")
        self.assertIsNotNone(answered.json()["resolved_at"])
        twice = self._act(first.json()["id"], "resolve", status="dismissed")
        self.assertEqual(twice.status_code, 400)
        self.assertEqual(twice.json()["detail"], "That petition is already resolved.")

        # Her slot is free again, and staff see how the last ones went.
        third = self._petition()
        self.assertEqual(third.status_code, 201, third.content)
        self._act(third.json()["id"], "resolve", status="dismissed")
        self._petition()
        (row,) = self._open("petition")
        self.assertEqual(
            row["sender_context"],
            {"kudos_total": 0, "actioned_count": 1, "dismissed_count": 1, "is_ignored": False},
        )
        self.assertEqual(Petition.objects.filter(account=self.player).count(), 3)

    def test_an_ignored_sender_is_left_out_until_staff_ask(self) -> None:
        petition_id = self._petition().json()["id"]
        ignored = self._act(petition_id, "ignore-sender", ignored=True).json()["sender_context"]
        self.assertTrue(ignored["is_ignored"])
        self.assertEqual(self._open("petition"), [])
        shown = self._inbox(categories="petition", include_ignored=True)["results"]
        self.assertEqual([row["source_pk"] for row in shown], [petition_id])
        self.assertTrue(shown[0]["sender_context"]["is_ignored"])
        # She still reads her petition, and nothing on it says so.
        hers = self.api(self.player).get(f"{SUBMIT}petitions/{petition_id}/").json()
        self.assertEqual((hers["status"], hers["sender_context"]), ("open", None))
        # Changing their mind brings the petition back, and the count of times stays 1.
        self._act(petition_id, "ignore-sender", ignored=False)
        self.assertEqual([row["source_pk"] for row in self._open("petition")], [petition_id])
        self.assertEqual(self.player.submitter_standing.ignored_count, 1)


class AnErrorReachesStaff(StaffContactCase):
    """Something breaks behind Ysmay's action; she is told, and staff get one report."""

    @staticmethod
    def _boom() -> None:
        msg = "nope"
        raise RuntimeError(msg)

    def test_repeats_are_counted_on_one_report_staff_can_close(self) -> None:
        self.assertEqual(run_safely("lantern.light", lambda: 42, actor=self.ysmay), 42)
        self.assertFalse(SystemErrorReport.objects.exists())

        self.watch(self.ysmay)
        for _ in range(3):
            self.assertIsNone(run_safely("lantern.light", self._boom, actor=self.ysmay))
        self.assertIsNone(run_safely("lantern.light", self._boom))
        self.assertEqual(self.said(self.ysmay).count(PLAYER_ERROR_MESSAGE), 3)

        (row,) = self._open("system_error")
        self.assertEqual(row["title"], "Error: RuntimeError in lantern.light")
        self.assertEqual(row["reporter_summary"], "System · seen ×4")
        self.assertEqual(self._open("bug_report"), [])
        detail = self.api(self.wren).get(row["detail_url"]).json()
        self.assertEqual((detail["exception_type"], detail["message"]), ("RuntimeError", "nope"))
        self.assertIn("RuntimeError: nope", detail["traceback"])
        self.assertEqual(detail["occurrence_count"], 4)

        # Staff can close a report; they can neither rewrite one nor write their own.
        closed = self.api(self.wren).patch(
            row["detail_url"],
            {"status": "reviewed", "exception_type": "Tampered", "occurrence_count": 999},
            format="json",
        )
        self.assertEqual(
            (
                closed.json()["status"],
                closed.json()["exception_type"],
                closed.json()["occurrence_count"],
            ),
            ("reviewed", "RuntimeError", 4),
        )
        self.assertEqual(self._send("system-errors", {}, account=self.wren).status_code, 405)
        self.assertEqual(self._open("system_error"), [])

        # An error nobody caused is a report too, naming nobody.
        run_safely("weekly.sweep", lambda: {}["gone"])
        listed = self.api(self.wren).get(f"{SUBMIT}system-errors/").json()["results"]
        self.assertEqual([report["label"] for report in listed], ["weekly.sweep", "lantern.light"])
        unprompted = self.api(self.wren).get(f"{SUBMIT}system-errors/{listed[0]['id']}/").json()
        self.assertIsNone(unprompted["actor_persona_name"])


class StaffWorkThroughTheInbox(StaffContactCase):
    def test_everything_open_is_there_newest_first_a_page_at_a_time(self) -> None:
        self.assertEqual((self._inbox()["count"], self._inbox()["results"]), (0, []))

        self._send("feedback", {"reporter_persona": self.face.pk, "description": "One."})
        self._send("bug-reports", {"reporter_persona": self.face.pk, "description": "Two."})
        suggestion = CatalogSuggestionFactory()
        gm_application = GMApplicationFactory(account=self.player)
        self._send("petitions", {"category": "other_emergency", "description": "Five."})
        CatalogSuggestionFactory(status="dismissed")

        whole = self._inbox()
        self.assertEqual(
            [row["source_type"] for row in whole["results"]],
            ["petition", "gm_application", "catalog_suggestion", "bug_report", "player_feedback"],
        )
        by_type = {row["source_type"]: row for row in whole["results"]}
        self.assertEqual(by_type["gm_application"]["source_pk"], gm_application.pk)
        self.assertEqual(by_type["catalog_suggestion"]["source_pk"], suggestion.pk)
        self.assertIn(
            suggestion.submitted_by.username, by_type["catalog_suggestion"]["reporter_summary"]
        )
        self.assertEqual(self._history(self.player)["gm_applications"]["total"], 1)
        self.assertEqual(self._history(self.player)["bug_reports"]["total"], 1)

        first = self._inbox(page_size=2)
        self.assertEqual((first["count"], first["num_pages"]), (5, 3))
        self.assertEqual(first["results"], whole["results"][:2])
        self.assertIsNone(first["previous"])
        second = self.api(self.wren).get(first["next"]).json()
        self.assertEqual((second["current_page"], second["results"]), (2, whole["results"][2:4]))
        # Past the end is the last page, not an error.
        last = self._inbox(page_size=2, page=999)
        self.assertEqual((last["current_page"], last["next"]), (3, None))

        for category in by_type:
            with self.subTest(category=category):
                self.assertEqual([r["source_type"] for r in self._open(category)], [category])
        unknown = self.api(self.wren).get(INBOX, {"categories": "not_a_real_category"})
        self.assertEqual(unknown.status_code, 400)
