"""Service helpers for Evennia exits (#2175)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from evennia_extensions.constants import ExitKind, RoomEnclosure
from evennia_extensions.models import ExitProfile

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


#: Map a base room enclosure to the next-less-sheltered level when a window is open.
#: Sealed rooms ignore open windows; open-air rooms cannot get more open.
_ENCLOSURE_DOWNGRADE: dict[RoomEnclosure, RoomEnclosure] = {
    RoomEnclosure.SEALED: RoomEnclosure.SEALED,
    RoomEnclosure.WALLED: RoomEnclosure.ROOFED,
    RoomEnclosure.ROOFED: RoomEnclosure.OPEN_AIR,
    RoomEnclosure.OPEN_AIR: RoomEnclosure.OPEN_AIR,
}


def is_window(exit_obj: ObjectDB) -> bool:
    """Return True if the exit is a window."""
    profile = ExitProfile.get_or_create_for_exit(exit_obj)
    return profile.exit_kind == ExitKind.WINDOW


def set_window_open(exit_obj: ObjectDB, is_open: bool) -> None:
    """Set a window's open/closed state. No-op if the exit is not a window."""
    profile = ExitProfile.get_or_create_for_exit(exit_obj)
    if profile.exit_kind != ExitKind.WINDOW:
        return
    profile.is_open = is_open
    profile.save(update_fields=["is_open"])


def profile_of(exit_obj: ObjectDB) -> ExitProfile | None:
    """The exit's profile, or None for an exit with none.

    Read through the reverse accessor, which the shared exit object keeps (a missing row too),
    so a repeat read costs no query.
    """
    try:
        return exit_obj.exit_profile
    except ExitProfile.DoesNotExist:
        return None


def _on_the_street(room: ObjectDB | None) -> bool:  # noqa: OBJECTDB_PARAM - any room
    """Whether the room is outdoors and not part of a building, whose garden has gates."""
    from world.areas.constants import AreaLevel  # noqa: PLC0415

    profile = None if room is None else room.room_profile_or_none
    if profile is None or not profile.is_outdoor:
        return False
    return profile.area is None or profile.area.level > AreaLevel.BUILDING


def _set_on_the_way_back(exit_obj: ObjectDB) -> list[str]:
    """The kinds stored on the exits that lead back from where ``exit_obj`` goes."""
    here = exit_obj.location
    back = [each for each in exit_obj.destination.contents if each.destination == here]
    return [profile.exit_kind for each in back if (profile := profile_of(each)) is not None]


def default_exit_kind(exit_obj: ObjectDB, set_back: Iterable[str] | None = None) -> ExitKind:
    """What an exit nobody has set is: an open way between two streets, else a door (#6091).

    A street whose way back was set to a door or a window has a door on this side too.
    ``set_back`` is the kinds stored on the way back, for a caller that has read many at once.
    """
    if not (_on_the_street(exit_obj.location) and _on_the_street(exit_obj.destination)):
        return ExitKind.DOOR
    if set_back is None:
        set_back = _set_on_the_way_back(exit_obj)
    shut = any(kind != ExitKind.OPEN_WAY for kind in set_back)
    return ExitKind.DOOR if shut else ExitKind.OPEN_WAY


def exit_kind_of(exit_obj: ObjectDB, set_back: Iterable[str] | None = None) -> str:
    """The exit's kind, as staff set it or as it is by default (``default_exit_kind``)."""
    profile = profile_of(exit_obj)
    return default_exit_kind(exit_obj, set_back) if profile is None else profile.exit_kind


def is_open_way(exit_obj: ObjectDB) -> bool:
    """Whether the exit has nothing in it to knock on, lock or bar."""
    return exit_kind_of(exit_obj) == ExitKind.OPEN_WAY


def is_locked(exit_obj: ObjectDB) -> bool:
    """Whether the exit is locked (#5350): the lock is a column on its profile."""
    profile = profile_of(exit_obj)
    return profile is not None and profile.is_locked


def set_locked(exit_obj: ObjectDB, locked: bool) -> None:
    """Lock or unlock the exit. Its lock's level is left as it was.

    The previous release kept the lock in a ``locked`` Attribute, and a later migration copies
    any true one onto the column again. So a write here deletes that Attribute, or an exit
    unlocked in between would be locked again by the cleanup (ADR-5350-H).
    """
    profile = ExitProfile.get_or_create_for_exit(exit_obj)
    profile.is_locked = locked
    profile.save(update_fields=["is_locked"])
    exit_obj.attributes.remove("locked")


def effective_enclosure_for_room(room_obj: ObjectDB) -> RoomEnclosure:
    """Return the room's effective enclosure, treating open windows as a breach.

    A single open window in the room downgrades the base enclosure by one step
    for weather-axis sheltering. Temperature axes (COLD/HEAT) are unaffected
    separately; callers use this value only for the weather-axis gate.
    """
    try:
        room_profile = room_obj.room_profile
    except AttributeError:
        room_profile = None
    base = room_profile.enclosure if room_profile else RoomEnclosure.OPEN_AIR
    try:
        exits = room_obj.exits
    except AttributeError:
        exits = []
    for exit_obj in exits:
        profile = profile_of(exit_obj)
        if profile and profile.exit_kind == ExitKind.WINDOW and profile.is_open:
            return _ENCLOSURE_DOWNGRADE[base]
    return base
