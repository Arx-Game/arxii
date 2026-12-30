"""The gear percent lever (#5381): a card's percent on what worn crafted pieces give
allure and majesty.

The card table's row for Cleans Up Well: "The character gains half again more allure and
majesty from gear, rounded down." Only the gear term grows; a card's own allure, the
equipment walk and fashion are untouched, and every place that shows the gear term shows
the same number.

U-keep: module tests of one reader's arithmetic and of the three places that read it; the
player's path to these numbers (the sheet, a roll) is covered by their own journeys.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.services import modifier_target_contributions
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    CraftedItemRecipeFactory,
    CraftingRecipeModifierFactory,
    EquippedItemFactory,
    ItemInstanceFactory,
    QualityTierFactory,
)
from world.mechanics.bonuses import bonus_groups_for_sheet
from world.mechanics.constants import GEAR_PERCENT_CATEGORY_NAME, ReadsAs
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.mechanics.services import gear_percent_bonus, get_modifier_total
from world.mechanics.test_helpers import grant_lever
from world.mechanics.types import BonusSource

#: Cleans Up Well, from the card table.
CLEANS_UP_WELL = 50


class GearPercentLeverTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterFactory(db_key="GearPercentChar")
        cls.sheet = CharacterSheetFactory(character=cls.character, primary_persona=False)
        qualities = ModifierCategoryFactory(name="quality_5381")
        cls.allure = ModifierTargetFactory(category=qualities, name="allure")
        # Staff capitalise authored names: production holds "Majesty" beside "allure".
        cls.majesty = ModifierTargetFactory(category=qualities, name="Majesty")
        cls.menace = ModifierTargetFactory(category=qualities, name="menace")
        cls.gown = ItemInstanceFactory(custom_name="Silk Gown")
        crafted = CraftedItemRecipeFactory(
            item_instance=cls.gown, quality_tier=QualityTierFactory(stat_multiplier=Decimal(1))
        )
        for target in (cls.allure, cls.majesty, cls.menace):
            CraftingRecipeModifierFactory(
                recipe=crafted.recipe, target=target, base_value=5, quality_scale_factor=0
            )
        EquippedItemFactory(
            character=cls.sheet,
            item_instance=cls.gown,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )

    def setUp(self) -> None:
        self.character.equipped_items.invalidate()

    def _card(self, quality: str = "allure", percent: int = CLEANS_UP_WELL) -> None:
        grant_lever(self.sheet, GEAR_PERCENT_CATEGORY_NAME, quality, percent)

    def _equipment_on_a_roll(self, target: ModifierTarget) -> dict[str, int]:
        return {
            contribution.source_label: contribution.value
            for contribution in modifier_target_contributions(
                self.sheet, target, lane=ModifierLane.CHECK
            )
            if contribution.source_kind == ModifierSourceKind.EQUIPMENT
        }

    def test_with_no_card_gear_gives_what_it_gave(self) -> None:
        self.assertEqual(get_modifier_total(self.sheet, self.allure), 5)
        # The gown's 5 is half of an 8-point rank on a roll.
        self.assertEqual(self._equipment_on_a_roll(self.allure), {"Crafted: Silk Gown": 4})

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        self._card(percent=0)

        self.assertEqual(get_modifier_total(self.sheet, self.allure), 5)

    def test_five_from_gear_is_seven_with_the_card(self) -> None:
        self._card()

        self.assertEqual(get_modifier_total(self.sheet, self.allure), 7)

    def test_the_target_is_found_whatever_its_capitals(self) -> None:
        self._card("majesty")

        self.assertEqual(get_modifier_total(self.sheet, self.majesty), 7)
        # The card on majesty says nothing about allure.
        self.assertEqual(get_modifier_total(self.sheet, self.allure), 5)

    def test_a_card_on_the_quality_itself_is_not_scaled(self) -> None:
        self._card()
        grant_lever(self.sheet, "quality_5381", "allure", 4)

        self.assertEqual(get_modifier_total(self.sheet, self.allure), 4 + 7)

    def test_another_quality_is_never_scaled(self) -> None:
        self._card()
        self._card("majesty")

        self.assertEqual(get_modifier_total(self.sheet, self.menace), 5)

    def test_the_sum_is_scaled_once_and_rounded_down(self) -> None:
        self._card()

        # Three pieces giving 1 each make 3, and half again more of 3 is 4; scaling each
        # piece would have left them at 1 and the total at 3.
        self.assertEqual(gear_percent_bonus(self.sheet, self.allure, 3), 1)
        self.assertEqual(gear_percent_bonus(self.sheet, self.allure, 1), 0)

    def test_a_penalty_from_gear_is_left_alone(self) -> None:
        self._card()

        self.assertEqual(gear_percent_bonus(self.sheet, self.allure, -5), 0)
        self.assertEqual(gear_percent_bonus(self.sheet, self.allure, 0), 0)

    def test_the_sheet_row_adds_up_to_the_total(self) -> None:
        self._card()

        # The lever's own row is named "allure" too and reads as a percent; the quality's
        # row reads as a number.
        (allure,) = [
            row
            for group in bonus_groups_for_sheet(self.sheet, privileged=True)
            for row in group.rows
            if row.target_name == "allure" and row.reads_as == ReadsAs.NUMBER
        ]

        self.assertEqual(allure.total, get_modifier_total(self.sheet, self.allure))
        self.assertEqual(allure.total, sum(source.value for source in allure.sources))
        self.assertCountEqual(
            allure.sources,
            [
                BonusSource(label="Crafted: Silk Gown", value=5),
                BonusSource(label="allure from gear", value=2),
            ],
        )

    def test_a_roll_counts_the_same_gear(self) -> None:
        self._card("majesty")

        self.assertEqual(
            self._equipment_on_a_roll(self.majesty),
            {"Crafted: Silk Gown": 4, "majesty from gear": 2},
        )

    def test_a_target_that_is_not_a_quality_costs_no_query(self) -> None:
        self._card()
        self.character.equipped_items.crafted_modifier_by_piece(self.menace)

        with self.assertNumQueries(0):
            self.assertEqual(gear_percent_bonus(self.sheet, self.menace, 5), 0)
            self.assertEqual(gear_percent_bonus(self.sheet, self.allure, 0), 0)
