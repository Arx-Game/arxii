"""How a combat style attacks and defends, as the pages that show a style read it (#4921).

The character sheet and the list a player picks from show a style's weapon kinds
(its attack profile) and armor kinds (its defense profile) by their ``GearArchetype``
labels, in that enum's order.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, TypedDict

from world.items.constants import ARMOR_ARCHETYPES, WEAPON_ARCHETYPES, GearArchetype

if TYPE_CHECKING:
    from world.covenants.models import CombatStyle


class GearKindLabel(TypedDict):
    """One weapon or armor kind: its stored value and its label."""

    value: str
    label: str


class VowLabel(TypedDict):
    """One vow a style works with: its ``CovenantRole`` pk and name."""

    id: int
    name: str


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


def style_vows(style: CombatStyle) -> list[VowLabel]:
    """The vows one style works with, in name order."""
    return [
        VowLabel(id=pk, name=name)
        for pk, name in style.compatible_roles.order_by("name").values_list("pk", "name")
    ]


def vows_by_style() -> dict[int, list[VowLabel]]:
    """The vows each style works with, in name order, keyed by style pk."""
    from world.covenants.models import CombatStyle  # noqa: PLC0415

    vows: dict[int, list[VowLabel]] = defaultdict(list)
    for style_id, vow_id, name in (
        CombatStyle.objects.filter(compatible_roles__isnull=False)
        .order_by("compatible_roles__name")
        .values_list("pk", "compatible_roles", "compatible_roles__name")
    ):
        vows[style_id].append(VowLabel(id=vow_id, name=name))
    return vows
