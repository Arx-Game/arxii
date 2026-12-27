"""Journeys for the Being Service builder: what a being favors, asks for and bargains with.

Ombrin favors one resonance and the facet Silk. It has a pledge type of 20 favor over two game
weeks, closed by its small rite and offering its bargain at the close; the pledge asks for a
weathervane pin. The bargain is owed 8 favor each two weeks. Its great rite is a ceremony, which
closes no pledge and asks for nothing (#4333, #4341, #4530).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.test import tag
from django.urls import reverse
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.builder_pages import BuilderPageCase, ReviewedPageRules, StaffPage
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
)
from world.distinctions.factories import DistinctionEffectFactory
from world.items.factories import ItemTemplateFactory
from world.items.market.models import CraftingServiceOffer
from world.magic.factories import FacetFactory
from world.magic.models import Facet
from world.mechanics.constants import FAVOR_INVOCATION_CATEGORY_NAME
from world.mechanics.models import ModifierTarget
from world.pacts.constants import CharacterPactCommitmentKind
from world.pacts.factories import (
    CharacterPactFactory,
    PactOfferCommitmentFactory,
    PactOfferFactory,
    PactPeriodDetailsFactory,
    make_pact_condition,
)
from world.pacts.models import CharacterPact, PactOffer, PactOfferCommitment
from world.scenes.factories import PersonaFactory
from world.worship.constants import BeingResonanceTier, RiteTier
from world.worship.factories import (
    BeingFacetFactory,
    BeingResonanceFactory,
    MiracleFactory,
    PledgeFactory,
    RequestedItemFactory,
    RiteKindFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
    designate_chosen_distinction,
)
from world.worship.models import BeingFacet, BeingResonance, Pledge, RequestedItem

if TYPE_CHECKING:
    from django.db.models import QuerySet


class BeingServiceBuilder(ReviewedPageRules, BuilderPageCase):
    tables = (BeingResonance, BeingFacet, Pledge, RequestedItem, PactOffer, PactOfferCommitment)

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # The Chosen of a being earn its favor faster, by the designated distinction's effect.
        designate_chosen_distinction()
        ombrin = WorshippedBeingFactory(name="Ombrin", domains="Thresholds")
        favored = BeingResonanceFactory(being=ombrin, tier=BeingResonanceTier.FAVORED)
        silk = BeingFacetFactory(
            being=ombrin,
            facet__name="Silk",
            invocation_ease_points=2,
            earning_bonus_percent=1,
        ).facet
        small = WorshipRiteFactory(
            being=ombrin, kind=RiteKindFactory(tier=RiteTier.DEVOTIONAL), name="Small rite"
        )
        great = WorshipRiteFactory(
            being=ombrin, kind=RiteKindFactory(tier=RiteTier.PERILOUS), name="Great rite"
        )
        bargain = PactOfferFactory(
            being=ombrin,
            name="Ombrin's bargain",
            closing_text="The door shuts.",
            onlooker_line="A door shuts somewhere.",
        )
        owed = PactOfferCommitmentFactory(offer=bargain, amount=8, notes="Kept at thresholds")
        pledge = PledgeFactory(
            being=ombrin,
            name="Keep the threshold",
            favor_target=20,
            span_weeks=2,
            closing_rite=small,
            pact_offer=bargain,
        )
        RequestedItemFactory(
            pledge=pledge,
            item_template=ItemTemplateFactory(name="weathervane pin", value=2),
            quantity=2,
            hint="Roofs lose them.",
        )
        cls.ombrin_pk, cls.silk_pk, cls.owed_pk = ombrin.pk, silk.pk, owed.pk
        cls.small_pk, cls.great_pk = small.pk, great.pk
        cls.bargain_pk, cls.pledge_pk = bargain.pk, pledge.pk
        cls.favored_pk, cls.wolf_pk = favored.pk, FacetFactory(name="Wolf").pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_being_service", args=[self.ombrin_pk])
        self.review_url = reverse("admin_being_service_review", args=[self.ombrin_pk])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill("facets-0", invocation_ease_points=3)

    def reviewed_rows(self) -> list[QuerySet]:
        return [Pledge.objects.all(), PactOffer.objects.all()]

    def ask(self, page: StaffPage, **values: object) -> StaffPage:
        """Add a requested item: by default the pledge asks for one cheap template."""
        cheap = ItemTemplateFactory(name="wick trimmer", value=1)
        asked = {"target": f"pledge:{self.pledge_pk}", "item_template": cheap.pk, **values}
        return page.add_row("requests", quantity=1, points=3, hint="Ask a chandler.", **asked)

    @tag("regression")
    def test_a_faded_condition_is_not_counted_as_active(self) -> None:
        """Regression for a condition worn down to nothing that the table still counted."""
        self.open(self.url)
        target = ModifierTarget.objects.get(
            category__name=FAVOR_INVOCATION_CATEGORY_NAME, target_being=self.ombrin_pk
        )
        effect = ConditionModifierEffectFactory(modifier_target=target)
        ConditionInstanceFactory(condition=effect.condition)
        ConditionInstanceFactory(condition=effect.condition, resolved_at=timezone.now())

        self.assertIn("1 active now", self.open(self.url).text)

    def test_one_save_writes_what_the_being_favors_asks_for_and_offers(self) -> None:
        page = self.edited_page()
        page.fill(
            page.row_of("resonances", "id", self.favored_pk), tier=BeingResonanceTier.ASSOCIATED
        )
        page.add_row(
            "facets", facet=self.wolf_pk, invocation_ease_points=1, earning_bonus_percent=4
        )
        page.fill("pledges-0", favor_target=24)
        page.add_row(
            "pledges",
            name="Hold the lamp",
            favor_target=10,
            span_weeks=1,
            closing_rite=self.small_pk,
            pact_offer=self.bargain_pk,
        )
        page.add_row(
            "pact_offers",
            name="A second bargain",
            offer_text="Stay at the door.",
            period_weeks=1,
            condition=make_pact_condition().pk,
            severity_per_miss=10,
        )
        page.add_row(
            "pact_commitments",
            offer=self.bargain_pk,
            kind=CharacterPactCommitmentKind.CUSTOM,
            amount=0,
            notes="Never lock a door.",
        )
        page.fill("requests-0", DELETE="on")
        self.ask(page)
        self.ask(page, target=f"rite:{self.small_pk}", item_template="", facet=self.wolf_pk)

        saved = self.save(page, save_continue="Save and continue editing")

        self.assertIn("Saved and credited to you.", saved.text)
        self.assertEqual(
            BeingResonance.objects.get(pk=self.favored_pk).tier, BeingResonanceTier.ASSOCIATED
        )
        facets = BeingFacet.objects.filter(being=self.ombrin_pk).values_list(
            "facet__name", "invocation_ease_points", "earning_bonus_percent"
        )
        self.assertEqual(set(facets), {("Silk", 3, 1), ("Wolf", 1, 4)})
        pledges = Pledge.objects.values_list("name", "favor_target", "pact_offer", "written_by")
        self.assertEqual(
            set(pledges),
            {
                ("Keep the threshold", 24, self.bargain_pk, self.writer.pk),
                ("Hold the lamp", 10, self.bargain_pk, self.writer.pk),
            },
        )
        second = PactOffer.objects.get(name="A second bargain")
        self.assertEqual((second.offer_text, second.written_by), ("Stay at the door.", self.writer))
        owed = PactOfferCommitment.objects.filter(offer=self.bargain_pk)
        self.assertEqual(
            set(owed.values_list("kind", "amount", "notes")),
            {
                (CharacterPactCommitmentKind.FAVOR_EARNED, 8, "Kept at thresholds"),
                (CharacterPactCommitmentKind.CUSTOM, 0, "Never lock a door."),
            },
        )
        asked = RequestedItem.objects.values_list(
            "pledge", "rite", "item_template__name", "facet__name", "quantity", "points", "hint"
        )
        self.assertEqual(
            set(asked),
            {
                (self.pledge_pk, None, "wick trimmer", None, 1, 3, "Ask a chandler."),
                (None, self.small_pk, None, "Wolf", 1, 3, "Ask a chandler."),
            },
        )

        self.save(saved.fill(saved.row_of("facets", "facet", self.silk_pk), DELETE="on"))
        self.assertEqual(list(facets.all()), [("Wolf", 1, 4)])

    def test_save_returns_to_the_beings_own_page(self) -> None:
        response = self.submit(self.edited_page(), save="Save")

        self.assertRedirects(
            response,
            reverse("admin:arxii_worshippedbeing_change", args=[self.ombrin_pk]),
            fetch_redirect_response=False,
        )

    def test_what_the_rules_refuse_is_not_saved(self) -> None:
        self.assertNotIn("Rite: Great rite", self.open(self.url).text)
        mirror = ItemTemplateFactory(name="gilt mirror", value=400)
        ceremony = self.open(self.url).fill("pledges-0", closing_rite=self.great_pk)
        exactly_one = "Ask for exactly one of an item template or a facet."
        for page, told in (
            (
                self.open(self.url).fill("facets-0", invocation_ease_points=-1),
                "Ensure this value is greater than or equal to 0.",
            ),
            (ceremony, "That choice is not one of the available choices."),
            (self.ask(self.open(self.url), item_template=mirror.pk), "Requests must be cheap"),
            (self.ask(self.open(self.url), facet=self.wolf_pk), exactly_one),
            (self.ask(self.open(self.url), item_template=""), exactly_one),
        ):
            with self.subTest(told=told):
                self.assert_refused(page, told)

    def test_a_signed_pact_keeps_its_offer_and_its_graded_commitment(self) -> None:
        """A pact points at its offer, and each graded period at the commitment it was graded
        against. The weekly grading reads the offer through the pact it already has loaded."""
        bargain = PactOffer.objects.get(pk=self.bargain_pk)
        signed = CharacterPactFactory(offer=bargain)
        PactPeriodDetailsFactory(
            pact=signed, commitment=PactOfferCommitment.objects.get(pk=self.owed_pk)
        )
        pact = CharacterPact.objects.get(pk=signed.pk)
        self.assertEqual(pact.offer.severity_per_miss, 10)
        nameless = self.open(self.url).fill("pact_offers-0", name="", severity_per_miss=3)
        unowed = self.open(self.url).fill("pact_commitments-0", amount=3, DELETE="on")
        unoffered = self.open(self.url).fill("pact_offers-0", severity_per_miss=3, DELETE="on")

        for page, told in (
            (nameless, "This field is required."),
            (unowed, "holders have periods graded against it"),
            (unoffered, "Cannot delete Ombrin's bargain: characters have signed it."),
        ):
            with self.subTest(told=told):
                self.assert_refused(page, told)
                self.assertEqual(
                    (pact.offer.name, pact.offer.severity_per_miss), ("Ombrin's bargain", 10)
                )

    def test_the_page_shows_what_each_choice_means_in_play(self) -> None:
        self.open(self.url)
        # Opening the page makes the being's own two favor targets, for effects to point at.
        invoking = ModifierTarget.objects.get(
            category__name=FAVOR_INVOCATION_CATEGORY_NAME, target_being=self.ombrin_pk
        )
        DistinctionEffectFactory(target=invoking, value_per_rank=15, distinction__name="Devout")
        CraftingServiceOffer.objects.create(
            crafter_persona=PersonaFactory(name="Corwen"),
            recipe_kind="facet_attach",
            shop_room=RoomProfileFactory(),
            fee=10,
        )
        ItemTemplateFactory().inherent_facets.add(Facet.objects.get(pk=self.silk_pk))
        MiracleFactory(being_id=self.ombrin_pk)

        page = self.open(self.url)
        self.assertIn("admin/css/widgets.css", page.html)
        shown = page.text

        for line in (
            "100% of amount",
            "1 template carry it",
            "Stages: Sworn · Strained · Soured · Breached",
            # 20 favor at a cap of 8 a week takes a stranger three weeks.
            "At the weekly deed cap, from deeds alone: stranger 3 weeks · +50% favor earning "
            "modifier 2 weeks · Chosen 2 weeks",
            "Distinction effect: Devout",
            "15 points per rank",
            "Your patron favor earning",
            "Distinction effect: Chosen",
            "Silk : facet commission offers from Corwen",
            # A worn Silk piece eases 2 points and adds 1% for each of its own points.
            "A worn Silk piece with 4 points eases 8 and adds 4%",
            "with 8 points (the cap) eases 16 and adds 8%",
            "Cap for all meaning ease on one invocation: 40",
            "Commitments: 8 favor per 2 game weeks",
            # Two weeks of deeds bring at most 16, and 8 is half of that.
            "How demanding is 8 per 2 weeks",
            "Deeds alone: at most 16 per period (cap 8 a week).",
            "Stage spacing (10) matches severity per missed period (10).",
            "OK: 50% is between the warning lines at 25% (4 favor) and 67% (about 11 favor).",
            "Pledge: Keep the threshold, at its close",
            "Every pledge type has an active closing rite.",
            "nothing supplies it yet",
            "Warn: Ombrin has miracles but no intervention answers: a roll below Success gives "
            "nothing.",
        ):
            self.assertIn(line, shown)

        easy = self.save(
            self.open(self.url).fill("pact_commitments-0", amount=2),
            save_continue="Save and continue editing",
        )
        self.assertIn("Warn: 12% is below the warning lines", easy.text)
