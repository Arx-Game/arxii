"""Journeys for the Distinction Builder: a card, what it does, and where it is offered (#3675).

Tradition Training is an Arcane card of two ranks that cannot be held with Unbound. It gives
one starting technique pick a rank and blunts Intoxication. It is offered twice: in the
personality grid, shown at rest to the Household beginning as part of its suggested life, and
as the schooling line Trained for years. Every field holds something other than its default,
so a save that drops one shows (#5241: three fields the page never drew were cleared by it).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from integration_tests.builder_pages import BuilderPageCase, ReviewedPageRules, StaffPage
from web.admin.distinction_builder.forms import DistinctionForm
from world.character_creation.constants import FinalTouchesPrompt, OfferArrival, OfferChapter
from world.character_creation.factories import (
    AppearanceSectionFactory,
    BeginningsFactory,
    DistinctionOfferFactory,
    EnemyReasonFactory,
    LifeBeatFactory,
    OfferFirstLookFactory,
    OriginTemplateFactory,
    OriginTemplateSlotChoiceFactory,
    OriginTemplateSlotFactory,
    SchoolingLineFactory,
)
from world.character_creation.models import DistinctionOffer, OfferFirstLook
from world.distinctions.factories import (
    DistinctionCategoryFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
    DistinctionTagFactory,
)
from world.distinctions.models import Distinction, DistinctionEffect
from world.mechanics.factories import ModifierTargetFactory

if TYPE_CHECKING:
    from django.db.models import QuerySet


class DistinctionBuilder(ReviewedPageRules, BuilderPageCase):
    tables = (
        Distinction,
        DistinctionEffect,
        DistinctionOffer,
        OfferFirstLook,
        Distinction.tags.through,
        Distinction.mutually_exclusive_with.through,
    )

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        card = DistinctionFactory(
            name="Tradition Training",
            slug="years-under-a-tradition",
            category=DistinctionCategoryFactory(name="Arcane"),
            cost_per_rank=1,
            max_rank=2,
            description="Years spent under a tradition's tutelage.",
            parent_distinction=DistinctionFactory(name="Schooled"),
            allow_other=True,
            is_automatic=True,
            requires_slot_filled=True,
            secret_by_default=True,
            default_secret_level=2,
            final_touches_prompt=FinalTouchesPrompt.values[0],
            asks_figure_name=True,
        )
        card.tags.add(DistinctionTagFactory(name="Learned"))
        card.mutually_exclusive_with.add(DistinctionFactory(name="Unbound"))
        DistinctionEffectFactory(
            distinction=card,
            target=ModifierTargetFactory(name="Starting technique picks"),
            value_per_rank=1,
        )
        DistinctionEffectFactory(
            distinction=card,
            target=ModifierTargetFactory(name="Intoxication"),
            value_per_rank=None,
            grants_immunity_to_negative=True,
        )
        personality = DistinctionOfferFactory(
            distinction=card,
            chapter=OfferChapter.PERSONALITY,
            arrives_as=OfferArrival.CHOICE,
            name="Trained",
            player_line="She learned it properly.",
            sort_order=3,
        )
        OfferFirstLookFactory(
            offer=personality,
            beginning=BeginningsFactory(name="The Household"),
            preselected=True,
        )
        schooling = SchoolingLineFactory(
            rank=2, name="Trained for years", player_line="Trained since youth.", grants=card
        )
        DistinctionOfferFactory(
            distinction=card,
            chapter=OfferChapter.TRADITION_STEP,
            arrives_as=OfferArrival.CHOICE,
            schooling_line=schooling,
            name=schooling.name,
            player_line=schooling.player_line,
            sort_order=3,
        )
        answer = OriginTemplateSlotChoiceFactory(
            slot=OriginTemplateSlotFactory(
                template=OriginTemplateFactory(name="Raised in the hold"),
                name="Who taught you",
                sort_order=0,
            ),
            name="The hold's arms-master",
        )
        cls.card_pk, cls.answer_pk = card.pk, answer.pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_distinction_builder", args=[self.card_pk])
        self.review_url = reverse("admin_distinction_builder_review", args=[self.card_pk])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill("effects-0", value_per_rank=2)

    def reviewed_rows(self) -> list[QuerySet]:
        card = Distinction.objects.filter(pk=self.card_pk)
        return [card, DistinctionEffect.objects.all(), DistinctionOffer.objects.all()]

    def offer_row(self, page: StaffPage, chapter: str) -> str:
        return page.row_of("offers", "chapter", chapter)

    def test_one_save_writes_the_card_its_effects_and_its_offers_and_credits_them(self) -> None:
        menace = ModifierTargetFactory(name="Menace")
        rival = DistinctionFactory(name="Never Taught")
        page = self.open(self.url)
        page.fill(description="Drilled for years.", mutually_exclusive_with=[rival.pk])
        page.fill("effects-0", value_per_rank=2).fill("effects-1", DELETE="on")
        page.fill("effects-2", target=menace.pk, value_per_rank=-5)
        page.add_row(
            "offers",
            chapter=OfferChapter.LINEAGE,
            arrives_as=OfferArrival.CHOICE,
            origin_choice=self.answer_pk,
            player_line="Drilled by the arms-master.",
        )

        saved = self.save(page)

        self.assertIn("Saved and credited to you.", saved.text)
        self.assertIn("Written by Builder Writer", saved.text)
        self.assertEqual(saved.fields["description"], ["Drilled for years."])
        self.assertEqual(saved.fields["mutually_exclusive_with"], [str(rival.pk)])
        effects = DistinctionEffect.objects.filter(distinction=self.card_pk)
        self.assertEqual(
            set(effects.values_list("target__name", "value_per_rank", "written_by")),
            {
                ("Starting technique picks", 2, self.writer.pk),
                ("Menace", -5, self.writer.pk),
            },
        )
        lineage = self.offer_row(saved, OfferChapter.LINEAGE)
        self.assertEqual(saved.fields[f"{lineage}-origin_choice"], [str(self.answer_pk)])
        self.assertEqual(saved.fields[f"{lineage}-player_line"], ["Drilled by the arms-master."])
        offer = DistinctionOffer.objects.get(chapter=OfferChapter.LINEAGE)
        self.assertEqual(offer.written_by, self.writer)

    def test_every_field_the_card_saves_is_on_the_page(self) -> None:
        """A text field left off the page keeps its stored value, so a save cannot show the loss."""
        page = self.open(self.url)

        drawn = [name for name in DistinctionForm.base_fields if f'name="{name}"' in page.html]

        self.assertEqual(drawn, list(DistinctionForm.base_fields))
        self.assertIn("admin/css/widgets.css", page.html)

    def test_a_new_card_takes_its_slug_from_its_name(self) -> None:
        """The slug box is folded away; required and empty there, Save did nothing (#5241)."""
        page = self.open(reverse("admin_distinction_builder_new"))
        category = Distinction.objects.get(pk=self.card_pk).category
        page.fill(name="Fresh And Slugless", category=category.pk)
        slug_box = page.html.split('name="slug"')[1].split(">")[0]
        self.assertNotIn("required", slug_box)

        second = BeginningsFactory(name="Another Household")
        page.add_row("offers", chapter=OfferChapter.PERSONALITY, first_look=[second.pk])

        saved = self.save(page)

        offer = DistinctionOffer.objects.get(distinction__name="Fresh And Slugless")
        self.assertEqual(offer.set_openers, [])
        self.assertEqual(list(offer.first_look.all()), [second])
        self.assertEqual(saved.fields["name"], ["Fresh And Slugless"])
        self.assertEqual(saved.fields["slug"], ["fresh-and-slugless"])

    def test_pins_and_deleted_offers_leave_the_suggested_life_alone(self) -> None:
        """A pin that stays keeps its suggested-life mark (#4865); one that goes is deleted."""
        second = BeginningsFactory(name="Another Household")
        page = self.open(self.url)
        grid = self.offer_row(page, OfferChapter.PERSONALITY)
        first = page.fields[f"{grid}-first_look"]
        page.fill(grid, first_look=[*first, second.pk])
        page.fill(self.offer_row(page, OfferChapter.TRADITION_STEP), DELETE="on")

        saved = self.save(page)

        pins = OfferFirstLook.objects.values_list("beginning__name", "preselected")
        self.assertEqual(dict(pins), {"The Household": True, "Another Household": False})
        self.assertFalse(DistinctionOffer.objects.filter(chapter="tradition_step").exists())

        grid = self.offer_row(saved, OfferChapter.PERSONALITY)
        self.save(saved.fill(grid, first_look=[second.pk]))

        self.assertEqual(dict(pins.all()), {"Another Household": False})

    def test_the_schooling_line_words_its_own_offer(self) -> None:
        page = self.open(self.url)
        page.fill(
            self.offer_row(page, OfferChapter.TRADITION_STEP),
            name="Another name entirely",
            player_line="Other words.",
        )

        self.save(page)

        offer = DistinctionOffer.objects.get(chapter=OfferChapter.TRADITION_STEP)
        self.assertEqual(
            (offer.name, offer.player_line), ("Trained for years", "Trained since youth.")
        )

    def test_a_final_touches_line_is_unlocked_by_another_card(self) -> None:
        jailbird = DistinctionFactory(name="Jailbird")
        page = self.open(self.url).add_row(
            "offers",
            chapter=OfferChapter.FINAL_TOUCHES,
            unlocked_by=self.card_pk,
            player_line="Locks open for you.",
        )

        self.assert_refused(page, "A card does not unlock itself.")

        page = self.open(self.url).add_row(
            "offers",
            chapter=OfferChapter.FINAL_TOUCHES,
            unlocked_by=jailbird.pk,
            player_line="Locks open for you.",
        )
        saved = self.save(page)
        row = self.offer_row(saved, OfferChapter.FINAL_TOUCHES)
        self.assertEqual(saved.fields[f"{row}-unlocked_by"], [str(jailbird.pk)])

    def test_an_offer_keeps_the_beat_the_enemy_or_the_section_that_opens_it(self) -> None:
        """A page that forgets to draw one of these boxes would clear it with every save. Its
        script shows only the boxes that the map on the page names for the chapter."""
        beat, reason = LifeBeatFactory(name="Past Careers"), EnemyReasonFactory(name="A debt")
        section = AppearanceSectionFactory(name="Frame")
        page = self.open(self.url)
        shows = json.loads(page.html.split('id="opener-field-map"')[1].split(">")[1].split("<")[0])
        self.assertEqual((shows["personality"], shows["final_touches"]), ([], ["unlocked_by"]))
        for chapter, opener in (
            (OfferChapter.BACKGROUNDS, {"beat": beat.pk}),
            (OfferChapter.ENEMY, {"enemy_reason": reason.pk}),
            (OfferChapter.ENEMY, {"enemy_degree": "ruined"}),
            (OfferChapter.APPEARANCE, {"appearance_section": section.pk}),
        ):
            (box,) = opener
            self.assertIn(box, shows[chapter])
            self.assertIn(f'data-opener="{box}"', page.html)
            page.add_row("offers", chapter=chapter, arrives_as=OfferArrival.CHOICE, **opener)
        opened = {
            (OfferChapter.BACKGROUNDS, beat.pk, None, "", None),
            (OfferChapter.ENEMY, None, reason.pk, "", None),
            (OfferChapter.ENEMY, None, None, "ruined", None),
            (OfferChapter.APPEARANCE, None, None, "", section.pk),
        }

        saved = self.save(page)
        self.save(saved)

        offers = DistinctionOffer.objects.filter(chapter__in={chapter for chapter, *_ in opened})
        self.assertEqual(
            set(
                offers.values_list(
                    "chapter", "beat", "enemy_reason", "enemy_degree", "appearance_section"
                )
            ),
            opened,
        )

    def test_an_offer_nothing_opens_is_refused(self) -> None:
        page = self.open(self.url).fill(name="Refused Rename")
        page.add_row("offers", chapter=OfferChapter.APPEARANCE)

        self.assert_refused(page, "This chapter's offers need an opener.")

    def test_a_card_has_one_line_in_the_personality_grid(self) -> None:
        """The page used to answer a second line with a server error (#5381)."""
        page = self.open(self.url).add_row("offers", chapter=OfferChapter.PERSONALITY)

        self.assert_refused(page, "This card is already in the personality grid.")

    def test_the_opener_box_names_the_whole_way_to_an_upbringing_answer(self) -> None:
        found = self.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "arxii",
                "model_name": "distinctionoffer",
                "field_name": "origin_choice",
                "term": "arms-master",
            },
        )

        self.assertEqual(
            [row["text"] for row in found.json()["results"]],
            ["Raised in the hold › Q1 · Who taught you › The hold's arms-master"],
        )

    def test_the_rail_counts_the_card_and_shows_its_first_offer_in_chapter_order(self) -> None:
        page = self.open(self.url)

        for line in (
            "Effects 2",
            "Cannot be held with 1",
            "Offered in 2 chapters",
            "Held by 0 characters",
            "OK: Offered somewhere; a player can reach it.",
        ):
            self.assertIn(line, page.text)
        # Both offers sort at 3; the tradition step is declared before the personality grid.
        rows = [self.offer_row(page, chapter) for chapter in ("tradition_step", "personality")]
        places = [page.html.index(f'name="{row}-chapter"') for row in rows]
        self.assertEqual(places, sorted(places))
        preview = page.html.split('class="arx-offer-preview"')[1].split("</div>")[0]
        self.assertIn("Trained since youth.", preview)
        self.assertNotIn("She learned it properly.", preview)

    def test_the_rail_warns_of_a_card_no_player_can_reach(self) -> None:
        loose = DistinctionFactory(name="Loose End", description="PLACEHOLDER needs real prose")
        url = reverse("admin_distinction_builder", args=[loose.pk])

        unoffered = self.open(url).text

        self.assertIn("Warn: Not offered anywhere; a player can never reach it in CG.", unoffered)
        self.assertIn("Warn: Description is a placeholder", unoffered)

        DistinctionOfferFactory(
            distinction=loose, chapter=OfferChapter.APPEARANCE, appearance_section=None
        )
        self.assertIn(
            "Warn: The Appearance offer is not opened by anything; a player never sees it until it "
            "is.",
            self.open(url).text,
        )
        offer = DistinctionOffer.objects.get(distinction=loose)
        offer.appearance_section = AppearanceSectionFactory()
        offer.save()
        self.assertNotIn("is not opened by anything", self.open(url).text)
