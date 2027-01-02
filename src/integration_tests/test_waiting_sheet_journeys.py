"""Journeys: a player awaiting approval reads their character's sheet (#5206).

Wren submits a character holding two cards and opens the waiting sheet: her name, both
cards, and the "Submitted" mark. Another player's account is told the sheet does not
exist, and so is a player asking for a draft she never submitted. Staff open the same
sheet. Staff send it back for revisions; Wren lets one card go through the distinctions
sync and the sheet shows the one she kept. After approval, and for a withdrawn draft,
there is no waiting sheet. The expected shapes come from the spec's rulings 3, 5 and 9 and
its leak analysis (404, not 403, for anyone but the draft's account and staff).

Staff read her Path, tradition and gift before they decide, and send her back with a
comment (#5687). Wren reads the comment on her returned draft and in the email, changes
the draft and resubmits with a note, and staff read the note.
"""

from __future__ import annotations

from datetime import timedelta

from django.core import mail
from django.test import override_settings, tag
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import ApplicationStatus, OfferArrival, OfferChapter
from world.character_creation.factories import DistinctionOfferFactory
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionFactory


def _sheet_url(draft_id: int) -> str:
    return f"/api/character-creation/drafts/{draft_id}/sheet/"


class TheWaitingSheet(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory(username="wren_player")
        self.staff = AccountFactory(username="waiting_staff", is_staff=True)
        self._setup_finalization_base(self, prefix="Waiting", height_min=700, height_max=800)
        self.kept = DistinctionFactory(name="Keen Eyes", cost_per_rank=0)
        self.dropped = DistinctionFactory(name="Old Debts", cost_per_rank=0)
        self.offers = {
            card: DistinctionOfferFactory(
                distinction=card,
                chapter=OfferChapter.PERSONALITY,
                arrives_as=OfferArrival.CHOICE,
            )
            for card in (self.kept, self.dropped)
        }
        self.draft = self._create_base_draft(first_name="Wren")
        self.player = self.api(self.account)
        taken = self._sync(self.kept, self.dropped)
        self.assertEqual(taken.status_code, 200, taken.content)

    def _sync(self, *cards) -> object:
        """The Actor's Sheet's picks through the distinctions sync, as the leaf sends them."""
        return self.player.put(
            f"/api/distinctions/drafts/{self.draft.pk}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": card.pk, "rank": 1, "offer_id": self.offers[card].pk} for card in cards
                ]
            },
            format="json",
        )

    def _submit(self) -> DraftApplication:
        response = self.player.post(f"/api/character-creation/drafts/{self.draft.pk}/submit/")
        self.assertEqual(response.status_code, 201, response.content)
        return DraftApplication.objects.get(draft=self.draft)

    def _card_names(self, payload: dict) -> list[str]:
        return [row["name"] for row in payload["distinctions"]]

    def _messages(self, reader: APIClient, url: str) -> list[str]:
        """What people wrote in the application's conversation, oldest first, as ``reader``
        is served it; the status lines the game adds are left out."""
        response = reader.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return [
            row["text"] for row in response.json()["comments"] if row["comment_type"] == "message"
        ]

    def test_the_player_and_staff_read_it_while_it_waits(self) -> None:
        # Not yet submitted: there is nothing to read.
        self.assertEqual(self.player.get(_sheet_url(self.draft.pk)).status_code, 404)

        application = self._submit()
        response = self.player.get(_sheet_url(self.draft.pk))
        self.assertEqual(response.status_code, 200, response.content)
        sheet = response.json()
        self.assertTrue(sheet["identity"]["name"].startswith("Wren"))
        self.assertEqual(self._card_names(sheet), ["Keen Eyes", "Old Debts"])
        self.assertEqual(sheet["awaiting"]["status"], ApplicationStatus.SUBMITTED)
        self.assertEqual(sheet["awaiting"]["status_label"], "Submitted")
        self.assertIsNone(sheet["staff_edit"])
        self.assertFalse(sheet["can_edit"])

        stranger = self.api(AccountFactory(username="a_stranger"))
        self.assertEqual(stranger.get(_sheet_url(self.draft.pk)).status_code, 404)
        self.assertIn(self.api().get(_sheet_url(self.draft.pk)).status_code, (401, 403))

        staff = self.api(self.staff)
        response = staff.get(_sheet_url(self.draft.pk))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._card_names(response.json()), ["Keen Eyes", "Old Debts"])

        # In review, then sent back: still readable, and a revision shows at once.
        queue = "/api/character-creation/applications/"
        in_progress = f"{queue}?status__in=submitted,in_review,revisions_requested"
        self.assertEqual(staff.get(f"{queue}pending-count/").json(), {"count": 1})
        claim = staff.post(f"{queue}{application.pk}/claim/")
        self.assertEqual(claim.status_code, 200, claim.content)
        self.assertEqual(
            self.player.get(_sheet_url(self.draft.pk)).json()["awaiting"]["status"],
            ApplicationStatus.IN_REVIEW,
        )
        # A claimed application still waits on staff: it keeps the alert up and the list.
        self.assertEqual(staff.get(f"{queue}pending-count/").json(), {"count": 1})
        self.assertEqual(
            [row["id"] for row in staff.get(in_progress).json()["results"]], [application.pk]
        )
        sent_back = staff.post(
            f"{queue}{application.pk}/request-revisions/",
            {"comment": "Let one of these go."},
            format="json",
        )
        self.assertEqual(sent_back.status_code, 200, sent_back.content)
        # Sent back, it waits on the player: off the alert, still in the default list.
        self.assertEqual(staff.get(f"{queue}pending-count/").json(), {"count": 0})
        self.assertEqual(
            [row["id"] for row in staff.get(in_progress).json()["results"]], [application.pk]
        )
        removed = self._sync(self.kept)
        self.assertEqual(removed.status_code, 200, removed.content)
        response = self.player.get(_sheet_url(self.draft.pk))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json()["awaiting"]["status"], ApplicationStatus.REVISIONS_REQUESTED
        )
        self.assertEqual(self._card_names(response.json()), ["Keen Eyes"])

    @tag("regression")
    @override_settings(SITE_URL="https://arx.example")
    def test_staff_send_her_back_with_a_comment_and_she_answers_it(self) -> None:
        """Regression for #5687. The email about a returned character said that a reviewer had
        written comments and did not carry them. It named the page to open without the
        site's address."""
        application = self._submit()
        thread_url = f"/api/character-creation/drafts/{self.draft.pk}/application/"
        review_url = f"/api/character-creation/applications/{application.pk}/"
        # The Review stage reads the conversation as soon as she has submitted.
        self.assertEqual(self._messages(self.player, thread_url), [])

        staff = self.api(self.staff)
        summary = staff.get(review_url).json()["draft_summary"]
        self.assertEqual(
            (summary["path"], summary["tradition"], summary["gift"]),
            (self.path.name, self.tradition.name, self.gift.name),
        )
        self.assertEqual(staff.post(f"{review_url}claim/").status_code, 200)
        mail.outbox.clear()
        request = "Say where Wren learned to fight."
        sent_back = staff.post(
            f"{review_url}request-revisions/", {"comment": request}, format="json"
        )
        self.assertEqual(sent_back.status_code, 200, sent_back.content)

        self.assertEqual(self._messages(self.player, thread_url), [request])
        [email] = mail.outbox
        self.assertEqual(email.to, [self.account.email])
        self.assertIn(request, email.body)
        self.assertIn("https://arx.example/characters/create/application", email.body)
        # Nobody else reads it.
        stranger = self.api(AccountFactory(username="a_stranger"))
        self.assertEqual(stranger.get(thread_url).status_code, 404)
        self.assertEqual(stranger.get(review_url).status_code, 403)
        self.assertIn(self.api().get(thread_url).status_code, (401, 403))

        draft_url = f"/api/character-creation/drafts/{self.draft.pk}/"
        background = "Her aunt kept a fencing school."
        draft_data = self.player.get(draft_url).json()["draft_data"]
        changed = self.player.patch(
            draft_url, {"draft_data": {**draft_data, "background": background}}, format="json"
        )
        self.assertEqual(changed.status_code, 200, changed.content)
        note = "Added to her background."
        resubmitted = self.player.post(f"{draft_url}resubmit/", {"comment": note}, format="json")
        self.assertEqual(resubmitted.status_code, 200, resubmitted.content)

        self.assertEqual(self._messages(staff, review_url), [request, note])
        returned = staff.get(review_url).json()
        self.assertEqual(returned["status"], ApplicationStatus.SUBMITTED)
        self.assertEqual(returned["draft_summary"]["background"], background)

    @tag("regression")
    def test_an_approval_brings_her_the_reviewers_comment(self) -> None:
        """Regression for #5687. The comment was saved on a conversation the player can no
        longer open, because approval deletes the draft, and the email did not carry it."""
        application = self._submit()
        review_url = f"/api/character-creation/applications/{application.pk}/"
        staff = self.api(self.staff)
        self.assertEqual(staff.post(f"{review_url}claim/").status_code, 200)
        mail.outbox.clear()
        comment = "Ask for Magister Orrin at the gate."
        approved = staff.post(f"{review_url}approve/", {"comment": comment}, format="json")
        self.assertEqual(approved.status_code, 200, approved.content)
        [email] = mail.outbox
        self.assertEqual(email.to, [self.account.email])
        self.assertIn(comment, email.body)

    def test_an_approval_without_a_comment_says_only_that_she_is_approved(self) -> None:
        """#5687: what the approval email said before stays all it says when nobody wrote more."""
        application = self._submit()
        review_url = f"/api/character-creation/applications/{application.pk}/"
        staff = self.api(self.staff)
        self.assertEqual(staff.post(f"{review_url}claim/").status_code, 200)
        mail.outbox.clear()

        approved = staff.post(f"{review_url}approve/", {"comment": "   "}, format="json")

        self.assertEqual(approved.status_code, 200, approved.content)
        [email] = mail.outbox
        self.assertEqual(
            email.body,
            "Wren has been approved! Log in and enter the game to start playing.",
        )

    @override_settings(SITE_URL="https://arx.example")
    def test_a_denial_leaves_the_reason_on_the_page_its_email_names(self) -> None:
        application = self._submit()
        review_url = f"/api/character-creation/applications/{application.pk}/"
        staff = self.api(self.staff)
        self.assertEqual(staff.post(f"{review_url}claim/").status_code, 200)
        mail.outbox.clear()
        reason = "The Lantern already has a keeper."

        denied = staff.post(f"{review_url}deny/", {"comment": reason}, format="json")

        self.assertEqual(denied.status_code, 200, denied.content)
        thread_url = f"/api/character-creation/drafts/{self.draft.pk}/application/"
        self.assertEqual(self._messages(self.player, thread_url), [reason])
        [email] = mail.outbox
        self.assertEqual(
            email.body,
            "Your application for Wren was not approved. "
            "Read the reviewer's comments at https://arx.example/characters/create/application",
        )

    @tag("regression")
    def test_staff_approve_her_after_she_has_waited_two_months(self) -> None:
        """Regression for a submitted draft that could no longer be approved once nobody
        had touched it for 60 days."""
        application = self._submit()
        CharacterDraft.objects.filter(pk=self.draft.pk).update_with_reason(
            reason="a journey ages the draft, which save() would stamp with now",
            updated_at=timezone.now() - timedelta(days=61),
        )
        flush_cache()  # the next request reads the aged row
        review_url = f"/api/character-creation/applications/{application.pk}/"
        staff = self.api(self.staff)
        self.assertEqual(staff.post(f"{review_url}claim/").status_code, 200)

        approved = staff.post(f"{review_url}approve/")

        self.assertEqual(approved.status_code, 200, approved.content)

    def test_a_withdrawn_draft_has_no_waiting_sheet(self) -> None:
        self._submit()
        withdrawn = self.player.post(f"/api/character-creation/drafts/{self.draft.pk}/withdraw/")
        self.assertEqual(withdrawn.status_code, 200, withdrawn.content)
        self.assertEqual(self.player.get(_sheet_url(self.draft.pk)).status_code, 404)
        self.assertEqual(self.api(self.staff).get(_sheet_url(self.draft.pk)).status_code, 404)

    def test_an_approved_draft_has_no_waiting_sheet(self) -> None:
        application = self._submit()
        staff = self.api(self.staff)
        staff.post(f"/api/character-creation/applications/{application.pk}/claim/")
        approved = staff.post(f"/api/character-creation/applications/{application.pk}/approve/")
        self.assertEqual(approved.status_code, 200, approved.content)
        # The draft is gone with approval; its id answers nothing.
        self.assertEqual(self.player.get(_sheet_url(self.draft.pk)).status_code, 404)

    def test_staff_edit_her_sheet_while_they_review_it(self) -> None:
        """#6198: staff change the draft from its waiting sheet while the application is in
        review, under the finished sheet's own edit keys, and the save passes the rules a
        player's save passes. Nobody else edits, and not before the claim or after."""
        url = f"/api/character-creation/drafts/{self.draft.pk}/staff-edit/"
        application = self._submit()
        staff = self.api(self.staff)

        # Submitted and unclaimed: no Edit switch, and no edit.
        self.assertIsNone(staff.get(_sheet_url(self.draft.pk)).json()["staff_edit"])
        self.assertEqual(staff.patch(url, {"concept": "Too soon"}, format="json").status_code, 404)

        staff.post(f"/api/character-creation/applications/{application.pk}/claim/")
        stored = staff.get(_sheet_url(self.draft.pk)).json()["staff_edit"]
        self.assertEqual(stored["name"], "Wren")
        self.assertEqual(stored["true_height_inches"], self.draft.height_inches)
        # The player's own reading never carries the switch.
        self.assertIsNone(self.player.get(_sheet_url(self.draft.pk)).json()["staff_edit"])

        edited = staff.patch(
            url,
            {
                "name": "Wrenna",
                "concept": "A lamplighter who reads the dark",
                "true_height_inches": 750,
            },
            format="json",
        )
        self.assertEqual(edited.status_code, 200, edited.content)
        sheet = edited.json()
        self.assertTrue(sheet["identity"]["name"].startswith("Wrenna"))
        self.assertEqual(sheet["identity"]["concept"], "A lamplighter who reads the dark")
        self.assertEqual(
            sheet["staff_edit"]["prose"]["concept"], "A lamplighter who reads the dark"
        )
        flush_cache()
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        self.assertEqual(draft.draft_data["first_name"], "Wrenna")
        self.assertEqual(draft.draft_data["concept"], "A lamplighter who reads the dark")
        self.assertEqual(draft.height_inches, 750)

        # A height outside the draft's band is refused as a player's save is; a field a
        # draft does not hold is refused, never read as saved.
        self.assertEqual(
            staff.patch(url, {"true_height_inches": 900}, format="json").status_code, 400
        )
        self.assertEqual(
            staff.patch(url, {"vocation": "Lamplighter"}, format="json").status_code, 400
        )
        flush_cache()
        self.assertEqual(CharacterDraft.objects.get(pk=self.draft.pk).height_inches, 750)

        # The player cannot use the staff edit, and once it is sent back staff cannot either.
        self.assertEqual(
            self.player.patch(url, {"concept": "Mine"}, format="json").status_code, 404
        )
        staff.post(
            f"/api/character-creation/applications/{application.pk}/request-revisions/",
            {"comment": "Have a look at what I changed."},
            format="json",
        )
        self.assertEqual(staff.patch(url, {"concept": "Later"}, format="json").status_code, 404)
