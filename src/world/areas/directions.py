"""Directions to a place (#6062): the way is shown, and the player takes every step.

Nothing here moves anybody. A character's directions live on ``ndb`` while they are played.
Each move takes a step off the path, or finds a new one when they turned off it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING

from world.areas.positioning.travel import find_route

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass(frozen=True)
class Step:
    """One exit to take, and the room it leads to."""

    exit_id: int
    exit_name: str
    room_id: int


@dataclass(frozen=True)
class Directions:
    """The way to one room from where the character stands. No steps: no way from here."""

    destination_id: int
    destination: str
    steps: tuple[Step, ...]

    @property
    def line(self) -> str:
        if not self.steps:
            return f"Directions to {self.destination}: no clear public path from here."
        left = len(self.steps)
        rooms = "1 room" if left == 1 else f"{left} rooms"
        return f"Directions to {self.destination}: |w{self.steps[0].exit_name}|n ({rooms} away)."


def _steps(here: ObjectDB, goal_id: int) -> tuple[Step, ...]:
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    goal = ObjectDB.objects.filter(pk=goal_id).first()
    route = find_route(here, goal) if goal is not None else None
    return tuple(
        Step(exit_obj.pk, exit_obj.db_key, exit_obj.db_destination_id) for exit_obj in route or ()
    )


def current_directions(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever is walking, a sheet or not
) -> Directions | None:
    return character.ndb.directions


def start_directions(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever is walking, a sheet or not
    destination: ObjectDB,
) -> Directions | None:
    """Guide ``character`` to ``destination``; None when no path leads there.

    Directions to somewhere else are kept then. Ones to the same place are put away, since
    the way they show has closed.
    """
    steps = _steps(character.location, destination.pk)
    if not steps:
        following = current_directions(character)
        if following is not None and following.destination_id == destination.pk:
            stop_directions(character)
        return None
    directions = Directions(destination.pk, destination.db_key, steps)
    character.ndb.directions = directions
    return directions


def stop_directions(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever is walking, a sheet or not
) -> None:
    # Deleted, not blanked: Evennia keeps an object with any ``ndb`` value in its cache.
    del character.ndb.directions


def follow_directions(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever is walking, a sheet or not
) -> str:
    """Bring the directions up to the room the character just entered; the line to tell them."""
    directions = current_directions(character)
    here = character.location
    if directions is None or here is None:
        return ""
    if here.pk == directions.destination_id:
        stop_directions(character)
        return f"You have arrived: {directions.destination}."
    if directions.steps and directions.steps[0].room_id == here.pk:
        steps = directions.steps[1:]
    else:
        steps = _steps(here, directions.destination_id)
    directions = replace(directions, steps=steps)
    character.ndb.directions = directions
    return directions.line


def directions_payload(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever is walking, a sheet or not
) -> dict | None:
    """What the page draws: the destination, and each exit still to take."""
    directions = current_directions(character)
    return asdict(directions) if directions is not None else None
