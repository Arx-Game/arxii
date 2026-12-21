"""Layered species: a species that sits on top of another (#5612, ADR-5612).

A Vampire is a layered species. The player picks Vampire and then the species the
character was before, its *base species* (shown to players as "Life Before Undeath").
The character carries both: every trait of the base species and every trait of the
layered one. Colors come from the base species, since a vampire's pallor is a passing
state and not a color picked in creation (owner ruling, 2026-12-20).

``species_layers`` is the one answer to "which species does this character carry".
Every reader that used to walk one species' lineage (gifts, stat bonuses, languages,
codex, eternal youth, form traits) reads it, and ``has_species`` matches either layer, so a
Human Vampire is never Human to one reader and Vampire to another.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.species.models import Species


def species_layers(species: Species | None, base_species: Species | None) -> list[Species]:
    """Every species a character carries: the base lineage, then the species' own.

    The base species comes first because it decides colors: a form trait listed on
    both takes the base species' list (``get_cg_form_options`` reads nearest first).
    A species that is not layered, or a layered one with no base set yet, is its own
    lineage alone. A species never appears twice.
    """
    if species is None:
        return []
    own = species.lineage
    if not species.is_layered or base_species is None:
        return own
    base = base_species.lineage
    seen = {layer.pk for layer in base}
    return [*base, *(layer for layer in own if layer.pk not in seen)]


def layered_display_name(species: Species | None, base_species: Species | None) -> str:
    """The species as a sheet names it: "Human Vampire", or "Cinderi" alone."""
    if species is None:
        return ""
    if species.is_layered and base_species is not None:
        return f"{base_species.name} {species.name}"
    return species.name


def has_eternal_youth(species: Species | None, base_species: Species | None) -> bool:
    """True when any species the character carries keeps eternal youth (#2756, #5612).

    A Vampire is ageless whatever it was before, and an Elf Dhampir is ageless through
    its Elf base even if the Dhampir row is not.
    """
    return any(layer.eternal_youth for layer in species_layers(species, base_species))
