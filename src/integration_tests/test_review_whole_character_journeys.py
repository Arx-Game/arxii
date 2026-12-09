"""Journeys: Review shows the whole character before it is submitted (#5203).

Wren's draft holds two cards. Before she submits, `GET .../drafts/<id>/review/` gives her
the same sections the waiting sheet reads (her name, both cards, her Path), built from the
draft, and another account is told it does not exist. A freshly made draft with nothing
chosen still answers. Her held cards carry the most ranks each card can take, so Review
can leave out "Rank 1" on a card that has one rank. Restarting a submitted character
withdraws its application before the draft goes: before #5203 the delete left the
application in the staff queue with no draft behind it.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import ApplicationStatus, OfferArrival, OfferChapter
from world.character_creation.factories import DistinctionOfferFactory
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionFactory


def _review_url(draft_id: int) -> str:
    return f"/api/character-creation/drafts/{draft_id}/review/"


def _draft_url(draft_id: int) -> str:
    return f"/api/character-creation/drafts/{draft_id}/"


class ReviewingTheWholeCharacter(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory(username="wren_review")
        self._setup_finalization_base(self, prefix="Review", height_min=700, height_max=800)
        self.single = DistinctionFactory(name="Keen Eyes", cost_per_rank=0, max_rank=1)
        self.ranked = DistinctionFactory(name="Old Debts", cost_per_rank=0, max_rank=3)
        self.offers = {
            card: DistinctionOfferFactory(
                distinction=card,
                chapter=OfferChapter.PERSONALITY,
                arrives_as=OfferArrival.CHOICE,
            )
            for card in (self.single, self.ranked)
        }
        self.draft = self._create_base_draft(first_name="Wren")
        self.player = self.api(self.account)
        taken = self.player.put(
            f"/api/distinctions/drafts/{self.draft.pk}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": self.single.pk, "rank": 1, "offer_id": self.offers[self.single].pk},
                    {"id": self.ranked.pk, "rank": 2, "offer_id": self.offers[self.ranked].pk},
                ]
            },
            format="json",
        )
        self.assertEqual(taken.status_code, 200, taken.content)

    def _submit(self) -> DraftApplication:
        response = self.player.post(f"/api/character-creation/drafts/{self.draft.pk}/submit/")
        self.assertEqual(response.status_code, 201, response.content)
        return DraftApplication.objects.get(draft=self.draft)

    def test_the_owner_reads_the_whole_character_before_submitting(self) -> None:
        response = self.player.get(_review_url(self.draft.pk))
        self.assertEqual(response.status_code, 200, response.content)
        sheet = response.json()
        self.assertTrue(sheet["identity"]["name"].startswith("Wren"))
        self.assertEqual([row["name"] for row in sheet["distinctions"]], ["Keen Eyes", "Old Debts"])
        self.assertEqual(sheet["path"]["name"], self.draft.selected_path.name)
        self.assertEqual(sheet["can_edit"], False)

    def test_another_account_is_told_there_is_no_such_draft(self) -> None:
        stranger = self.api(AccountFactory(username="stranger_review"))
        self.assertEqual(stranger.get(_review_url(self.draft.pk)).status_code, 404)

    def test_a_new_draft_with_nothing_chosen_still_answers(self) -> None:
        newcomer = AccountFactory(username="newcomer_review")
        fresh = CharacterDraft.objects.create(account=newcomer)
        response = self.api(newcomer).get(_review_url(fresh.pk))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["distinctions"], [])

    def test_held_cards_carry_the_most_ranks_they_can_take(self) -> None:
        response = self.player.get(f"/api/distinctions/drafts/{self.draft.pk}/distinctions/")
        self.assertEqual(response.status_code, 200, response.content)
        by_name = {row["distinction_name"]: row for row in response.json()}
        self.assertEqual(by_name["Keen Eyes"]["max_rank"], 1)
        self.assertEqual(by_name["Old Debts"]["max_rank"], 3)
        self.assertEqual(by_name["Old Debts"]["rank"], 2)

    @tag("regression")
    def test_restarting_a_submitted_character_withdraws_its_application(self) -> None:
        """Regression for #5203: restarting after submitting left the application in the
        staff queue, still Submitted, with no draft behind it."""
        application = self._submit()
        response = self.player.delete(_draft_url(self.draft.pk))
        self.assertEqual(response.status_code, 204, response.content)
        application.refresh_from_db()
        self.assertEqual(application.status, ApplicationStatus.WITHDRAWN)
        self.assertIsNotNone(application.expires_at)

    def test_restarting_an_unsubmitted_character_leaves_no_application(self) -> None:
        response = self.player.delete(_draft_url(self.draft.pk))
        self.assertEqual(response.status_code, 204, response.content)
        self.assertFalse(DraftApplication.objects.filter(player_account=self.account).exists())
