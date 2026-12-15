"""Fuzz: a carried item gives its capability, and the read of it is cached (#4445).

The approved spec's rules, in its words:

- "Carrying the item in inventory is enough. It need not be held or worn." A bag she carries
  counts as carried, bags in bags included; an item on the floor gives nothing.
- "Two of the same kind count once": a grant on a kind of item counts once, at the best
  item's value, and that value is the grant's times the item's quality multiplier.
- "Both oracles count it": the agency oracle adds the best item value per capability, the
  same number the availability oracle reports.
- "Everything is cached, and a repeat read makes zero queries. Inventory changes clear the
  cache."

The oracle works in whole percents and ``fractions.Fraction`` and reads the database rows
itself, so it shares no arithmetic and no cache with the code.
"""

from __future__ import annotations

from fractions import Fraction

from django.db import connection
from django.test.utils import CaptureQueriesContext
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from flows.object_states.item_state import ItemState
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.inventory import drop, pick_up, put_in, take_out
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.conditions.factories import CapabilityTypeFactory
from world.conditions.services import get_effective_capability_value
from world.items.exceptions import InventoryError
from world.items.factories import (
    ItemCapabilityGrantFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    QualityTierFactory,
)
from world.items.models import ItemInstance
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.services import get_capability_sources_for_character, item_capability_values

#: Per kind of item: (capability index, authored value) for each grant on the kind.
KIND_GRANTS: list[list[tuple[int, int]]] = [[(0, 4)], [(0, 6), (1, 3)], [(1, 1)], []]
#: Quality multipliers in whole percents; None is an item with no tier.
QUALITY_PERCENTS: list[int | None] = [None, 100, 150, 50, 125]
PLACES = ["hand", "bag", "bag in bag", "floor"]

items = st.lists(
    st.tuples(
        st.integers(0, len(KIND_GRANTS) - 1),
        st.integers(0, len(QUALITY_PERCENTS) - 1),
        st.sampled_from(PLACES),
        st.integers(0, 5),  # this one item's own grant on capability 1; 0 is none
    ),
    max_size=6,
)


def scaled(value: int, percent: int | None) -> int:
    """A kind's grant on an item of ``percent`` quality: the value times the multiplier,
    rounded as weapon damage rounds (to the nearest, a half to the even number)."""
    if percent is None:
        return value
    return round(Fraction(value * percent, 100))


class _AWorld(HypothesisTestCase):
    """A character in a room, two capabilities and four kinds of item, built per example."""

    def build(self) -> None:
        flush_cache()
        seed_doubling_ladder()
        self.room = ObjectDBFactory(db_key="Cellar", db_typeclass_path="typeclasses.rooms.Room")
        self.character = CharacterFactory(db_key="Ysmay", location=self.room)
        CharacterSheetFactory(character=self.character)
        self.capabilities = [
            CapabilityTypeFactory(name=f"<capability {n}>", innate_level_tenths=0) for n in range(2)
        ]
        self.kinds = []
        for index, grants in enumerate(KIND_GRANTS):
            kind = ItemTemplateFactory(name=f"<kind {index}>")
            for capability, value in grants:
                ItemCapabilityGrantFactory(
                    item_template=kind, capability=self.capabilities[capability], value=value
                )
            self.kinds.append(kind)
        self.tiers = [
            None
            if percent is None
            else QualityTierFactory(name=f"<tier {percent}>", stat_multiplier=percent / 100)
            for percent in QUALITY_PERCENTS
        ]
        bag_kind = ItemTemplateFactory(name="<bag>", is_container=True)
        self.bag = self.item(bag_kind, None, location=self.character)
        self.inner_bag = self.item(bag_kind, None, location=self.bag.game_object, inside=self.bag)

    def item(self, kind, tier, *, location, inside=None) -> ItemInstance:
        return ItemInstanceFactory(
            template=kind,
            quality_tier=tier,
            game_object=ObjectDBFactory(db_key=kind.name, location=location),
            contained_in=inside,
            holder_character_sheet=self.character.sheet_data,
        )

    def expected(self) -> dict[tuple[str, int, int], int]:
        """Each (owner, owner pk, capability index) to its best value, from the rows: what
        lies in her hands, in her bag, or in the bag in her bag."""
        carried = {
            row.pk: row
            for row in ItemInstance.objects.filter(game_object__db_location=self.character)
        }
        frontier = list(carried)
        while frontier:
            inner = list(ItemInstance.objects.filter(contained_in_id__in=frontier))
            frontier = [row.pk for row in inner if row.pk not in carried]
            carried.update({row.pk: row for row in inner})
        capability_index = {cap.pk: n for n, cap in enumerate(self.capabilities)}
        best: dict[tuple[str, int, int], int] = {}
        for row in carried.values():
            percent = (
                None
                if row.quality_tier_id is None
                else QUALITY_PERCENTS[
                    [t.pk if t else None for t in self.tiers].index(row.quality_tier_id)
                ]
            )
            for grant in row.template.capability_grants.all():
                key = ("kind", row.template_id, capability_index[grant.capability_id])
                best[key] = max(best.get(key, 0), scaled(grant.value, percent))
            for grant in row.capability_grants.all():
                key = ("item", row.pk, capability_index[grant.capability_id])
                best[key] = max(best.get(key, 0), grant.value)
        return {key: value for key, value in best.items() if value > 0}

    def best_per_capability(self) -> dict[int, int]:
        values: dict[int, int] = {}
        for (_owner, _pk, capability), value in self.expected().items():
            pk = self.capabilities[capability].pk
            values[pk] = max(values.get(pk, 0), value)
        return values


