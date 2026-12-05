"""Fuzz: the arithmetic of the card levers of #5381 step 8, as properties.

The owner's card rows, from the issue:

    Cleans Up Well: "The character gains half again more allure and majesty from gear,
    rounded down."
    Shameless: "Every loss of renown the character takes is twice as big."
    Somehow Always Broke: "takes a random 1 to 100% each week from the whole purse, that
    week's income included."

and the rule every lever shares: "Percentages add."

The oracles below are written from those sentences, never read back from the code. Where a
percent leaves a part of a point the amount is rounded down, which is stated here as the
exact share with less than one point above it.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.mechanics.constants import (
    GEAR_PERCENT_CATEGORY_NAME,
    REPUTATION_LOSS_CATEGORY_NAME,
    REPUTATION_LOSS_TARGET_NAME,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.services import gear_percent_bonus
from world.mechanics.test_helpers import grant_lever
from world.societies.factories import SocietyFactory
from world.societies.models import REPUTATION_MIN, SocietyReputation
from world.societies.renown import bump_society_reputation

#: The cards a character might hold on one percent lever: Cleans Up Well is +50, Shameless
#: +100, and a card not yet written may be anything.
lever_cards = st.lists(st.integers(-150, 300), max_size=3)


def _held(sheet: object, category: str, target: str, cards: list[int]) -> None:
    for percent in cards:
        if percent:
            grant_lever(sheet, category, target, percent)


def _rounded_down_share(amount: int, percent_total: int) -> int:
    """``amount`` at ``percent_total`` more or less, a part of a point dropped, never
    below nothing."""
    hundredths = amount * (100 + percent_total)
    return max(0, hundredths // 100)


class GearGivesHalfAgainMoreRoundedDown(HypothesisTestCase):
    @given(gear=st.integers(0, 300), cards=lever_cards)
    @example(gear=5, cards=[50])
    @example(gear=3, cards=[50])
    @example(gear=1, cards=[50])
    @example(gear=5, cards=[])
    @settings(max_examples=40)
    def test_the_gear_total_is_the_share_rounded_down(self, gear: int, cards: list[int]) -> None:
        sheet = CharacterSheetFactory()
        allure = ModifierTargetFactory(
            category=ModifierCategoryFactory(name="quality_5381_fuzz"), name="allure"
        )
        _held(sheet, GEAR_PERCENT_CATEGORY_NAME, "allure", cards)

        total = gear + gear_percent_bonus(sheet, allure, gear)

        assert total == _rounded_down_share(gear, sum(cards))
        # The card's own figure: 5 from gear becomes 7.
        if gear == 5 and cards == [50]:
            assert total == 7
        if not cards:
            assert total == gear

    @given(gear=st.integers(1, 300), one=st.integers(-150, 300), other=st.integers(-150, 300))
    @settings(max_examples=25)
    def test_a_higher_percent_never_gives_less(self, gear: int, one: int, other: int) -> None:
        low, high = sorted((one, other))
        allure = ModifierTargetFactory(
            category=ModifierCategoryFactory(name="quality_5381_fuzz"), name="allure"
        )
        lesser, greater = CharacterSheetFactory(), CharacterSheetFactory()
        _held(lesser, GEAR_PERCENT_CATEGORY_NAME, "allure", [low])
        _held(greater, GEAR_PERCENT_CATEGORY_NAME, "allure", [high])

        assert gear_percent_bonus(lesser, allure, gear) <= gear_percent_bonus(greater, allure, gear)


class ALossOfReputationIsScaledOnce(HypothesisTestCase):
    @given(loss=st.integers(1, 400), cards=lever_cards)
    @example(loss=40, cards=[100])
    @example(loss=40, cards=[])
    @example(loss=40, cards=[-100])
    @example(loss=3, cards=[50])
    @settings(max_examples=40)
    def test_a_raw_loss_lands_as_its_share_rounded_down(self, loss: int, cards: list[int]) -> None:
        sheet = CharacterSheetFactory()
        society = SocietyFactory()
        _held(sheet, REPUTATION_LOSS_CATEGORY_NAME, REPUTATION_LOSS_TARGET_NAME, cards)

        bump_society_reputation(sheet.primary_persona, society, -loss)

        row = SocietyReputation.objects.filter(
            persona=sheet.primary_persona, society=society
        ).first()
        landed = row.value if row is not None else 0
        expected = max(REPUTATION_MIN, -_rounded_down_share(loss, sum(cards)))
        assert landed == expected
        # The card's own figure: twice as big, once.
        if cards == [100]:
            assert landed == max(REPUTATION_MIN, -2 * loss)
        # A loss is never turned into a gain.
        assert landed <= 0

    @given(gain=st.integers(1, 400), cards=lever_cards)
    @settings(max_examples=25)
    def test_a_gain_is_never_touched(self, gain: int, cards: list[int]) -> None:
        sheet = CharacterSheetFactory()
        society = SocietyFactory()
        _held(sheet, REPUTATION_LOSS_CATEGORY_NAME, REPUTATION_LOSS_TARGET_NAME, cards)

        assert bump_society_reputation(sheet.primary_persona, society, gain) == gain
