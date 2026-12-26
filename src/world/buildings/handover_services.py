"""Handing a building to its owner: the deed and the way in (#5766).

A building that a character is granted, builds or buys passes through ``hand_over_building``,
so nobody owns a place they cannot build in or walk to. The deed is the ``LocationOwnership``
of its area, beside ``Building.owner_persona``. The way in is an exit pair between a street of
its ward and its entry room. A street is a public outdoor room that is live in the world and part
of no building. A building in a ward without one waits, and opens when staff make, move in or
publish a street there (``open_waiting_ways_in``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet

from evennia_extensions.models import RoomProfile
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.grid_services import create_exit_pair
from world.areas.services import area_subtree_pks, containing_areas
from world.buildings.models import Building
from world.locations.models import LocationOwnership

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.areas.models import Area
    from world.scenes.models import Persona

_EXIT_TYPECLASS = "typeclasses.exits.Exit"
WAY_OUT_NAME = "out"


@transaction.atomic
def hand_over_building(building: Building, persona: Persona, *, notes: str) -> None:
    """Give ``persona`` the deed to ``building``, and give the building a way in.

    ``LocationOwnership`` of the area gates every building command, and
    ``Building.owner_persona`` is what upkeep and prestige read, so the two move together. Any
    earlier owner's deed ends.
    """
    from world.locations.services import transfer_ownership  # noqa: PLC0415

    transfer_ownership(area=building.area, to_persona=persona, notes=notes)
    set_building_owner(building, persona)
    open_way_in(building)


def set_building_owner(building: Building, persona: Persona | None) -> None:
    """Record who owns ``building`` (None for an organization) and count both owners again.

    The building's own prestige goes with it (#5829). The deed is the caller's.
    """
    from world.buildings.polish_services import (  # noqa: PLC0415
        recompute_persona_prestige_from_dwellings,
    )

    earlier = building.owner_persona
    building.owner_persona = persona
    building.save(update_fields=["owner_persona"])
    for owner in (earlier, persona):
        if owner is not None:
            recompute_persona_prestige_from_dwellings(owner)


def ways_in(area_id: int | OuterRef) -> QuerySet[ObjectDB]:
    """The exits that lead into the building of area ``area_id`` from outside it."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return ObjectDB.objects.filter(
        db_typeclass_path=_EXIT_TYPECLASS,
        db_location__isnull=False,
        db_destination__room_profile__area_id=area_id,
    ).exclude(db_location__room_profile__area_id=area_id)


@transaction.atomic
def open_way_in(building: Building) -> None:
    """Join ``building`` to a street of its ward, unless something already leads into it.

    Does nothing when the ward has no street yet. The exit takes the name of the building's
    kind, with a number when the street already uses that name. The building's row is locked
    first, so two calls at once make one way in.
    """
    Building.objects.select_for_update(of=("self",)).filter(pk=building.pk).first()
    from world.apartments.services import forget_objects  # noqa: PLC0415

    entry = building.entry_room
    if entry is None or ways_in(building.area_id).exists():
        return
    street = _street_for(building)
    if street is None:
        return
    pair = create_exit_pair(
        name=_unused_exit_name(street, building.kind.name),
        aliases=(),
        reverse_name=_unused_exit_name(entry, WAY_OUT_NAME),
        reverse_aliases=(),
        room_a=street.objectdb,
        room_b=entry.objectdb,
    )
    # A creation that fails after this would leave the door in the street (no-op elsewhere).
    forget_objects(*pair)


def open_waiting_ways_in(area: Area | None) -> None:
    """Open the owned buildings around ``area`` that no exit leads into.

    Called after staff change what streets there are: a room published, made outdoor or
    public, moved or removed, or an area put under another. A building nobody owns stays shut.
    """
    around = [each.pk for each in containing_areas(area)]
    if not around:
        return
    owned = LocationOwnership.objects.filter(area_id=OuterRef("area_id"), ended_at__isnull=True)
    waiting = Building.objects.filter(
        Q(area__parent_id__in=around) | Q(area_id__in=around),
        ~Exists(ways_in(OuterRef("area_id"))),
        Exists(owned),
        entry_room__isnull=False,
    )
    for building in waiting.select_related("area__parent", "entry_room", "kind").order_by("pk"):
        open_way_in(building)


def _streets() -> QuerySet[RoomProfile]:
    """The public outdoor rooms that are live in the world and part of no building."""
    return RoomProfile.objects.filter(
        is_outdoor=True,
        is_public=True,
        published_at__isnull=False,
        area__level__gt=AreaLevel.BUILDING,
    ).exclude(area__origin=GridOrigin.STORY)


def _street_for(building: Building) -> RoomProfile | None:
    """The street ``building`` opens on: one of the ward's own rooms first, then the oldest.

    The row is locked, so two houses finished at the same moment do not pick the same name.
    """
    ward = building.area.parent
    if ward is None:
        return None
    return (
        _streets()
        .filter(area_id__in=area_subtree_pks(ward))
        .select_for_update(of=("self",))
        .order_by("-area__level", "pk")
        .first()
    )


def _unused_exit_name(room_profile: RoomProfile, name: str) -> str:
    """``name``, or the first of "name 2", "name 3"... that no exit of the room answers to."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    taken: set[str] = set()
    for key, tag in ObjectDB.objects.filter(
        db_typeclass_path=_EXIT_TYPECLASS, db_location_id=room_profile.pk
    ).values_list("db_key", "db_tags__db_key"):
        taken.update(word.casefold() for word in (key, tag) if word)
    candidate, number = name, 1
    while candidate.casefold() in taken:
        number += 1
        candidate = f"{name} {number}"
    return candidate
