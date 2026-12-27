"""Journeys: the enemy a card starts you with (#5255), and the personality cards in one
grid on Final Touches (#5381).

Owner rulings of 2026-11-21. The enemy section of Final Touches is asked only of a draft
holding a card that starts the character with an enemy: "invisible unless someone has
selected a distinction where they start with an enemy". The personality cards were picked
on the Identity stage then; since #5381 (rulings 4 and 5, and the owner's ruling of
2026-12-05 on the card grid) they sit in one grid on Final Touches, listed as advantages,
then neutral cards, then disadvantages.

Maud holds no such card. An enemy saved on her draft pays her nothing, the draft asks no
enemy prompt, and finalize writes no enemy. She takes Old Grudge through the distinctions
sync: the draft now asks for the enemy, the same saved enemy pays its price, and finalize
writes it to her sheet. The price is the authored table's (a house's reach, thwarted: 16),
never read back from the code under test.

Separately, the personality chapter lists three cards for Odile with no opener to
satisfy, an advantage, a neutral card and a disadvantage, in that order whatever order
staff sorted them in; she takes the advantage, the draft's spent points rise by the card's
cost, and the finished sheet holds it.
"""

from __future__ import annotations

from django.test import tag

from integration_tests.harness import JourneyCase
from world.character_creation.constants import FinalTouchesPrompt, OfferArrival, OfferChapter
from world.character_creation.factories import DistinctionOfferFactory
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterEnemy
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.societies.constants import EnemyReach
from world.societies.factories import OrganizationFactory, OrganizationTypeFactory

PERSONALITY_URL = "/api/character-creation/drafts/{pk}/offers/?chapter=personality"
# A house's reach at "thwarted", from the rate card the owner approved on #3621.
HOUSE_THWARTED_PRICE = 16


