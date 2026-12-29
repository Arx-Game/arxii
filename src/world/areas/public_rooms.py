"""The rooms open to every player: what a map, a search and directions may name (#6062)."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from evennia_extensions.models import RoomProfile
from world.apartments.doors import without_apartments
from world.areas.constants import GridOrigin


def open_rooms() -> QuerySet[RoomProfile]:
    """Public rooms that staff have opened, less story areas and generated apartments.

    A room not opened yet is a draft: not even its name is shown (#5866).
    """
    return (
        without_apartments(RoomProfile.objects.filter(is_public=True, published_at__isnull=False))
        .exclude(area__origin=GridOrigin.STORY)
        .select_related("objectdb", "area")
        .order_by("objectdb__db_key", "pk")
    )


def rooms_named(rooms: QuerySet[RoomProfile], text: str) -> QuerySet[RoomProfile]:
    """The rooms whose name, or whose building or neighborhood, has ``text`` in it."""
    text = text.strip()
    if not text:
        return rooms
    return rooms.filter(Q(objectdb__db_key__icontains=text) | Q(area__name__icontains=text))


def place_label(profile: RoomProfile) -> str:
    """The room's name and the place it is in, which tells two common rooms apart."""
    name = profile.objectdb.db_key
    return f"{name}, {profile.area.name}" if profile.area is not None else name


def rooms_meant(text: str) -> list[RoomProfile]:
    """The open rooms a typed name means: the exact ones, or else every one it is part of."""
    found = list(rooms_named(open_rooms(), text.partition(",")[0]))
    typed = text.strip().lower()
    for exact in (
        [p for p in found if place_label(p).lower() == typed],
        [p for p in found if p.objectdb.db_key.lower() == typed],
        [p for p in found if p.area is not None and p.area.name.lower() == typed],
    ):
        if exact:
            return exact
    return found if "," not in text else []
