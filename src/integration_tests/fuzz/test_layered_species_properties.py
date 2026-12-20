"""Properties: a vampire carries two species, and its children follow it (#5612).

The rules, from the maintainer's rulings on #5612 (2026-12-20):

- A vampire gets "all the cinderi and vampire traits both": every species in the base
  species' line and in the layered species' line is carried, each once.
- "normally a vampire/dhampir just use the default fields for their parent species":
  the base species' line comes first, so a trait both lines list takes the base
  species' colors.
- Eternal youth holds when any carried species has it.
- "any biological child is a dhampir ... *if* they are the dominant line" and "it always
  follows the dominant parent": a dominant vampire parent's child carries that parent's
  base species, and the child's living species is matched against it.
- A vampire parent who is not dominant passes what a living parent of their base
  species would.

The oracle is written from those sentences over random species trees, not from
``species_layers``' own code.
"""

from __future__ import annotations

from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st

from world.roster.services.heredity import ParentLine, derivable_species
from world.species.layers import has_eternal_youth, layered_display_name, species_layers
from world.species.models import Species

_COUNTER = iter(range(1, 10**9))


def _species(*, parent: Species | None = None, layered: bool = False, ageless: bool = False):
    pk = next(_COUNTER)
    return Species(pk=pk, name=f"S{pk}", parent=parent, is_layered=layered, eternal_youth=ageless)


@st.composite
def lines_of(draw, *, layered: bool) -> list[Species]:
    """A species with up to two ancestors, nearest first; only the top may be layered."""
    depth = draw(st.integers(min_value=0, max_value=2))
    ageless = draw(st.lists(st.booleans(), min_size=depth + 1, max_size=depth + 1))
    parent = None
    chain: list[Species] = []
    for index in range(depth, -1, -1):
        node = _species(parent=parent, layered=layered and index == 0, ageless=ageless[index])
        chain.insert(0, node)
        parent = node
    return chain


class ASpeciesCarriesBothLayers(SimpleTestCase):
    @settings(max_examples=200, deadline=None)
    @given(lines_of(layered=True), lines_of(layered=False))
    def test_a_vampire_carries_every_species_of_both_lines_once_base_first(self, top, base):
        layers = species_layers(top[0], base[0])
        self.assertEqual(layers[: len(base)], base)
        self.assertEqual({s.pk for s in layers}, {s.pk for s in top + base})
        self.assertEqual(len(layers), len({s.pk for s in layers}))
        self.assertEqual(
            has_eternal_youth(top[0], base[0]), any(s.eternal_youth for s in top + base)
        )
        self.assertEqual(layered_display_name(top[0], base[0]), f"{base[0].name} {top[0].name}")

    @settings(max_examples=100, deadline=None)
    @given(lines_of(layered=False), lines_of(layered=False))
    def test_a_species_that_is_not_layered_is_its_own_line_alone(self, own, other):
        self.assertEqual(species_layers(own[0], other[0]), own)
        self.assertEqual(layered_display_name(own[0], other[0]), own[0].name)

    @settings(max_examples=100, deadline=None)
    @given(lines_of(layered=True))
    def test_a_vampire_with_no_life_chosen_yet_is_its_own_line(self, top):
        self.assertEqual(species_layers(top[0], None), top)


class AVampireParentPassesTheirBaseByBlood(SimpleTestCase):
    @settings(max_examples=200, deadline=None)
    @given(st.booleans(), st.booleans())
    def test_the_child_follows_the_dominant_parent(self, mother_is_vampire, father_is_vampire):
        vampire = _species(layered=True)
        human, cinderi, sireni = _species(), _species(), _species()
        mother = ParentLine(
            kinsperson=None,
            species=vampire if mother_is_vampire else human,
            base_species=human if mother_is_vampire else None,
            band=None,
            is_dominant_role=True,
        )
        father = ParentLine(
            kinsperson=None,
            species=vampire if father_is_vampire else cinderi,
            base_species=cinderi if father_is_vampire else None,
            band=None,
            is_dominant_role=False,
        )
        derivation = derivable_species([mother, father], fallback_maternal=sireni)

        # The mother is matched by the species she was born as, whatever she is now.
        self.assertEqual(derivation.allowed[0], human)
        self.assertEqual(derivation.born_layered_base, human if mother_is_vampire else None)
        # A father who is not dominant never makes the child a dhampir.
        self.assertEqual(father.living_species, cinderi)
