"""Journeys: the cards follow the answers that open them.

A player saves an answer the way the creation page does (a draft PATCH, the Tradition pick,
a restart of the life), reads back the cards held and the cards offered, and then picks a
card. The page's side of the same rule is in
``frontend/src/character-creation/__tests__/cardsFollowTheAnswers.test.tsx``.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import (
    BeatSelection,
    FinalTouchesPrompt,
    LifeStage,
    OfferArrival,
    OfferChapter,
    TraditionState,
)
from world.character_creation.factories import (
    BeginningTraditionFactory,
    DistinctionOfferFactory,
    EnemyReasonFactory,
    LifeBeatFactory,
    OriginTemplateSlotChoiceFactory,
    OriginTemplateSlotFactory,
    SchoolingLineFactory,
)
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionFactory
from world.magic.factories import TraditionFactory, TraditionGiftGrantFactory
from world.species.factories import SpeciesFactory
from world.species.models import SpeciesGiftGrant


def _card(name: str, **distinction_kwargs):
    return DistinctionFactory(name=name, cost_per_rank=1, max_rank=1, **distinction_kwargs)


class CardsFollowTheAnswers(FinalizationTestMixin, JourneyCase):
    """Wren's player changes one answer at a time and picks a card after it."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory(username="cards_follow")
        self._setup_finalization_base(self, prefix="Follow", height_min=700, height_max=800)
        self.client = self.api(self.account)
        early = LifeBeatFactory(
            name="Early Upbringing",
            life_stage=LifeStage.CHILDHOOD,
            selection=BeatSelection.ONE_OF,
        )
        later = LifeBeatFactory(
            name="Influences", life_stage=LifeStage.YOUTH, selection=BeatSelection.ANY
        )
        self.early = early
        self.patient = self._beat_offer(early, "Patient")
        self.bookish = self._beat_offer(later, "Bookish")

    # -- authored content -------------------------------------------------------

    def _beat_offer(self, beat, name: str, **distinction_kwargs):
        return DistinctionOfferFactory(
            distinction=_card(name, **distinction_kwargs),
            chapter=OfferChapter.BACKGROUNDS,
            beat=beat,
            appearance_section=None,
        )

    # -- what the page sends ----------------------------------------------------

    def _url(self, draft) -> str:
        return f"/api/character-creation/drafts/{draft.pk}/"

    def _save(self, draft, body: dict) -> None:
        response = self.client.patch(self._url(draft), body, format="json")
        self.assertEqual(response.status_code, 200, response.content)

    def _pick(self, draft, *offers) -> None:
        response = self.client.put(
            f"/api/distinctions/drafts/{draft.pk}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": o.distinction_id, "rank": 1, "offer_id": o.pk} for o in offers
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)

    def _held(self, draft) -> set[str]:
        response = self.client.get(f"/api/distinctions/drafts/{draft.pk}/distinctions/")
        self.assertEqual(response.status_code, 200, response.content)
        return {entry["distinction_name"] for entry in response.json()}

    def _offered(self, draft, chapter: OfferChapter) -> set[str]:
        response = self.client.get(f"{self._url(draft)}offers/?chapter={chapter.value}")
        self.assertEqual(response.status_code, 200, response.content)
        return {offer["name"] for offer in response.json()["offers"]}

    # -- the journeys -------------------------------------------------------------

    def test_another_answer_about_the_family_offers_its_own_card(self) -> None:
        draft = self._create_base_draft()
        slot = OriginTemplateSlotFactory(template=draft.selected_origin_template, allows_text=False)
        bought = OriginTemplateSlotChoiceFactory(slot=slot, name="Bought out")
        ran = OriginTemplateSlotChoiceFactory(slot=slot, name="Ran")
        agent = DistinctionOfferFactory(
            distinction=_card("Leal Agent"), chapter=OfferChapter.LINEAGE, origin_choice=bought
        )
        broke = DistinctionOfferFactory(
            distinction=_card("Always Broke"), chapter=OfferChapter.LINEAGE, origin_choice=ran
        )
        self._save(draft, {"draft_data": {"origin_choices": {str(slot.pk): bought.pk}}})
        self.assertEqual(self._offered(draft, OfferChapter.LINEAGE), {"Leal Agent"})
        self._pick(draft, agent)

        self._save(draft, {"draft_data": {"origin_choices": {str(slot.pk): ran.pk}}})

        self.assertEqual(self._held(draft), set())
        self.assertEqual(self._offered(draft, OfferChapter.LINEAGE), {"Always Broke"})
        self._pick(draft, broke)
        self.assertEqual(self._held(draft), {"Always Broke"})

    @tag("regression")
    def test_the_drafts_family_answers_name_their_cards(self) -> None:
        """Regression for the draft sending every family answer with no card: the Lineage
        page draws an answer's cards from the draft's own copy of the questions."""
        draft = self._create_base_draft()
        slot = OriginTemplateSlotFactory(template=draft.selected_origin_template, allows_text=False)
        ran = OriginTemplateSlotChoiceFactory(slot=slot, name="Ran")
        broke = DistinctionOfferFactory(
            distinction=_card("Always Broke"), chapter=OfferChapter.LINEAGE, origin_choice=ran
        )

        response = self.client.patch(
            self._url(draft),
            {"draft_data": {"origin_choices": {str(slot.pk): ran.pk}}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        (question,) = response.json()["selected_origin_template"]["slots"]
        (answer,) = question["choices"]
        self.assertEqual([offer["offer_id"] for offer in answer["offers"]], [broke.pk])

    @tag("regression")
    def test_the_drafts_family_answers_leave_out_closed_and_innate_cards(self) -> None:
        """Regression for the draft naming, under a family answer, a card the route closes or
        the species already has, which the Lineage page then drew as offered or bundled."""
        elf = SpeciesFactory(name="Follow Elf")
        draft = self._create_base_draft()
        slot = OriginTemplateSlotFactory(template=draft.selected_origin_template, allows_text=False)
        ran = OriginTemplateSlotChoiceFactory(slot=slot, name="Ran")
        cards = {}
        for name, arrives_as in (
            ("Always Broke", OfferArrival.CHOICE),
            ("Closed Door", OfferArrival.CHOICE),
            ("Closed Debt", OfferArrival.BUNDLED),
            ("Night Eyes", OfferArrival.BUNDLED),
        ):
            cards[name] = DistinctionOfferFactory(
                distinction=_card(name),
                chapter=OfferChapter.LINEAGE,
                origin_choice=ran,
                arrives_as=arrives_as,
            )
        draft.selected_origin_template.closed_distinctions.add(
            cards["Closed Door"].distinction, cards["Closed Debt"].distinction
        )
        SpeciesGiftGrant.objects.create(
            species=elf, gift=self.gift, drawback_distinction=cards["Night Eyes"].distinction
        )
        self.beginnings.allowed_species.add(elf)
        self._save(draft, {"selected_species_id": elf.pk})

        response = self.client.patch(
            self._url(draft),
            {"draft_data": {"origin_choices": {str(slot.pk): ran.pk}}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        (question,) = response.json()["selected_origin_template"]["slots"]
        (answer,) = question["choices"]
        self.assertEqual([offer["name"] for offer in answer["offers"]], ["Always Broke"])

    def test_a_part_left_unremembered_takes_its_cards_off_the_offers(self) -> None:
        draft = self._create_base_draft()
        self._pick(draft, self.patient)

        self._save(draft, {"draft_data": {"beats": {str(self.early.pk): {"unknown": True}}}})

        self.assertEqual(self._held(draft), set())
        self.assertEqual(self._offered(draft, OfferChapter.BACKGROUNDS), {"Bookish"})
        self._pick(draft, self.bookish)
        self.assertEqual(self._held(draft), {"Bookish"})

    def test_another_tradition_lets_the_training_go_and_the_next_pick_is_saved(self) -> None:
        unbound = TraditionFactory(name="Unbound")
        BeginningTraditionFactory(
            beginning=self.beginnings, tradition=unbound, state=TraditionState.SELF_TAUGHT
        )
        TraditionGiftGrantFactory(tradition=unbound, gift=self.gift)
        training = _card("Tradition Training")
        stance = DistinctionOfferFactory(
            distinction=training,
            chapter=OfferChapter.TRADITION_STEP,
            schooling_line=SchoolingLineFactory(rank=1, grants=training),
        )
        draft = self._create_base_draft()
        self._pick(draft, stance)

        response = self.client.post(
            f"{self._url(draft)}select-tradition/", {"tradition_id": unbound.pk}, format="json"
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._held(draft), set())
        self.assertEqual(self._offered(draft, OfferChapter.TRADITION_STEP), set())
        self._pick(draft, self.bookish)
        self.assertEqual(self._held(draft), {"Bookish"})

    def test_the_reason_an_enemy_has_offers_its_card_once_it_is_saved(self) -> None:
        hunted = self._beat_offer(
            self.bookish.beat, "Hunted", final_touches_prompt=FinalTouchesPrompt.ENEMY
        )
        reason = EnemyReasonFactory(name="A debt")
        sleeper = DistinctionOfferFactory(
            distinction=_card("Light Sleeper"), chapter=OfferChapter.ENEMY, enemy_reason=reason
        )
        draft = self._create_base_draft()
        self._pick(draft, hunted)
        enemy = {"kind": "person", "name": "Rouault", "degree": "annoyed", "reason_id": None}
        self._save(draft, {"draft_data": {"enemy": enemy}})
        self.assertEqual(self._offered(draft, OfferChapter.ENEMY), set())

        self._save(draft, {"draft_data": {"enemy": {**enemy, "reason_id": reason.pk}}})

        self.assertEqual(self._offered(draft, OfferChapter.ENEMY), {"Light Sleeper"})
        self._pick(draft, hunted, sleeper)
        self.assertEqual(self._held(draft), {"Hunted", "Light Sleeper"})

    def test_another_life_before_undeath_lets_its_card_go(self) -> None:
        human = SpeciesFactory(name="Follow Human")
        elf = SpeciesFactory(name="Follow Elf")
        vampire = SpeciesFactory(name="Follow Vampire", is_layered=True)
        self.beginnings.allowed_species.add(vampire)
        self.beginnings.allowed_base_species.add(human, elf)
        night_eyes = self._beat_offer(self.bookish.beat, "Night Eyes")
        # An elf has these eyes by nature, so a player who was one cannot also pick them.
        SpeciesGiftGrant.objects.create(
            species=elf, gift=self.gift, drawback_distinction=night_eyes.distinction
        )
        draft = self._create_base_draft()
        self._save(draft, {"selected_species_id": vampire.pk})
        self._save(draft, {"selected_base_species_id": human.pk})
        self._pick(draft, night_eyes)

        self._save(draft, {"selected_base_species_id": elf.pk})

        self.assertEqual(self._held(draft), set())
        self.assertNotIn("Night Eyes", self._offered(draft, OfferChapter.BACKGROUNDS))
        self._pick(draft, self.bookish)
        self.assertEqual(self._held(draft), {"Bookish"})

    def test_a_restarted_life_takes_back_the_line_its_card_had_opened(self) -> None:
        DistinctionOfferFactory(
            distinction=_card("Old Debts"),
            chapter=OfferChapter.FINAL_TOUCHES,
            unlocked_by=self.patient.distinction,
        )
        draft = self._create_base_draft()
        self._pick(draft, self.patient)
        self.assertEqual(self._offered(draft, OfferChapter.FINAL_TOUCHES), {"Old Debts"})

        response = self.client.post(f"{self._url(draft)}clear-life/", {}, format="json")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._held(draft), set())
        self.assertEqual(self._offered(draft, OfferChapter.FINAL_TOUCHES), set())
