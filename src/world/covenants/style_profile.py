"""How a combat style attacks and defends, as the pages that show a style read it (#4921).

Character creation's style step and the character sheet both show a style's weapon kinds
(its attack profile) and armor kinds (its defense profile) by their ``GearArchetype``
labels, in that enum's order. Creation never shows its vows, and the Sphinx is where a player
learns which vows a style suits; only the character sheet names them (``vow_names``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, TypedDict

from world.items.constants import ARMOR_ARCHETYPES, WEAPON_ARCHETYPES, GearArchetype

if TYPE_CHECKING:
    from world.covenants.models import CombatStyle
    from world.magic.models import Tradition

#: What the sheet shows for a style ticked "Works with every vow".
EVERY_VOW = "Every vow"


class GearKindLabel(TypedDict):
    """One weapon or armor kind: its stored value and its label."""

    value: str
    label: str


def _kinds(held: Iterable[str], wanted: frozenset[str]) -> list[GearKindLabel]:
    held_set = set(held)
    return [
        GearKindLabel(value=value, label=str(label))
        for value, label in GearArchetype.choices
        if value in held_set and value in wanted
    ]


def weapon_kinds(held: Iterable[str]) -> list[GearKindLabel]:
    """The weapon kinds among a style's gear kinds ``held``."""
    return _kinds(held, WEAPON_ARCHETYPES)


def armor_kinds(held: Iterable[str]) -> list[GearKindLabel]:
    """The armor kinds among a style's gear kinds ``held``."""
    return _kinds(held, ARMOR_ARCHETYPES)


def vow_names(style: CombatStyle) -> list[str]:
    """The vows the sheet names for ``style``, in name order; one line when it is every vow."""
    if style.works_with_all_vows:
        return [EVERY_VOW]
    return list(style.compatible_roles.order_by("name").values_list("name", flat=True))


def teaching_tradition_name(style: CombatStyle, own: Tradition | None) -> str | None:
    """The Tradition the sheet names as teaching ``style``: ``own``, the character's, when it
    teaches the style, else the first listed one. ``None`` when there is none to name."""
    if style.taught_by_all:
        return own.name if own is not None else None
    listed = list(style.taught_by.order_by("sort_order", "name"))
    if own is not None and own in listed:
        return own.name
    return listed[0].name if listed else None
