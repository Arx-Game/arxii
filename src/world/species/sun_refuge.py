"""Sun refuge search + auto-flee (#2846).

``find_sun_refuge`` walks the exit graph (the ``travel.find_route`` bulk-ORM
pattern) for the nearest room where *shade alone* zeroes the character's sun
exposure — indoors, or deep authored shadow. Clothing/magic deliberately don't
count: a refuge must be safe even if the character is nude and unwarded.
Non-public rooms (``room_is_publicly_listed``) win ties at equal depth — the
instinct is to hide somewhere private, per the #2846 spec.

``flee_to_sun_refuge`` performs the retreat: an IC event, narrated in both
rooms, never a silent teleport. Skips characters locked in active combat —
combat's own flee rules govern there. With no reachable refuge it returns
False and the guarded abandonment pool (ADR-0049) remains the backstop.
"""

from __future__ import annotations

from world.species.sun_constants import SUN_REFUGE_MAX_DEPTH


def find_sun_refuge(character, *, max_depth: int = SUN_REFUGE_MAX_DEPTH):
    """Nearest reachable room whose shade-only sun exposure is zero, or None.

    Breadth-first over exits from the character's location. Among refuges at
    the same (minimal) depth, a non-publicly-listed room wins.
    """
    origin = character.location
    if origin is None:
        return None
    visited: set[int] = {origin.pk}
    frontier: list[int] = [origin.pk]
    for _depth in range(max_depth):
        if not frontier:
            break
        frontier, candidates = _expand_frontier(character, frontier, visited)
        refuge = _preferred_refuge(candidates)
        if refuge is not None:
            return refuge
    return None


def _expand_frontier(character, frontier: list[int], visited: set[int]):
    """One BFS step: the next frontier's room pks, plus any refuges found in it.

    ``visited`` is mutated in place, so a room is only ever considered once.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    exits = (
        ObjectDB.objects.filter(db_location_id__in=frontier, db_destination__isnull=False)
        .exclude(exit_profile__search_level__isnull=False)  # never through a secret exit (#6300)
        .select_related("db_destination")
    )
    next_frontier: list[int] = []
    candidates = []
    for exit_obj in exits:
        dest = exit_obj.db_destination
        if dest.pk in visited:
            continue
        visited.add(dest.pk)
        next_frontier.append(dest.pk)
        if _shade_only_safe(character, dest):
            candidates.append(dest)
    return next_frontier, candidates


def _preferred_refuge(candidates: list):
    """The best refuge among equal-depth candidates: a private room, else the first."""
    from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415

    if not candidates:
        return None
    for room in candidates:
        if not room_is_publicly_listed(room):
            return room
    return candidates[0]


def _shade_only_safe(character, room) -> bool:
    """Whether *room* zeroes the character's sun exposure by shade/roof alone."""
    from world.species.sun_exposure import _base_sunlight, _shade_value  # noqa: PLC0415

    base = _base_sunlight(room)
    if base <= 0:
        return True
    return _shade_value(character, room) >= base


def flee_to_sun_refuge(character) -> bool:
    """Retreat the character to the nearest sun refuge. Returns True on success.

    Narrated as the character's survival instinct — an IC event. The movement
    hook re-reconciles exposure at the destination, clearing (or downgrading)
    the condition there.
    """
    if _in_active_combat(character):
        return False
    refuge = find_sun_refuge(character)
    if refuge is None:
        return False
    origin = character.location
    if origin is not None:
        origin.msg_contents(
            "{name} recoils from the burning light and retreats to cover.",
            mapping={"name": character},
        )
    character.msg(
        "|ySearing light overwhelms you — instinct takes over and you retreat "
        "to the nearest shelter.|n"
    )
    moved = character.move_to(refuge, quiet=False)
    return bool(moved)


def _in_active_combat(character) -> bool:
    """Whether the character fights in a combat that goes on. Whoever left it does not (#5712)."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        sheet = character.character_sheet
    except (AttributeError, ObjectDoesNotExist):
        return False
    if sheet is None:
        return False
    return any(seat.encounter.completed_at is None for seat in sheet.cached_combat_participations)
