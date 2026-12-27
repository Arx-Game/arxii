"""Journeys for the web unlock shop: what XP may buy, and buying each kind.

docs/systems/progression.md, "Unlock Shop". Wren has one of each kind in reach: a Duelist level, a
thread ten short of its lock, a skill at 19 and a language at 29. Each costs a different amount, so
a price can only come from its own row. The telnet face of the same shop is
``test_earning_your_keep_journeys.TrainingAndUnlocking``.
"""

from __future__ import annotations

from typing import cast

from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemTemplate
from world.magic.factories import ThreadFactory, ThreadXPLockedLevelFactory
from world.magic.models import ThreadLevelUnlock
from world.progression.factories import ExperiencePointsDataFactory
from world.progression.models import (
    CharacterUnlock,
    ClassLevelUnlock,
    ClassXPCost,
    ExperiencePointsData,
    ItemRequirement,
    TraitRatingUnlock,
    TraitXPCost,
    XPCostChart,
    XPCostEntry,
)
from world.roster.models import RosterTenure
from world.roster.services.selection import set_selected_entry
from world.skills.factories import SkillFactory, SkillRatingFactory
from world.species.factories import LanguageFactory
from world.traits.models import CharacterTraitValue, Trait, TraitCategory, TraitType

SHOP = "/api/progression/unlocks/"
PURCHASE = "/api/progression/unlocks/purchase/"

CLASS_COST, THREAD_COST, SKILL_COST, LANGUAGE_COST = 40, 30, 20, 10


