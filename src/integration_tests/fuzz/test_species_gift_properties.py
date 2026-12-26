"""Fuzz: what a character's species gives her when she is made (#5697).

The rules come from ``docs/systems/species.md`` and the docstrings of
``world.species.services`` and ``world.species.models.Species``:

    "The species' own grants and its ancestors' inheritable ones" (#1580, #2692). "A layered
        species with a base gives both" lineages, each filtered the same way (#5612).
    Provisioning is "Idempotent": the Minor Gift, a latent level-0 thread at the resonance she
        chose (or, with none chosen, one the gift supports), and a drawback card minted once
        with origin SPECIES at rank 1.
    "A subspecies is charged for a parent's costed grant."
    ``lineage`` is "this species followed by every ancestor, nearest first", and
        ``codex_entries`` drops a species with no entry "rather than contributing a None"
        (#2880).
"""

from __future__ import annotations

from dataclasses import dataclass

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.codex.factories import CodexEntryFactory
from world.conditions.models import ConditionInstance
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.distinctions.types import DistinctionOrigin
from world.magic.constants import AcquisitionOrigin, GiftKind, TargetKind
from world.magic.factories import GiftFactory, ResonanceFactory
from world.magic.models import Thread
from world.magic.models.gifts import CharacterGift
from world.species.factories import SpeciesFactory, SpeciesGiftGrantFactory
from world.species.services import provision_species_gifts, total_species_gift_cost


@dataclass(frozen=True)
class Grant:
    """One gift a species gives."""

    inheritable: bool
    cost: int
    drawback: bool


grants = st.lists(
    st.builds(Grant, inheritable=st.booleans(), cost=st.integers(0, 12), drawback=st.booleans()),
    max_size=2,
)
#: A lineage, the character's own species first: each its grants and whether it has an entry.
lineages = st.lists(st.tuples(grants, st.booleans()), min_size=1, max_size=3)
SHARED, OWN_ONLY = Grant(True, 5, False), Grant(False, 10, True)


class WhatASpeciesGives(HypothesisTestCase):
    @settings(max_examples=30)
    @given(line=lineages, base=lineages, layered=st.booleans(), chosen=st.booleans())
    # A child is given and charged what the parent shares, and nothing the parent keeps.
    @example(
        line=[([], True), ([SHARED, OWN_ONLY], False)],
        base=[([SHARED], True)],
        layered=False,
        chosen=True,
    )
    # A vampire is given both lives; the species itself gets what it keeps from its children.
    @example(
        line=[([OWN_ONLY], True)],
        base=[([SHARED], True), ([SHARED, OWN_ONLY], True)],
        layered=True,
        chosen=False,
    )
    @example(
        line=[([], True), ([], False), ([], True)], base=[([], False)], layered=False, chosen=True
    )
    def test_her_own_grants_and_what_her_ancestors_share_once(
        self,
        line: list[tuple[list[Grant], bool]],
        base: list[tuple[list[Grant], bool]],
        layered: bool,
        chosen: bool,
    ) -> None:
        supported, picked = ResonanceFactory(), ResonanceFactory()
        owed: dict[int, Grant] = {}
        cards: set[int] = set()

        def build(lineage: list[tuple[list[Grant], bool]], *, counts: bool, top: dict):
            species, entries = None, []
            for depth in range(len(lineage) - 1, -1, -1):
                given_here, has_entry = lineage[depth]
                entry = CodexEntryFactory() if has_entry else None
                species = SpeciesFactory(
                    parent=species, codex_entry=entry, **(top if depth == 0 else {})
                )
                if entry is not None:
                    entries.insert(0, entry)
                for grant in given_here:
                    gift = GiftFactory(kind=GiftKind.MINOR)
                    gift.resonances.add(supported)
                    card = DistinctionFactory(max_rank=3) if grant.drawback else None
                    SpeciesGiftGrantFactory(
                        species=species,
                        gift=gift,
                        inheritable=grant.inheritable,
                        cg_point_cost=grant.cost,
                        drawback_distinction=card,
                    )
                    if counts and (depth == 0 or grant.inheritable):
                        owed[gift.pk] = grant
                        if card is not None:
                            cards.add(card.pk)
            return species, entries

        species, entries = build(line, counts=True, top={"is_layered": layered})
        life_before, _entries = build(base, counts=layered, top={})
        assert species.codex_entries == entries

        sheet = CharacterSheetFactory(species=species, base_species=life_before)
        for _finalized_twice in range(2):
            provision_species_gifts(sheet, resonances=[picked] if chosen else [])

        held = CharacterGift.objects.filter(character=sheet)
        assert sorted(held.values_list("gift_id", flat=True)) == sorted(owed)
        assert {gift.origin for gift in held} <= {AcquisitionOrigin.SPECIES_GRANT}
        threads = Thread.objects.filter(owner=sheet, target_kind=TargetKind.GIFT)
        assert sorted(threads.values_list("target_gift_id", flat=True)) == sorted(owed)
        assert all(
            (thread.level, thread.resonance) == (0, picked if chosen else supported)
            for thread in threads
        )
        drawbacks = CharacterDistinction.objects.filter(character=sheet)
        assert sorted(drawbacks.values_list("distinction_id", "origin", "rank")) == sorted(
            (card, DistinctionOrigin.SPECIES, 1) for card in cards
        )
        # No grant here names a condition, so none is laid on her.
        assert not ConditionInstance.objects.filter(target=sheet.character).exists()
        assert total_species_gift_cost(species, life_before) == sum(
            grant.cost for grant in owed.values()
        )

    def test_a_character_with_no_species_is_given_nothing(self) -> None:
        sheet = CharacterSheetFactory(species=None)

        assert provision_species_gifts(sheet) == []
        assert not CharacterGift.objects.filter(character=sheet).exists()
