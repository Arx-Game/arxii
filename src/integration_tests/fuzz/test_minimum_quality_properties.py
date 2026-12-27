"""Fuzz: the lowest quality a new item can have (#5839).

The rules: ``ItemTemplate.minimum_quality_tier`` is the "Minimum quality tier this item can be
crafted at." The issue: the item gets the minimum when the roll gives less, and a skill cap
below the minimum does not lower it. A facet put on an existing item is not a new item.
"""

from __future__ import annotations

from dataclasses import replace

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import make_check_result
from world.items.crafting.constants import CraftingRecipeKind
from world.items.crafting.models import CraftingRecipe
from world.items.crafting.services import StagedCost, _resolve_outcome_tier
from world.items.factories import wire_enchanting_crafting
from world.items.models import ItemTemplate, QualityTier

#: The ladder ``wire_enchanting_crafting`` authors, worst first.
LADDER = ("Common", "Fine", "Masterwork")

ranks = st.integers(0, 2)


class TheLowestQualityOfANewItem(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        wire_enchanting_crafting()

    @settings(max_examples=30)
    @given(points=st.integers(0, 200), level=st.integers(-3, 6), minimum=st.none() | ranks)
    @example(points=0, level=-2, minimum=2)
    @example(points=0, level=1, minimum=1)
    @example(points=200, level=6, minimum=0)
    def test_the_minimum_only_ever_raises_a_new_item(
        self, points: int, level: int, minimum: int | None
    ) -> None:
        flush_cache()  # an earlier example's rows were rolled back; forget them
        crafter = CharacterFactory()
        CharacterSheetFactory(character=crafter)
        roll = replace(make_check_result(level), total_points=points)
        template = ItemTemplate.objects.get(name="Craftable Dagger")
        recipe = CraftingRecipe.objects.get(
            kind=CraftingRecipeKind.ITEM_CREATE, output_item_template=template
        )

        def settled(floor: int | None) -> QualityTier:
            template.minimum_quality_tier = (
                None if floor is None else QualityTier.objects.get(name=LADDER[floor])
            )
            template.save(update_fields=["minimum_quality_tier"])
            return _resolve_outcome_tier(
                kind=CraftingRecipeKind.ITEM_CREATE,
                recipe=recipe,
                crafter_character=crafter,
                check_result=roll,
                staged=StagedCost(action_points=0, anima=0, material_allocations=[]),
                thread_count=0,
            )

        unfloored = LADDER.index(settled(None).name)
        expected = unfloored if minimum is None else max(unfloored, minimum)

        assert settled(minimum).name == LADDER[expected]
