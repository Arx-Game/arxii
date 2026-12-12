"""Journeys: a card that changes a statistic or a skill is counted once (#5317).

Maelis builds a character with 350 statistics points to place (owner ruling 2026-11-20,
#5223: "let's make the budget 350"). She takes Jb Giant's Blood, which gives +10
Strength, and Jb Sailor, which gives +10 Sailing. Each card changes what her sheet reads
and what a roll adds, so neither may also give her points to place: the budget stays
350. Before #5317 every card effect in the ``stat`` category was added to the budget as
well, so the two cards gave her 370 points to place and the bonuses again on the sheet.

A card that gives a bonus on an aspect leaves the budget alone too, and each card shows
once on the Bonuses band. A card on ``attribute_free_points`` is the one that buys
points: Jb Generational Talent gives 50, five steps of 10, and the budget reads 400.

Staff are told which cards to move: the Required content dashboard lists each active
card effect on a statistic or a skill, and lists neither the aspect card nor the card
that buys points.

The expected numbers come from the ruling and from each card's own effect, never from
the code under test.
"""

from __future__ import annotations

from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.factories import CharacterDraftFactory
from world.classes.factories import AspectFactory
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.models import Distinction
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.services import ensure_aspect_target, ensure_skill_target
from world.skills.factories import SkillFactory
from world.traits.factories import StatTraitFactory

#: The owner's ruling of 2026-11-20 (#5223).
CREATION_BUDGET = 350
#: Twelve statistics at 20 are placed when a draft opens, so 110 of the 350 are left.
UNPLACED_AT_START = 110


