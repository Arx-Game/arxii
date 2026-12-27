"""Journeys for the Answer builder: the vision a being sends when a pledge to it closes.

Staff write answers ahead, one coverage cell (a pledge type and an outcome tier) at a time.
Ombrin has one answer for "Keep the threshold" at Success, with a fact, a cost, a follow-up and
a line for a sacrifice of Silk, and one general answer at Critical Failure (#4333).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.builder_pages import (
    BuilderPageCase,
    ReviewedPageRules,
    StaffPage,
    page_text,
)
from web.admin.answer_builder.views import builder_url
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import ConsequenceFactory
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.factories import ClueFactory
from world.codex.factories import CodexEntryFactory
from world.magic.factories import FacetFactory
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome
from world.worship.constants import RiteTier
from world.worship.factories import (
    AnswerFactory,
    AnswerSacrificeLineFactory,
    BeingFacetFactory,
    BeingStewardFactory,
    PledgeFactory,
    RiteKindFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
)
from world.worship.models import (
    Answer,
    AnswerSacrificeLine,
    PendingAnswer,
    Pledge,
    WorshippedBeing,
)
from world.worship.pledge_services import take_pledge

if TYPE_CHECKING:
    from django.db.models import QuerySet

TIERS = {
    "Critical Failure": -2,
    "Failure": -1,
    "Partial Success": 0,
    "Success": 1,
    "Critical Success": 2,
}


class AnswerBuilder(ReviewedPageRules, BuilderPageCase):
    form_id = "answer-form"
    tables = (Answer, AnswerSacrificeLine)

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        tiers = {
            name: CheckOutcomeFactory(name=name, success_level=level)
            for name, level in TIERS.items()
        }
        ombrin = WorshippedBeingFactory(name="Ombrin")
        silk = BeingFacetFactory(being=ombrin, facet__name="Silk").facet
        small = WorshipRiteFactory(being=ombrin, kind=RiteKindFactory(tier=RiteTier.DEVOTIONAL))
        pledge = PledgeFactory(being=ombrin, name="Keep the threshold", closing_rite=small)
        fact = ClueFactory(
            name="A name under the lintel",
            target_codex_entry=CodexEntryFactory(name="The first door", is_public=False),
            resolution_mode=ClueResolution.AUTOMATIC,
        )
        mission = MissionTemplateFactory(name="The open gate")
        MissionNodeFactory(template=mission, key="entry", is_entry=True)
        errand = ClueFactory(
            name="A key left out",
            target_kind=ClueTargetKind.MISSION,
            target_codex_entry=None,
            target_mission=mission,
        )
        price = ConsequencePoolFactory(name="Ombrin's price")
        ConsequencePoolEntryFactory(
            pool=price,
            consequence=ConsequenceFactory(outcome_tier=tiers["Success"], label="A cold night"),
        )
        answer = AnswerFactory(
            being=ombrin,
            pledge=pledge,
            outcome_tier=tiers["Success"],
            delay_text="Three nights pass.",
            answer_text="The door opens.",
            fact_text="It was never locked.",
            fact_clue=fact,
            cost_text="The cold comes in.",
            cost_pool=price,
            follow_up_text="Close it behind you.",
            follow_up_clue=errand,
            onlooker_line="A hinge creaks.",
            weight=2,
            conceals_source=True,
        )
        AnswerSacrificeLineFactory(answer=answer, facet=silk, text="The silk is on the latch.")
        AnswerFactory(being=ombrin, outcome_tier=tiers["Critical Failure"])
        cls.ombrin_pk, cls.pledge_pk, cls.answer_pk = ombrin.pk, pledge.pk, answer.pk
        cls.fact_pk, cls.errand_pk = fact.pk, errand.pk
        cls.wolf_pk = FacetFactory(name="Wolf").pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = self.cell("Success", answer=str(self.answer_pk))
        self.review_url = reverse(
            "admin_answer_builder_review", args=[self.ombrin_pk, self.answer_pk]
        )
        self.delete_url = reverse(
            "admin_answer_builder_delete", args=[self.ombrin_pk, self.answer_pk]
        )

    def cell(self, tier: str, *, pledge: str = "", answer: str = "new") -> str:
        """The page at one coverage cell: a blank answer in the pledge's row by default."""
        return builder_url(
            WorshippedBeing.objects.get(pk=self.ombrin_pk),
            pledge or str(self.pledge_pk),
            CheckOutcome.objects.get(name=tier).pk,
            answer,
        )

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill("answer", answer_text="The door opens inward.")

    def reviewed_rows(self) -> list[QuerySet]:
        return [Answer.objects.filter(pk=self.answer_pk)]

    def test_an_answer_is_written_into_the_cell_that_is_open(self) -> None:
        for pledge, scope in (("", "Pledge type: Keep the threshold"), ("none", "No pledge type")):
            with self.subTest(scope=scope):
                page = self.open(self.cell("Success", pledge=pledge))
                page.fill("answer", delay_text="Snow falls.", answer_text="The door waits.")
                page.fill("answer", fact_clue=self.fact_pk, follow_up_clue=self.errand_pk, weight=3)
                page.add_row("lines", facet=self.wolf_pk, text="The wolf is at the sill.")

                saved = self.save(page, save_next_tier="Save and edit Critical Success")

                self.assertIn("Saved and credited to you.", saved.text)
                self.assertIn(f"{scope} · Critical Success · answer 1 of 1", saved.text)
                answer = Answer.objects.get(
                    pledge=self.pledge_pk if not pledge else None, answer_text="The door waits."
                )
                self.assertEqual((answer.being_id, answer.weight), (self.ombrin_pk, 3))
                self.assertEqual(answer.outcome_tier.name, "Success")
                self.assertEqual(
                    (answer.fact_clue_id, answer.follow_up_clue_id), (self.fact_pk, self.errand_pk)
                )
                self.assertEqual(answer.written_by, self.writer)
                line = answer.sacrifice_lines.get()
                self.assertEqual(
                    (line.facet_id, line.text), (self.wolf_pk, "The wolf is at the sill.")
                )

    def test_save_and_continue_stays_on_the_answer_just_written(self) -> None:
        page = self.open(self.cell("Partial Success"))
        page.fill("answer", delay_text="Snow falls.", answer_text="The door waits.")

        response = self.submit(page, save_continue="Save and continue editing")

        written = Answer.objects.get(answer_text="The door waits.")
        self.assertRedirects(
            response,
            self.cell("Partial Success", answer=str(written.pk)),
            fetch_redirect_response=False,
        )

    def test_a_tier_carries_only_the_parts_its_rules_allow(self) -> None:
        for tier, part, told in (
            (
                "Partial Success",
                {"fact_text": "It was never locked."},
                "Fact text is allowed on Success and Critical Success only.",
            ),
            (
                "Partial Success",
                {"fact_clue": self.fact_pk},
                "A fact clue is allowed on Success and Critical Success only.",
            ),
            (
                "Failure",
                {"follow_up_clue": self.errand_pk},
                "A follow-up clue is allowed on Partial Success and above",
            ),
            (
                "Success",
                {"fact_clue": self.errand_pk},
                "A fact clue must point at a Codex entry or a secret.",
            ),
        ):
            with self.subTest(told=told):
                blank = self.open(self.cell(tier)).fill("answer", delay_text="Snow falls.")
                self.assert_refused(blank.fill("answer", **part), told)
        self.assert_refused(
            self.edited_page().fill("answer", weight=0), "A weight of 0 would never be drawn"
        )

    def test_the_page_previews_the_vision_and_names_the_tiers_still_unwritten(self) -> None:
        page = self.open(self.url)
        self.assertIn("admin/css/widgets.css", page.html)
        shown = page.text

        for line in (
            # The parts in reading order, with the line for the one sacrifice Ombrin favors.
            "Three nights pass. The door opens. The silk is on the latch. It was never locked. "
            "The cold comes in. Close it behind you.",
            "Vision source concealed",
            "A clue came with it: A name under the lintel.",
            "A name under the lintel · Codex Entry · Automatic",
            "Grants the codex entry The first door, which is not public",
            "The clue's target is reachable only through clues.",
            "Assigns the mission The open gate (1 node).",
            "At this tier: A cold night.",
            "Pledge type: Keep the threshold 0 0 0 1 0",
            "No pledge type (live answers) 1 0 0 0 0",
            "answer 1 of 1",
            "No Critical Success answer. Critical Success uses Success.",
            # The pledge row has none here, and the general answer covers it.
            "No Critical Failure answer. Critical Failure uses the being's general Critical "
            "Failure answer.",
            "Steward None (staff-owned)",
        ):
            self.assertIn(line, shown)

        BeingStewardFactory(being_id=self.ombrin_pk, table__name="The Whitlow table")
        self.assertIn("Steward The Whitlow table", self.open(self.url).text)

    def test_an_answer_held_for_a_character_cannot_be_deleted_until_it_is_sent(self) -> None:
        details = take_pledge(CharacterSheetFactory(), Pledge.objects.get(pk=self.pledge_pk))
        PendingAnswer.objects.create(
            character_sheet=details.character_sheet,
            answer=Answer.objects.get(pk=self.answer_pk),
            pledge_details=details,
        )
        before = self.stored(self.tables)

        self.assertIn("This answer is held for a character", self.delete())
        self.assertEqual(self.stored(self.tables), before)

        PendingAnswer.objects.get().delete()
        self.assertIn("Answer deleted.", self.delete())
        self.assertFalse(Answer.objects.filter(pk=self.answer_pk).exists())

    def test_the_service_page_counts_the_tiers_written(self) -> None:
        for answer in Answer.objects.all():
            answer.delete()

        service = self.open(reverse("admin_being_service", args=[self.ombrin_pk]))

        self.assertIn("0 of 5 outcome tiers written", service.text)

    def delete(self) -> str:
        """Press Delete, and return what the page then says."""
        response = self.client.post(self.delete_url, self.open(self.url).fields, follow=True)
        return page_text(response.content.decode())
