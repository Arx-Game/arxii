"""What a mission and its options are about, as the kept lists the kindling read uses (#5642)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia_extensions.cached_property import pop_cached_rows

if TYPE_CHECKING:
    from world.missions.models import MissionOption, MissionTemplate


def forget_themes(owner: MissionTemplate | MissionOption) -> None:
    """Drop the kept list of ``owner``'s themes, after a write to its ``themes``.

    Every writer of ``MissionTemplate.themes`` or ``MissionOption.themes`` calls it with the
    row it wrote, since a many-to-many write calls no ``save()`` of the owner.
    """
    pop_cached_rows(type(owner), owner.pk, "cached_themes")