class ACardThatChangesAStatisticOrASkill(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        stat_category = ModifierCategoryFactory(name="stat")
        strength = StatTraitFactory(name="strength")
        strength_target = ModifierTargetFactory(
            name="strength", category=stat_category, target_trait=strength
        )
        sailing_target = ensure_skill_target(SkillFactory(name="Jb Sailing"))
        brawn_target = ensure_aspect_target(AspectFactory(name="Jb Brawn"))
        self.free_points_target = ModifierTargetFactory(
            name="attribute_free_points", category=stat_category, spent_at_creation=True
        )
        self.giants_blood = self._card("Jb Giant's Blood", strength_target, 10)
        self.sailor = self._card("Jb Sailor", sailing_target, 10)
        self.brawler = self._card("Jb Brawler", brawn_target, 10)
        self.generational_talent = self._card("Jb Generational Talent", self.free_points_target, 50)
        account = AccountFactory()
        self.draft = CharacterDraftFactory(account=account)
        self.client = self.api(account)
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    @staticmethod
    def _card(name: str, target: object, value: int) -> Distinction:
        card = DistinctionFactory(name=name, max_rank=1, cost_per_rank=0)
        DistinctionEffectFactory(distinction=card, target=target, value_per_rank=value)
        return card

    def _hold(self, *cards: Distinction) -> None:
        self.draft.refresh_from_db()
        self.draft.draft_data["distinctions"] = [
            {"distinction_id": card.pk, "rank": 1, "cost": 0} for card in cards
        ]
        self.draft.save()

    def _points(self) -> tuple[int, int]:
        """The statistics budget and the points left to place, as the Attributes stage reads."""
        body = self.client.get(self.url).json()
        return body["stats_budget"], body["stats_points_remaining"]

    def _band_rows(self) -> dict[str, dict]:
        """The Bonuses band of the sheet the Review stage shows, by what each row adds to."""
        response = self.client.get(f"{self.url}review/")
        self.assertEqual(response.status_code, 200, response.content)
        return {row["target"]: row for group in response.json()["bonuses"] for row in group["rows"]}

    def test_a_card_on_a_statistic_or_a_skill_gives_no_points_to_place(self) -> None:
        """Before #5317 a +10 Strength card and a +10 Sailing card each gave ten more
        statistics points to place, on top of the bonus the sheet shows. The failing-first
        regression test is in ``world/character_creation/tests/test_models.py``."""
        self.assertEqual(self._points(), (CREATION_BUDGET, UNPLACED_AT_START))

        self._hold(self.giants_blood, self.sailor)
        self.assertEqual(self._points(), (CREATION_BUDGET, UNPLACED_AT_START))

    def test_each_card_shows_once_on_the_bonuses_band(self) -> None:
        self._hold(self.giants_blood, self.sailor, self.brawler)

        rows = self._band_rows()
        for target_name, card in (
            ("strength", self.giants_blood),
            ("jb_sailing", self.sailor),
            ("jb_brawn", self.brawler),
        ):
            row = rows[target_name]
            self.assertEqual(row["total"], 10, target_name)
            self.assertEqual([source["label"] for source in row["sources"]], [card.name])

    def test_a_card_that_buys_statistics_points_still_widens_the_budget(self) -> None:
        """A statistic moves in steps of 10, so bought points count in whole steps, rounded
        toward zero (#5369): 50 gives 50, 50 and 15 make 65 and give 60, and a card that
        takes 7 takes nothing."""
        self._hold(self.generational_talent)
        self.assertEqual(self._points(), (CREATION_BUDGET + 50, UNPLACED_AT_START + 50))
        self.assertNotIn("attribute_free_points", self._band_rows())

        late_bloomer = self._card("Jb Late Bloomer", self.free_points_target, 15)
        self._hold(self.generational_talent, late_bloomer)
        self.assertEqual(self._points(), (CREATION_BUDGET + 60, UNPLACED_AT_START + 60))

        self._hold(self._card("Jb Slow Start", self.free_points_target, -7))
        self.assertEqual(self._points(), (CREATION_BUDGET, UNPLACED_AT_START))


class StaffSeeTheCardsThatChangeAStatisticOrASkill(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        stat_category = ModifierCategoryFactory(name="stat")
        strength_target = ModifierTargetFactory(
            name="strength", category=stat_category, target_trait=StatTraitFactory(name="strength")
        )
        hunter = DistinctionFactory(name="Jb Hunter", max_rank=4, cost_per_rank=0)
        DistinctionEffectFactory(
            distinction=hunter,
            target=ensure_skill_target(SkillFactory(name="Jb Survival")),
            value_per_rank=10,
        )
        urchin = DistinctionFactory(name="Jb Urchin", max_rank=1, cost_per_rank=-10)
        DistinctionEffectFactory(distinction=urchin, target=strength_target, value_per_rank=-10)
        brawler = DistinctionFactory(name="Jb Brawler", max_rank=1, cost_per_rank=0)
        DistinctionEffectFactory(
            distinction=brawler,
            target=ensure_aspect_target(AspectFactory(name="Jb Brawn")),
            value_per_rank=10,
        )
        talent = DistinctionFactory(name="Jb Generational Talent", max_rank=1, cost_per_rank=100)
        DistinctionEffectFactory(
            distinction=talent,
            target=ModifierTargetFactory(name="attribute_free_points", category=stat_category),
            value_per_rank=50,
        )
        retired = DistinctionFactory(name="Jb Retired", max_rank=1, is_active=False)
        DistinctionEffectFactory(distinction=retired, target=strength_target, value_per_rank=10)
        self.hunter = hunter
        self.sign_in_staff()

    def test_the_dashboard_lists_each_effect_with_a_link_to_its_card(self) -> None:
        page = self.client.get(reverse("admin_ops_required_content"))

        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn("Cards that change a statistic or a skill", body)
        self.assertIn("Jb Hunter: +10 jb_survival a rank", body)
        self.assertIn("Jb Urchin: -10 strength", body)
        self.assertIn(reverse("admin_distinction_builder", args=[self.hunter.pk]), body)
        for absent in ("Jb Brawler", "Jb Generational Talent", "Jb Retired"):
            self.assertNotIn(absent, body)