class TheEnemyACardStartsYouWith(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.room = self.make_room("The Lamplit Stair")
        self.player = self.make_player("Maud", room=self.room)
        self.account = self.account_of(self.player)
        self._setup_finalization_base(self, prefix="Grudge", height_min=700, height_max=800)
        self.grudge = DistinctionFactory(
            name="Old Grudge",
            cost_per_rank=0,
            max_rank=1,
            final_touches_prompt=FinalTouchesPrompt.ENEMY,
        )
        self.grudge_offer = DistinctionOfferFactory(
            distinction=self.grudge,
            chapter=OfferChapter.PERSONALITY,
            arrives_as=OfferArrival.CHOICE,
        )
        house = OrganizationTypeFactory(name="noble house", reach=EnemyReach.HOUSE)
        self.rivals = OrganizationFactory(name="House Thornwood", org_type=house)
        self.draft = self._create_base_draft(first_name="Maud")
        self.client = self.api(self.account)

    def _draft_url(self) -> str:
        return f"/api/character-creation/drafts/{self.draft.pk}/"

    def _payload(self) -> dict:
        response = self.client.get(self._draft_url())
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _sync(self, *picks) -> object:
        return self.client.put(
            f"/api/distinctions/drafts/{self.draft.pk}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": offer.distinction_id, "rank": 1, "offer_id": offer.pk} for offer in picks
                ]
            },
            format="json",
        )

    def _save_the_enemy(self) -> None:
        enemy = {
            "kind": "group",
            "organization_id": self.rivals.pk,
            "name": "",
            "power_tier": "",
            "degree": "thwarted",
            "why": "A debt my mother never paid.",
            "public_line": "The Thornwoods and I do not dine together.",
        }
        response = self.client.patch(
            self._draft_url(), {"draft_data": {"enemy": enemy}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    @tag("regression")
    def test_an_enemy_named_before_how_badly_is_chosen_is_saved_with_the_page(self) -> None:
        """Regression for a stage that saved nothing the player typed from the moment they
        named an enemy until they chose how badly. An unfinished answer pays nothing."""
        self.assertEqual(self._sync(self.grudge_offer).status_code, 200)
        before = self._payload()
        enemy = {"kind": "person", "organization_id": None, "name": "Marrow", "degree": ""}

        response = self.client.patch(
            self._draft_url(),
            {"draft_data": {"enemy": enemy, "background": "Born on a barge."}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        saved = self._payload()
        self.assertEqual(saved["draft_data"]["enemy"]["name"], "Marrow")
        self.assertEqual(saved["draft_data"]["background"], "Born on a barge.")
        self.assertEqual(saved["cg_points_spent"], before["cg_points_spent"])

    def test_an_enemy_counts_only_while_a_card_asks_for_one(self) -> None:
        before = self._payload()
        self.assertNotIn(FinalTouchesPrompt.ENEMY.value, before["final_touches_prompts"])

        # No card asks: the saved enemy is kept and pays nothing.
        self._save_the_enemy()
        unasked = self._payload()
        self.assertEqual(unasked["draft_data"]["enemy"]["degree"], "thwarted")
        self.assertNotIn(FinalTouchesPrompt.ENEMY.value, unasked["final_touches_prompts"])
        self.assertEqual(unasked["cg_points_spent"], before["cg_points_spent"])

        # Old Grudge taken: the draft asks for the enemy and the same answer is paid.
        response = self._sync(self.grudge_offer)
        self.assertEqual(response.status_code, 200, response.content)
        asked = self._payload()
        self.assertEqual(asked["final_touches_prompts"], [FinalTouchesPrompt.ENEMY.value])
        (card,) = [c for c in asked["final_touches_cards"] if c["prompt"] == "enemy"]
        self.assertEqual(card["name"], "Old Grudge")
        self.assertEqual(asked["cg_points_spent"], before["cg_points_spent"] - HOUSE_THWARTED_PRICE)

        # Let go again: the price leaves with the card, the answer stays for its return.
        response = self._sync()
        self.assertEqual(response.status_code, 200, response.content)
        let_go = self._payload()
        self.assertEqual(let_go["final_touches_prompts"], [])
        self.assertEqual(let_go["cg_points_spent"], before["cg_points_spent"])
        self.assertEqual(let_go["draft_data"]["enemy"]["organization_id"], self.rivals.pk)

    def test_finalize_writes_the_enemy_only_for_a_draft_holding_the_card(self) -> None:
        self._save_the_enemy()
        response = self._sync(self.grudge_offer)
        self.assertEqual(response.status_code, 200, response.content)
        self.draft.refresh_from_db()
        character = finalize_character(self.draft, add_to_roster=True)
        (enemy,) = CharacterEnemy.objects.filter(character=character.sheet_data)
        self.assertEqual(enemy.organization, self.rivals)
        self.assertEqual(enemy.price, HOUSE_THWARTED_PRICE)

    def test_finalize_writes_no_enemy_for_a_draft_without_the_card(self) -> None:
        self._save_the_enemy()
        self.draft.refresh_from_db()
        character = finalize_character(self.draft, add_to_roster=True)
        self.assertFalse(CharacterEnemy.objects.filter(character=character.sheet_data).exists())


class ThePersonalityCardsOnFinalTouches(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.room = self.make_room("The Mirror Gallery")
        self.player = self.make_player("Odile", room=self.room)
        self.account = self.account_of(self.player)
        self._setup_finalization_base(self, prefix="Personality", height_min=700, height_max=800)
        # Staff sorted the disadvantage first and the advantage last.
        DistinctionOfferFactory(
            distinction=DistinctionFactory(name="Cowardly", cost_per_rank=-10, max_rank=1),
            chapter=OfferChapter.PERSONALITY,
            arrives_as=OfferArrival.CHOICE,
            sort_order=1,
        )
        DistinctionOfferFactory(
            distinction=DistinctionFactory(name="Bookish", cost_per_rank=0, max_rank=1),
            chapter=OfferChapter.PERSONALITY,
            arrives_as=OfferArrival.CHOICE,
            sort_order=2,
        )
        self.indolent = DistinctionFactory(name="Indolent", cost_per_rank=5, max_rank=1)
        self.indolent_offer = DistinctionOfferFactory(
            distinction=self.indolent,
            chapter=OfferChapter.PERSONALITY,
            arrives_as=OfferArrival.CHOICE,
            sort_order=3,
        )
        # A line staff switched off is not listed.
        DistinctionOfferFactory(
            distinction=DistinctionFactory(name="Tireless"),
            chapter=OfferChapter.PERSONALITY,
            is_active=False,
        )
        self.draft = self._create_base_draft(first_name="Odile")
        self.client = self.api(self.account)

    def _draft_url(self) -> str:
        return f"/api/character-creation/drafts/{self.draft.pk}/"

    def test_a_personality_card_is_listed_taken_and_held_on_the_sheet(self) -> None:
        response = self.client.get(PERSONALITY_URL.format(pk=self.draft.pk))
        self.assertEqual(response.status_code, 200, response.content)
        lines = response.json()["offers"]
        # Advantages, then neutral cards, then disadvantages: the page reads the sign of
        # the price to head each group.
        self.assertEqual(
            [(line["name"], line["cost_per_rank"]) for line in lines],
            [("Indolent", 5), ("Bookish", 0), ("Cowardly", -10)],
        )
        self.assertEqual({line["chapter"] for line in lines}, {"personality"})
        self.assertEqual({line["opener_key"] for line in lines}, {""})

        # The chapters this grid replaced are not chapters any more.
        for gone in ("identity", "actors_sheet"):
            refused = self.client.get(
                f"/api/character-creation/drafts/{self.draft.pk}/offers/?chapter={gone}"
            )
            self.assertEqual(refused.status_code, 400, gone)

        before = self.client.get(self._draft_url()).json()["cg_points_spent"]
        response = self.client.put(
            f"/api/distinctions/drafts/{self.draft.pk}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": self.indolent.pk, "rank": 1, "offer_id": self.indolent_offer.pk}
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            [e["distinction_name"] for e in response.json()["distinctions"]], ["Indolent"]
        )
        after = self.client.get(self._draft_url()).json()["cg_points_spent"]
        self.assertEqual(after, before + 5)

        self.draft.refresh_from_db()
        character = finalize_character(self.draft, add_to_roster=True)
        held = CharacterDistinction.objects.filter(character=character.sheet_data)
        self.assertEqual([row.distinction.name for row in held], ["Indolent"])

    def test_a_card_renamed_after_it_was_offered_is_listed_under_its_new_name(self) -> None:
        """#5650: staff offered Indolent in the grid and renamed the card afterwards. The
        grid titles it with the new name, and the card's own name under the title is the
        same, so the page prints no second name."""
        self.indolent.name = "Gloriously Idle"
        self.indolent.save()

        response = self.client.get(PERSONALITY_URL.format(pk=self.draft.pk))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            [(line["name"], line["distinction_name"]) for line in response.json()["offers"]],
            [
                ("Gloriously Idle", "Gloriously Idle"),
                ("Bookish", "Bookish"),
                ("Cowardly", "Cowardly"),
            ],
        )
