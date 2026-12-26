"""Journeys for the Upbringing Builder: one page writes a whole route into a Beginning (#3660).

Born to a Household asks three questions: which house kept her (pick a group, House Orisant,
with the answer Livery at table, which bundles the Quiet Debt distinction), where she grew up
(write an answer), and which steward she remembers (name a person, shown only after Livery at
table). It is claimed by definers up to a duchy, named from the Caretaker Household template,
and closes the distinction Highborn. Every field holds something other than its default, so a
save that drops one shows.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from unittest.mock import patch

from django.db import DatabaseError
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from integration_tests.builder_pages import BuilderPageCase, ReviewedPageRules, StaffPage, page_text
from world.character_creation.constants import (
    AnchorSource,
    ConnectionKind,
    FamilyPath,
    LifeStage,
    OfferArrival,
    OfferChapter,
    Parentage,
    QuestionKind,
)
from world.character_creation.factories import (
    DistinctionOfferFactory,
    GroupPromptFactory,
    OriginTemplateFactory,
    OriginTemplateSlotChoiceFactory,
    OriginTemplateSlotFactory,
)
from world.character_creation.models import (
    DistinctionOffer,
    OriginTemplate,
    OriginTemplateSlot,
    OriginTemplateSlotChoice,
)
from world.distinctions.factories import DistinctionFactory
from world.roster.factories import FamilyFactory, FamilyKindFactory
from world.societies.factories import OrganizationFactory
from world.societies.houses.factories import HouseTemplateFactory

if TYPE_CHECKING:
    from django.db.models import QuerySet

ADOPTIVE_NEEDS_A_FAMILY = (
    "Adoptive parents needs an established family or the player's own, and no no-family path."
)


class UpbringingBuilder(ReviewedPageRules, BuilderPageCase):
    tables = (
        OriginTemplate,
        OriginTemplateSlot,
        OriginTemplateSlotChoice,
        DistinctionOffer,
        OriginTemplate.claimable_kinds.through,
        OriginTemplate.family_templates.through,
        OriginTemplate.closed_distinctions.through,
        OriginTemplateSlot.anchor_orgs.through,
        OriginTemplateSlot.shown_for_choices.through,
    )

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        landed = FamilyKindFactory(name="Landed")
        route = OriginTemplateFactory(
            name="Born to a Household",
            frame_narrative="She stood through dinners.",
            cg_point_cost=3,
            allows_claim_family=True,
            allows_name_family=True,
            allows_no_family=True,
            parentage_note="They kept a careful house.",
            max_claim_tier="duchy",
            sort_order=4,
            family_templates=[HouseTemplateFactory(name="Caretaker Household")],
        )
        route.claimable_kinds.add(landed)
        route.closed_distinctions.add(DistinctionFactory(name="Highborn"))
        house = GroupPromptFactory(
            template=route,
            name="House",
            prompt="Which house kept you",
            example="The Orisants",
            sort_order=0,
            is_required=False,
            exclude_covert=False,
            connection_kind=ConnectionKind.SERVED,
            life_stage=LifeStage.YOUTH,
        )
        house.anchor_orgs.add(OrganizationFactory(name="House Orisant"))
        livery = OriginTemplateSlotChoiceFactory(
            slot=house,
            name="Livery at table",
            description="She stood through the dinners.",
            cg_point_cost=5,
            cost_per_influence=1,
            reputation_seed=100,
            family_standing=60,
            sort_order=2,
        )
        DistinctionOfferFactory(
            distinction=DistinctionFactory(name="Quiet Debt"),
            chapter=OfferChapter.LINEAGE,
            arrives_as=OfferArrival.BUNDLED,
            origin_choice=livery,
            sort_order=3,
        )
        OriginTemplateSlotFactory(
            template=route,
            name="Home",
            prompt="Where did you grow up",
            sort_order=1,
            kind=QuestionKind.TEXT,
            applies_to=FamilyPath.CLAIMED,
        )
        steward = OriginTemplateSlotFactory(
            template=route,
            name="Steward",
            prompt="Which steward do you remember",
            sort_order=2,
            kind=QuestionKind.PERSON,
            same_anchor_as=house,
            follow_up_to=house,
        )
        steward.shown_for_choices.add(livery)
        cls.route_pk, cls.house_pk, cls.livery_pk = route.pk, house.pk, livery.pk
        cls.landed_pk = landed.pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_upbringing_builder", args=[self.route_pk])
        self.review_url = reverse("admin_upbringing_builder_review", args=[self.route_pk])
        #: The formset rows of the livery answer and its offers.
        self.livery = f"a{self.house_pk}-0"
        self.offers = f"o{self.livery_pk}"

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill(self.livery, cg_point_cost=8)

    def reviewed_rows(self) -> list[QuerySet]:
        return [model.objects.all() for model in self.tables[:4]]

    def checks(self) -> str:
        """The rail's Checks panel as the writer reads it."""
        return self.open(self.url).text.split(" Checks ")[1].split(" Credit ")[0]

    def test_one_save_writes_the_whole_route_and_credits_every_row(self) -> None:
        broke = DistinctionFactory(name="Somehow Always Broke")
        spoiled = DistinctionFactory(name="Spoiled")
        page = self.open(self.url)
        self.assertIn("Matches 1 group today: House Orisant", page.text)
        self.assertIn("About the group from Question 1", page.text)
        page.fill(max_claim_tier="kingdom", closed_distinctions=[spoiled.pk])
        page.fill("q-1", prompt="Where was home")
        page.fill(self.livery, cg_point_cost=8, family_standing=70)
        page.add_row(f"a{self.house_pk}", name="Cold shoulder", cg_point_cost=2)
        page.add_row(self.offers, distinction=broke.pk, arrives_as=OfferArrival.CHOICE)

        saved = self.save(page)

        self.assertIn("Saved and credited to you.", saved.text)
        self.assertEqual(saved.fields["max_claim_tier"], ["kingdom"])
        self.assertEqual(saved.fields["closed_distinctions"], [str(spoiled.pk)])
        self.assertEqual(saved.fields["q-1-prompt"], ["Where was home"])
        livery = saved.row_of(f"a{self.house_pk}", "name", "Livery at table")
        self.assertEqual(saved.fields[f"{livery}-cg_point_cost"], ["8"])
        self.assertEqual(saved.fields[f"{livery}-family_standing"], ["70"])
        cold = saved.row_of(f"a{self.house_pk}", "name", "Cold shoulder")
        self.assertEqual(saved.fields[f"{cold}-cg_point_cost"], ["2"])
        self.assertIn("Answers written 2", saved.text)
        self.assertIn("Distinctions used 2", saved.text)
        self.assertIn("Written by Builder Writer", saved.text)
        # An answer's own offer always belongs to the lineage chapter (#3675).
        offer = DistinctionOffer.objects.get(distinction=broke)
        self.assertEqual(
            (offer.chapter, offer.origin_choice_id, offer.arrives_as),
            (OfferChapter.LINEAGE, self.livery_pk, OfferArrival.CHOICE),
        )
        for rows in self.reviewed_rows():
            writers = set(rows.values_list("written_by", flat=True))
            self.assertEqual(writers, {self.writer.pk}, rows.model.__name__)

    def test_the_name_path_opens_with_the_family_template_just_picked(self) -> None:
        """Reported from production: the name path could never be opened (#3673)."""
        route = OriginTemplate.objects.get(pk=self.route_pk)
        route.allows_name_family = False
        route.save()
        route.family_templates.clear()
        charter = HouseTemplateFactory(name="Charter Household")

        saved = self.save(
            self.open(self.url).fill(allows_name_family="on", family_templates=[charter.pk])
        )

        self.assertEqual(saved.fields["family_templates"], [str(charter.pk)])
        self.assertIn("The name path offers a Family Template.", saved.text)

    def test_a_route_with_no_known_parents_offers_no_family_and_says_so_in_its_note(self) -> None:
        note = "The Tree leaves no mother and no father."
        page = self.open(self.url).fill(
            allows_claim_family=None,
            allows_name_family=None,
            parentage=Parentage.UNKNOWN,
            parentage_note=note,
        )

        saved = self.save(page)

        self.assertEqual(saved.fields["parentage"], [Parentage.UNKNOWN])
        self.assertEqual(saved.fields["parentage_note"], [note])

    def test_adoptive_parents_beside_the_no_family_path_are_refused(self) -> None:
        page = self.open(self.url).fill(parentage=Parentage.ADOPTIVE)

        self.assert_refused(page, ADOPTIVE_NEEDS_A_FAMILY)

    def test_the_name_path_with_no_family_template_is_refused(self) -> None:
        page = self.open(self.url).fill(family_templates=[])

        self.assert_refused(page, "Offer at least one Family Template when naming is allowed.")

    def test_an_answer_never_carries_a_distinction(self) -> None:
        """Carried is for an opener that is not itself a choice; an answer is one (#3675)."""
        page = self.open(self.url)
        self.assertNotIn("Carried by its opener", page.html)
        page.add_row(
            self.offers, distinction=DistinctionFactory().pk, arrives_as=OfferArrival.CARRIED
        )

        self.assert_refused(page, "carried is not one of the available choices.")

    def test_an_answer_offers_one_distinction_once(self) -> None:
        twice = DistinctionFactory(name="Somehow Always Broke")
        page = self.open(self.url)
        page.add_row(self.offers, distinction=twice.pk, arrives_as=OfferArrival.CHOICE)
        page.add_row(self.offers, distinction=twice.pk, arrives_as=OfferArrival.BUNDLED)

        self.assert_refused(page, "'Somehow Always Broke' is already offered by this answer.")

    def test_deleting_an_answer_takes_its_just_edited_offer_with_it(self) -> None:
        """The edited offer used to be saved again after its answer was gone (#3675)."""
        page = self.open(self.url)
        page.fill(self.livery, DELETE="on").fill(f"{self.offers}-0", sort_order=5)

        saved = self.save(page)

        self.assertIn("Answers written 0", saved.text)
        self.assertIn("Distinctions used 0", saved.text)
        self.assertFalse(DistinctionOffer.objects.exists())

    def test_the_groups_box_searches_the_real_organizations(self) -> None:
        """The box asks for the field the page built it from; it once named one that errors on
        every search (#3670)."""
        page = self.open(self.url)
        box = page.html.split('name="q-0-anchor_orgs"')[1].split(">")[0]
        asked = {
            key: box.split(f'data-{key.replace("_", "-")}="')[1].split('"')[0]
            for key in ("app_label", "model_name", "field_name")
        }

        found = self.client.get(reverse("admin:autocomplete"), {**asked, "term": "Orisant"})

        self.assertEqual(found.status_code, 200)
        self.assertEqual(len(found.json()["results"]), 1)
        self.assertIn("House Orisant", found.json()["results"][0]["text"])

    def test_the_rail_counts_what_a_player_can_be_offered(self) -> None:
        """Counts and costs read only what is active: a retired answer is never offered."""
        retired = OriginTemplateSlotChoiceFactory(
            slot_id=self.house_pk, name="Old promise", cg_point_cost=50, is_active=False
        )
        DistinctionOfferFactory(
            distinction=DistinctionFactory(name="Retired Claim", is_active=False),
            chapter=OfferChapter.LINEAGE,
            arrives_as=OfferArrival.BUNDLED,
            origin_choice=retired,
        )
        house = OriginTemplateSlot.objects.get(pk=self.house_pk)
        house.is_required = True
        house.save()

        rail = self.open(self.url).text

        for line in (
            "Questions 3",
            "Groups asked about 1",
            "People the player names 1",
            "Answers written 1",
            "Distinctions used 1",
            "Closed by this route 1",
            "Cheapest complete answer 5 points",
            "Dearest 5 points",
        ):
            self.assertIn(line, rail)
        self.assertNotIn("Retired Claim", self.checks())

    def test_the_rail_warns_of_what_a_player_would_trip_over(self) -> None:
        house = OriginTemplateSlot.objects.get(pk=self.house_pk)
        route = house.template
        OriginTemplateSlotFactory(
            template=route,
            name="No source",
            kind=QuestionKind.GROUP,
            anchor_source="",
            sort_order=8,
        )
        branchy = OriginTemplateSlotFactory(template=route, name="Branchy", sort_order=9)
        branchy.shown_for_choices.add(self.livery_pk)
        contradicted = DistinctionFactory(name="Generational Talent")
        route.closed_distinctions.add(contradicted)
        faded = DistinctionFactory(name="Faded Claim", is_active=False)
        for distinction in (contradicted, faded):
            DistinctionOfferFactory(
                distinction=distinction,
                chapter=OfferChapter.LINEAGE,
                arrives_as=OfferArrival.BUNDLED,
                origin_choice_id=self.livery_pk,
            )

        checks = self.checks()

        for warning in (
            "Warn: 'No source' is a group question with no group source set.",
            "Warn: 'Branchy' only shows for certain answers but has no follow-up target set.",
            "Warn: 'Livery at table' grants 'Faded Claim', which is inactive.",
            "Warn: 'Generational Talent' is both closed by this route and offered by one of its "
            "answers.",
        ):
            self.assertIn(warning, checks)
        self.assertIn("OK: 'House' has a group source.", checks)
        # A question that only follows another says which one it branches off.
        OriginTemplateSlotFactory(template=route, name="After", follow_up_to=house, sort_order=10)
        self.assertIn("Branches off Question 1", self.open(self.url).text)

    def test_the_own_family_group_warns_only_of_families_this_route_can_claim(self) -> None:
        """A claimable family with no house leaves the question nothing to resolve to."""
        OriginTemplateSlotFactory(
            template_id=self.route_pk,
            name="Own family",
            kind=QuestionKind.GROUP,
            anchor_source=AnchorSource.OWN_FAMILY,
            sort_order=9,
        )
        warning = "some claimable families have no house"
        FamilyFactory(is_playable=True, kind=FamilyKindFactory(name="Not offered here"))
        self.assertNotIn(warning, self.checks())

        landless = FamilyFactory(is_playable=True, kind_id=self.landed_pk)
        self.assertIn(warning, self.checks())

        OrganizationFactory(name="Its House", family=landless)
        self.assertNotIn(warning, self.checks())

    def test_a_failed_count_of_open_places_costs_one_line_and_not_the_page(self) -> None:
        with patch(
            "web.admin.upbringing_builder.live.reachable_vacancies",
            side_effect=DatabaseError("boom"),
        ):
            page = self.open(self.url)

        self.assertIn("Open places today unavailable", page.text)
        self.assertEqual(page.fields["name"], ["Born to a Household"])

    def test_the_bare_builder_address_leads_to_the_builders_panel(self) -> None:
        """It used to be a 404 (#4037)."""
        response = self.client.get("/admin/_upbringing_builder/")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(reverse("admin_authoring")))

    def test_the_change_page_says_what_kind_each_question_is(self) -> None:
        """The kind is shown there and edited only in the builder (#4037)."""
        change = reverse("admin:arxii_origintemplate_change", args=[self.route_pk])

        html = self.client.get(change).content.decode()

        shown = re.findall(r'<td class="field-kind">\s*<p>([^<]*)</p>', html)
        kinds = (QuestionKind.GROUP, QuestionKind.TEXT, QuestionKind.PERSON)
        # The last is the blank row Django adds, which shows no chosen kind.
        self.assertEqual(shown[:3], [str(kind.label) for kind in kinds])

    def test_the_preview_asks_the_questions_as_a_player_meets_them(self) -> None:
        response = self.client.get(
            reverse("admin_upbringing_builder_preview", args=[self.route_pk])
        )

        preview = page_text(response.content.decode())
        self.assertIn("Which house kept you The Orisants House Orisant", preview)
        self.assertIn("Livery at table 5 pts She stood through the dinners.", preview)
        self.assertIn("Where did you grow up Write-in answer", preview)