class BuyingFromTheUnlockShop(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        wren = cls.make_player("Wren", room=cls.make_room("The Ledger Room"))
        sheet = wren.sheet_data
        cls.wren_pk = wren.pk
        ExperiencePointsDataFactory(account=cls.account_of(wren), total_earned=100, total_spent=0)

        ThreadXPLockedLevelFactory(level=10, xp_cost=THREAD_COST)
        cls.thread_pk = ThreadFactory(owner=sheet, level=0, developed_points=10, _trait_value=30).pk

        def price(level: int, cost: int) -> XPCostChart:
            chart = XPCostChart.objects.create(name=f"Chart {level}")
            XPCostEntry.objects.create(chart=chart, level=level, xp_cost=cost)
            return chart

        duelist = CharacterClassFactory(name="Duelist")
        CharacterClassLevelFactory(
            character=sheet, character_class=duelist, level=3, is_primary=True
        )
        cls.unlock_pk = ClassLevelUnlock.objects.create(character_class=duelist, target_level=4).pk
        ClassXPCost.objects.create(character_class=duelist, cost_chart=price(4, CLASS_COST))

        skill = SkillFactory(name="Fencing")
        SkillRatingFactory(character=sheet, skill=skill, value=19)
        TraitXPCost.objects.create(trait=skill, cost_chart=price(20, SKILL_COST))
        TraitRatingUnlock.objects.create(trait=skill, target_rating=20)
        cls.skill_pk = skill.pk

        tongue = Trait.objects.create(
            name="Oldtongue", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        cls.language_pk = LanguageFactory(name="Oldtongue", trait=tongue).pk
        TraitXPCost.objects.create(trait=tongue, cost_chart=price(30, LANGUAGE_COST))
        TraitRatingUnlock.objects.create(trait=tongue, target_rating=30)
        CharacterTraitValue.objects.create(character=sheet, trait=tongue, value=29)
        cls.tongue_pk = tongue.pk
        flush_cache()

        cls.kinds = {
            "class_level": ({"class_level_unlock_id": cls.unlock_pk}, CLASS_COST),
            "thread_xp_lock": ({"thread_id": cls.thread_pk, "boundary_level": 10}, THREAD_COST),
            "skill_breakthrough": ({"skill_id": cls.skill_pk}, SKILL_COST),
            "language_breakthrough": ({"language_id": cls.language_pk}, LANGUAGE_COST),
        }

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    def setUp(self) -> None:
        super().setUp()
        self.shop = self.api(self.account_of(self.wren))

    def listed(self, query: str = "") -> dict[str, dict]:
        response = self.shop.get(f"{SHOP}{query}")
        self.assertEqual(response.status_code, 200)
        rows = {row["unlock_type"]: row for row in response.data["results"]}
        self.assertEqual(response.data["count"], len(rows))  # one of each kind
        return rows

    def xp(self) -> int:
        points = ExperiencePointsData.objects.get(account=self.account_of(self.wren))
        points.refresh_from_db()
        return points.current_available

    def rating(self, trait_pk: int) -> int:
        row = CharacterTraitValue.objects.get(character_id=self.wren_pk, trait_id=trait_pk)
        row.refresh_from_db()
        return row.value

    def test_the_shop_lists_one_of_each_with_its_own_price(self) -> None:
        rows = self.listed()
        self.assertEqual(set(rows), set(self.kinds))
        for kind, (names_it, cost) in self.kinds.items():
            with self.subTest(kind=kind):
                row = rows[kind]
                self.assertEqual((row["xp_cost"], row["locked_reason"]), (cost, None))
                self.assertTrue(row["requirements_met"])
                # The ids it is bought by, and none that belong to another kind.
                ids = ("class_level_unlock_id", "thread_id", "skill_id", "language_id")
                self.assertEqual(
                    {name: row[name] for name in ids if row[name] is not None},
                    {name: value for name, value in names_it.items() if name in ids},
                )
                self.assertEqual(set(self.listed(f"?unlock_type={kind}")), {kind})
        self.assertEqual(rows["thread_xp_lock"]["boundary_level"], 10)
        self.assertEqual(
            rows["language_breakthrough"]["display_name"], "Oldtongue Breakthrough to 30"
        )

    def test_a_locked_row_says_what_it_waits_for(self) -> None:
        TraitRatingUnlock.objects.get(trait_id=self.skill_pk).delete()
        key = ItemTemplateFactory(name="Bronze Key")
        ItemRequirement.objects.create(class_level_unlock_id=self.unlock_pk, item_template=key)

        rows = self.listed()
        for kind, reason in (
            ("skill_breakthrough", "Not yet authored"),
            ("class_level", "Need 1x Bronze Key, have 0"),
        ):
            with self.subTest(kind=kind):
                self.assertFalse(rows[kind]["requirements_met"])
                self.assertEqual(rows[kind]["locked_reason"], reason)
        refused = self.shop.post(
            PURCHASE, {"unlock_type": "class_level", **self.kinds["class_level"][0]}, format="json"
        )
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Requirements not met: Need 1x Bronze Key, have 0", str(refused.data))
        self.assertEqual(self.xp(), 100)

        ItemInstanceFactory(
            template=ItemTemplate.objects.get(pk=key.pk), holder_character_sheet_id=self.wren_pk
        )
        self.assertTrue(self.listed()["class_level"]["requirements_met"])

    def test_each_is_refused_a_point_short_and_bought_at_its_price(self) -> None:
        left = 100
        for kind, (names_it, cost) in self.kinds.items():
            with self.subTest(kind=kind):
                asked = {"unlock_type": kind, **names_it}
                points = ExperiencePointsData.objects.get(account=self.account_of(self.wren))
                full = points.total_earned
                points.total_earned = full - left + cost - 1
                points.save()
                short = self.shop.post(PURCHASE, asked, format="json")
                self.assertEqual(short.status_code, 400)
                told = (
                    "You do not have enough XP for this."
                    if kind == "thread_xp_lock"
                    else f"Insufficient XP (need {cost}, have {cost - 1})"
                )
                self.assertIn(told, str(short.data))
                self.assertEqual(self.xp(), cost - 1)
                self.assertIn(kind, self.listed())
                points.total_earned = full
                points.save()

                bought = self.shop.post(PURCHASE, asked, format="json")
                self.assertEqual(bought.status_code, 200, bought.data)
                self.assertEqual(bought.data["unlock_type"], kind)
                if kind != "class_level":  # its receipt names the class and level, checked below
                    self.assertEqual({name: bought.data[name] for name in asked}, asked)
                left -= cost
                self.assertEqual(self.xp(), left)
                self.assertNotIn(kind, self.listed())
        receipt = CharacterUnlock.objects.get(character_id=self.wren_pk)
        self.assertEqual((receipt.target_level, receipt.xp_spent), (4, CLASS_COST))
        crossed = ThreadLevelUnlock.objects.get(thread_id=self.thread_pk)
        self.assertEqual(crossed.unlocked_level, 10)
        self.assertEqual(self.rating(self.skill_pk), 20)
        self.assertEqual(self.rating(self.tongue_pk), 30)

    def test_an_account_playing_nobody_has_no_shop(self) -> None:
        stranger = self.api(cast(AccountDB, AccountFactory()))
        refused = stranger.get(SHOP)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("You must be playing a character", str(refused.data))

    def test_a_player_who_has_put_her_character_down_has_no_shop(self) -> None:
        tenure = RosterTenure.objects.get(roster_entry__character_sheet_id=self.wren_pk)
        set_selected_entry(tenure.player_data, None)
        refused = self.shop.get(SHOP)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("You must be playing a character", str(refused.data))