class WhatSheCarriesIsWhatSheHas(_AWorld):
    @settings(max_examples=40, deadline=None)
    @given(drawn=items)
    def test_carried_items_give_their_best_value_and_both_oracles_agree(
        self, drawn: list[tuple[int, int, str, int]]
    ) -> None:
        self.build()
        for kind, quality, place, own in drawn:
            location, inside = {
                "hand": (self.character, None),
                "bag": (self.bag.game_object, self.bag),
                "bag in bag": (self.inner_bag.game_object, self.inner_bag),
                "floor": (self.room, None),
            }[place]
            row = self.item(self.kinds[kind], self.tiers[quality], location=location, inside=inside)
            if own:
                ItemCapabilityGrantFactory(
                    item_instance=row,
                    item_template=None,
                    capability=self.capabilities[1],
                    value=own,
                )

        sources = [
            source
            for source in get_capability_sources_for_character(self.character)
            if source.source_type == CapabilitySourceType.ITEM
        ]
        expected = self.expected()

        assert len(sources) == len(expected)
        assert sorted(source.value for source in sources) == sorted(expected.values())
        best = self.best_per_capability()
        assert item_capability_values(self.character) == best
        for capability in self.capabilities:
            assert get_effective_capability_value(
                self.character.sheet_data, capability
            ) == best.get(capability.pk, 0)


#: One inventory change: pick an item up off the floor, drop it, put it in her bag, take it
#: out. A change the game refuses (dropping what she does not hold) changes nothing.
changes = st.lists(
    st.tuples(st.sampled_from(["pick up", "drop", "bag", "unbag"]), st.integers(0, 3)),
    min_size=1,
    max_size=10,
)


class TheCachedReadFollowsEveryInventoryChange(_AWorld):
    @settings(max_examples=30, deadline=None)
    @given(sequence=changes)
    def test_after_every_change(self, sequence: list[tuple[str, int]]) -> None:
        self.build()
        things = [
            self.item(self.kinds[n % len(self.kinds)], self.tiers[n], location=self.room)
            for n in range(4)
        ]
        for thing in things:
            thing.holder_character_sheet = None
            thing.save(update_fields=["holder_character_sheet"])

        for change, which in sequence:
            sdm = SceneDataManager()
            actor = sdm.initialize_state_for_object(self.character)
            thing = ItemState(things[which], context=sdm)
            try:
                if change == "pick up":
                    pick_up(actor, thing)
                elif change == "drop":
                    drop(actor, thing)
                elif change == "bag":
                    put_in(actor, thing, ItemState(self.bag, context=sdm))
                else:
                    take_out(actor, thing)
            except InventoryError:
                pass

            assert item_capability_values(self.character) == self.best_per_capability()
            with CaptureQueriesContext(connection) as repeat:
                item_capability_values(self.character)
            assert len(repeat.captured_queries) == 0, repeat.captured_queries
