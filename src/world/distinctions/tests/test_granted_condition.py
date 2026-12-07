"""A condition a card gives its holder (#5381).

The card table's row for Somehow Always Spotless: "The character comes out of character
creation with the Spotless condition ... It never fades and nothing removes it."

U-keep: module tests of the one function that gives the condition and of the grant seam
that calls it; character creation's finalize has its own test.
"""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.distinctions.factories import DistinctionFactory
from world.distinctions.services import (
    apply_granted_condition,
    delete_character_distinction,
    grant_distinction,
)
from world.distinctions.types import DistinctionOrigin


class GrantedConditionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.spotless = ConditionTemplateFactory(name="Spotless 5381")
        cls.card = DistinctionFactory(
            name="Somehow Always Spotless 5381", max_rank=2, granted_condition=cls.spotless
        )
        cls.plain_card = DistinctionFactory(name="Plain Card 5381")

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()

    def _held(self) -> int:
        return ConditionInstance.objects.filter(
            target=self.sheet.character, condition=self.spotless, resolved_at__isnull=True
        ).count()

    def test_gaining_the_card_gives_the_condition(self) -> None:
        grant_distinction(self.sheet, self.card, origin=DistinctionOrigin.GM_AWARD)

        self.assertEqual(self._held(), 1)

    def test_a_card_that_gives_no_condition_gives_none_and_costs_no_query(self) -> None:
        grant_distinction(self.sheet, self.plain_card, origin=DistinctionOrigin.GM_AWARD)

        self.assertFalse(ConditionInstance.objects.filter(target=self.sheet.character).exists())
        with self.assertNumQueries(0):
            apply_granted_condition(self.sheet, self.plain_card)

    def test_a_rank_up_does_not_give_it_a_second_time(self) -> None:
        grant_distinction(self.sheet, self.card, origin=DistinctionOrigin.GM_AWARD)
        grant_distinction(self.sheet, self.card, origin=DistinctionOrigin.GM_AWARD)

        self.assertEqual(self._held(), 1)

    def test_giving_it_twice_leaves_one(self) -> None:
        apply_granted_condition(self.sheet, self.card)
        apply_granted_condition(self.sheet, self.card)

        self.assertEqual(self._held(), 1)

    def test_losing_the_card_leaves_the_condition(self) -> None:
        held = grant_distinction(self.sheet, self.card, origin=DistinctionOrigin.GM_AWARD)

        delete_character_distinction(held)

        self.assertEqual(self._held(), 1)
