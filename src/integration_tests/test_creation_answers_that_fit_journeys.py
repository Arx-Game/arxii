"""Journeys: a character that waits for review stays as it was sent (#5773).

Wren's player makes a character on the web and the warden reviews it. A character that
staff are reading does not change under them.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import AdminJourneyCase
from world.character_creation.constants import Stage
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionFactory
from world.forms.factories import FormTraitOptionFactory
from world.gm.factories import GMTableFactory

CREATION = "/api/character-creation"


class CreationAnswersCase(FinalizationTestMixin, AdminJourneyCase):
    """A finished draft of Wren's, and the warden signed in to the admin."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self._setup_finalization_base(self, prefix="Fit", height_min=700, height_max=800)
        self.account = AccountFactory(username="wrens_player")
        self.wren = self.api(self.account)
        self.warden = AccountFactory(username="fit_warden", is_staff=True)
        self.staff = self.api(self.warden)

    # -- what Wren's player and staff do ---------------------------------------

    def _new_draft(self, template=None, **draft_data) -> CharacterDraft:
        draft = self._create_base_draft(first_name="Wren", **draft_data)
        if template is not None:
            draft.selected_origin_template = template
            draft.draft_data.pop("tarot_card_name", None)
            draft.save()
        return draft

    def _url(self, draft: CharacterDraft) -> str:
        return f"{CREATION}/drafts/{draft.pk}/"

    def _patch(self, draft: CharacterDraft, body: dict) -> dict:
        response = self.wren.patch(self._url(draft), body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _submit(self, draft: CharacterDraft) -> int:
        response = self.wren.post(f"{self._url(draft)}submit/", {}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def _staff_step(self, application_id: int, step: str, body: dict | None = None):
        return self.staff.post(
            f"{CREATION}/applications/{application_id}/{step}/", body or {}, format="json"
        )

    def _claim_for_review(self, application_id: int) -> None:
        response = self._staff_step(application_id, "claim")
        self.assertEqual(response.status_code, 200, response.content)


class ACharacterStaffAreReading(CreationAnswersCase):
    """Between the submission and the answer, the player reads and staff decide."""

    @tag("regression")
    def test_it_does_not_change_until_it_is_taken_back(self) -> None:
        """Regression for #5773. Staff could approve something they had not read."""
        card = DistinctionFactory(name="Fit Card")
        table = GMTableFactory(gm__account=self.account)
        draft = self._new_draft()
        application = self._submit(draft)
        cards = f"/api/distinctions/drafts/{draft.pk}/distinctions/"
        for step, words in (
            ("submitted", "Un-submit it on the Review page to edit it."),
            ("in_review", "you can't change it until they answer."),
        ):
            if step == "in_review":
                self._claim_for_review(application)
            self.assertEqual(DraftApplication.objects.get(pk=application).status, step)
            before = CharacterDraft.objects.filter(pk=draft.pk).values().get()
            for method, url, body in (
                ("patch", self._url(draft), {"draft_data": {"first_name": "Mallory"}}),
                ("patch", self._url(draft), {"current_stage": 1, "age": 30}),
                ("post", f"{self._url(draft)}select-tradition/", {"tradition_id": None}),
                ("post", f"{self._url(draft)}load-default-life/", {}),
                ("post", f"{self._url(draft)}clear-life/", {}),
                ("post", f"{self._url(draft)}house-claim/", {}),
                (
                    "post",
                    f"{self._url(draft)}finalize-gm/",
                    {"target_table": table.pk, "story_title": "Around the queue"},
                ),
                ("post", f"{CREATION}/draft-markings/", {"name": "a brand"}),
                ("post", f"{CREATION}/draft-striking-features/", {}),
                ("post", f"{CREATION}/draft-colorings/", {}),
                ("post", cards, {"distinction_id": card.pk}),
                ("put", f"{cards}sync/", {"distinctions": []}),
            ):
                with self.subTest(step=step, url=url, body=body):
                    refused = getattr(self.wren, method)(url, body, format="json")
                    self.assertEqual(refused.status_code, 403, refused.content)
                    self.assertIn(words, refused.json()["detail"])
            self.assertEqual(CharacterDraft.objects.filter(pk=draft.pk).values().get(), before)

    @tag("regression")
    def test_the_player_turns_the_pages_and_nothing_else_moves(self) -> None:
        """Regression for #5773. A turn of the page repairs nothing while staff read."""
        draft = self._new_draft()
        application = self._submit(draft)
        draft = CharacterDraft.objects.get(pk=draft.pk)
        # A color the species does not offer: the player's own save drops it.
        color = FormTraitOptionFactory(trait__name="fit_hair_color")
        draft.draft_data["form_traits"] = {color.trait.name: color.pk}
        draft.save()
        held = dict(draft.draft_data)
        body = self._patch(draft, {"current_stage": int(Stage.LINEAGE)})
        self.assertEqual(body["current_stage"], int(Stage.LINEAGE))
        self.assertEqual(CharacterDraft.objects.get(pk=draft.pk).draft_data, held)

        taken_back = self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
        self.assertEqual(taken_back.status_code, 200, taken_back.content)
        body = self._patch(draft, {"draft_data": {"first_name": "Wrena"}})
        self.assertEqual(body["draft_data"]["first_name"], "Wrena")
        self.assertEqual(body["draft_data"]["form_traits"], {})
        again = self.wren.post(f"{self._url(draft)}resubmit/", {}, format="json")
        self.assertEqual(again.status_code, 200, again.content)
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "submitted")


class WhatIsToldAndSaved(CreationAnswersCase):
    """What the player is told of an unfinished character."""

    def test_submitting_again_is_refused_while_the_draft_names_the_unfinished_stage(self) -> None:
        """The page reads the stage it names from this answer (#5773)."""
        draft = self._new_draft()
        application = self._submit(draft)
        self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
        body = self._patch(draft, {"draft_data": {"selected_technique_ids": []}})
        unfinished = [stage for stage, done in body["stage_completion"].items() if not done]
        self.assertEqual(unfinished, [str(int(Stage.GIFT)), str(int(Stage.REVIEW))])
        refused = self.wren.post(f"{self._url(draft)}resubmit/", {}, format="json")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "revisions_requested")

    def test_an_answer_that_comes_too_late_is_refused_with_its_reason(self) -> None:
        """The Review page and the staff page print the ``detail`` of these answers (#5773)."""
        draft = self._new_draft()
        application = self._submit(draft)
        self._claim_for_review(application)
        late = self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
        self.assertEqual(late.status_code, 400, late.content)
        self.assertEqual(
            late.json()["detail"],
            "Can only un-submit applications that are in Submitted status.",
        )
        gone = self.wren.post(f"{self._url(draft)}withdraw/", {}, format="json")
        self.assertEqual(gone.status_code, 200, gone.content)
        refused = self._staff_step(application, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json()["detail"],
            "Can only approve applications that are in In Review status.",
        )
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "withdrawn")
