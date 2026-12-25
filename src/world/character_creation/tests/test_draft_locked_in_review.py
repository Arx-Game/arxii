"""A submitted draft is read-only for its player until staff send it back (#5034)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import ApplicationStatus
from world.character_creation.factories import CharacterDraftFactory, DraftApplicationFactory
from world.character_creation.models import CharacterDraft, DraftMarking

LOCKED = (ApplicationStatus.SUBMITTED, ApplicationStatus.IN_REVIEW)
MARKING = {"body_region": "torso", "kind": "tattoo", "name": "a coiled serpent"}


class DraftLockedInReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory(username="locked_in_review")

    def setUp(self):
        self.draft = CharacterDraftFactory(account=self.account, draft_data={"first_name": "Vex"})
        self.marking = DraftMarking.objects.create(
            draft=self.draft, body_region="face", kind="scar", name="a duelist's scar"
        )
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"
        self.markings_url = "/api/character-creation/draft-markings/"
        self.cards_url = f"/api/distinctions/drafts/{self.draft.pk}/distinctions/"
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _submit(self, status):
        self.application = DraftApplicationFactory(draft=self.draft, status=status)

    def _writes(self):
        """Every request that changes a draft, as (name, method, url, body)."""
        creation = "/api/character-creation/"
        marking_url = f"{self.markings_url}{self.marking.pk}/"
        return [
            ("patch", "patch", self.url, {"draft_data": {"first_name": "Mallory"}}),
            ("put", "put", self.url, {"draft_data": {"first_name": "Mallory"}}),
            ("tradition", "post", f"{self.url}select-tradition/", {"tradition_id": None}),
            ("load life", "post", f"{self.url}load-default-life/", {}),
            ("clear life", "post", f"{self.url}clear-life/", {}),
            ("house claim", "post", f"{self.url}house-claim/", {}),
            ("add marking", "post", self.markings_url, MARKING),
            ("change marking", "patch", marking_url, {"name": "a brand"}),
            ("remove marking", "delete", marking_url, None),
            ("striking feature", "post", f"{creation}draft-striking-features/", {}),
            ("coloring", "post", f"{creation}draft-colorings/", {}),
            ("add card", "post", self.cards_url, {"distinction_id": 1}),
            ("remove card", "delete", f"{self.cards_url}1/", None),
            ("swap cards", "post", f"{self.cards_url}swap/", {}),
            ("sync cards", "put", f"{self.cards_url}sync/", {"distinctions": []}),
        ]

    @tag("regression")
    def test_a_draft_under_review_refuses_every_edit(self):
        """Regression for #5034. Staff approve what they read, so the draft cannot change
        between the submission and their answer."""
        for status in LOCKED:
            self._submit(status)
            for name, method, url, body in self._writes():
                with self.subTest(status=status, write=name):
                    response = getattr(self.client, method)(url, body, format="json")
                    self.assertEqual(response.status_code, 403, response.content)
            self.draft.refresh_from_db()
            self.assertEqual(self.draft.draft_data, {"first_name": "Vex"})
            names = list(self.draft.markings.values_list("name", flat=True))
            self.assertEqual(names, ["a duelist's scar"])
            self.application.delete()

    def test_a_draft_not_under_review_takes_edits(self):
        """No application, one sent back for revisions, and one withdrawn."""
        for status in (None, ApplicationStatus.REVISIONS_REQUESTED, ApplicationStatus.WITHDRAWN):
            if status is not None:
                self._submit(status)
            with self.subTest(status=status):
                body = {"draft_data": {"first_name": f"Vex {status}"}}
                response = self.client.patch(self.url, body, format="json")
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["draft_data"]["first_name"], f"Vex {status}")
                response = self.client.post(self.markings_url, MARKING, format="json")
                self.assertEqual(response.status_code, 201, response.content)
                sync = self.client.put(
                    f"{self.cards_url}sync/", {"distinctions": []}, format="json"
                )
                self.assertEqual(sync.status_code, 200, sync.content)
            if status is not None:
                self.application.delete()

    def test_the_player_can_still_read_and_leave_the_queue(self):
        """The pages keep turning, and un-submitting opens the draft again."""
        self._submit(ApplicationStatus.SUBMITTED)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        turn = {"current_stage": CharacterDraft.Stage.REVIEW}
        response = self.client.patch(self.url, turn, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.patch(
            self.url, {**turn, "draft_data": {"first_name": "Mallory"}}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)
        response = self.client.post(
            f"{self.url}application/comments/", {"text": "Hello"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        response = self.client.post(f"{self.url}unsubmit/")
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.patch(
            self.url, {"draft_data": {"first_name": "Vexa"}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_the_player_can_start_again(self):
        """Deleting a submitted draft withdraws it (#5203), which is not an edit."""
        self._submit(ApplicationStatus.IN_REVIEW)
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, 204, response.content)

    def test_another_players_review_does_not_lock_this_draft(self):
        DraftApplicationFactory(status=ApplicationStatus.IN_REVIEW)
        response = self.client.patch(
            self.url, {"draft_data": {"first_name": "Vexa"}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
