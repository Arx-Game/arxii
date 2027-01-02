"""Expulsion service (#2989) — the unresistable OOC soft gate.

A room owner shows a disruptive character out: moved outside through an
exit, and BARRED from re-entry until the owner lifts it. Per the ratified
#2989 amendments this is a consent/disruption valve, NOT a combat surface —
no check, no roll, no prerequisite bypass, regardless of the target's
character power. Authorization is owner-only
(``IsRoomOwnerPrerequisite`` on ``ExpelCharacterAction``); a posted
SERVANT/DOORMAN NPC is narration only (``_escort_name`` below names them as
the one doing the physical escorting when one is on duty) — it is not a
distinct authorization path. Guards and doormen matter most against future
NPC antagonism; this ships the assignment surfaces and the expulsion valve
now, without pre-building anything speculative for that future combat
surface.

Entry enforcement (the re-entry bar) is pre-traversal, so a barred character
never lands in the room at all — checked at every commit-a-move seam:
``flows.service_functions.movement.check_exit_traversal`` (ordinary exits),
``world.magic.services.portal_travel.perform_portal_travel``
(``TravelAction``), and ``actions.definitions.movement.HomeAction`` (the
``home`` command, in case a barred character's declared home is the room they
were shown out of).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from evennia_extensions.services.exits import is_secret
from world.npc_services.models import AssignmentRole, ExpulsionBar

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona


def _escort(room: ObjectDB, *, fallback: ObjectDB) -> ObjectDB | str:
    """The active SERVANT's name in ``room``, else ``fallback`` (the owner themself).

    Narrates the escort as the household's servant when one is posted
    (pampering-precedent naming, mirrors ``guard_services``/``doorman_services``),
    else falls back to the owner acting directly.
    """
    from world.areas.services import get_room_profile  # noqa: PLC0415

    profile = get_room_profile(room)
    if profile is None:
        return fallback
    servant = next(
        (
            row
            for row in profile.cached_npc_assignments
            if row.assignment_role == AssignmentRole.SERVANT
        ),
        None,
    )
    return servant.get_active_target_name() if servant else fallback


def _worn_face(sheet: CharacterSheet) -> Persona | None:
    """The face ``sheet`` wears now, or None for a sheet with no persona."""
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def _leaves_building(exit_obj: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - an exit has no model
    """Whether ``exit_obj`` leads from a room of a building to a place outside it."""
    from world.areas.constants import AreaLevel  # noqa: PLC0415

    here = exit_obj.location.room_profile_or_none
    if here is None or here.area is None or here.area.level != AreaLevel.BUILDING:
        return False
    destination = exit_obj.destination
    there = destination.room_profile_or_none if destination is not None else None
    return there is not None and there.area_id != here.area_id


@transaction.atomic
def expel_character(*, actor: ObjectDB, target: ObjectDB, imposed_by: Persona) -> tuple[bool, str]:
    """Show ``target`` out of ``actor``'s room and bar their re-entry.

    Unresistable: no check, no roll. Moves the target through the first exit by
    ``db_key``; in a building, an exit that leaves it comes before the rest, so nobody
    is shown into another room of a house whose way out they are barred from (#5766).
    Creates or reactivates an ``ExpulsionBar`` for (room, target's sheet).

    Returns ``(success, message)``.
    """
    from world.areas.services import get_room_profile  # noqa: PLC0415

    room = actor.location
    profile = get_room_profile(room)
    if profile is None:
        return False, "This room has no profile."

    barred_sheet = target.character_sheet
    if barred_sheet is None:
        return False, "That's not someone who can be barred."

    ways_out = [each for each in room.exits if not is_secret(each)]
    exits = sorted(ways_out, key=lambda each: (not _leaves_building(each), each.db_key))
    if not exits:
        return False, "There's no way to show them out."
    destination = exits[0].destination
    if destination is None:
        return False, "There's no way to show them out."

    escort = _escort(room, fallback=actor)
    # Each listener reads the names of the faces they see (#5403).
    target_name = target.get_display_name(actor)

    room.msg_contents(
        "{escort} escorts {target} out, firmly and without a word of argument.",
        mapping={"escort": escort, "target": target},
        exclude=target,
    )
    escort_name = escort if isinstance(escort, str) else escort.get_display_name(target)
    target.msg(f"{escort_name} shows you out of {room.key}, no argument brooked.")

    target.move_to(destination, quiet=True, move_type="expel")

    ExpulsionBar.objects.update_or_create(
        room=profile,
        barred_sheet=barred_sheet,
        lifted_at=None,
        defaults={
            "barred_persona": _worn_face(barred_sheet),
            "imposed_by": imposed_by,
            "imposed_at": timezone.now(),
        },
    )

    return True, f"{target_name} has been shown out and barred from returning."


def bars_named(actor: ObjectDB, room: ObjectDB, typed: str) -> list[tuple[ExpulsionBar, str]]:
    """The active bars in ``room`` that ``typed`` names, each with what to call the barred one.

    A bar is matched by the face it was made against (``matches_face_name``), whatever the
    character wears now. A bar with no stored face is matched as any typed name is
    (``matches_typed_name``). The label is that face's name, or the character's name as
    ``actor`` sees it (#5403).
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    profile = RoomProfile.objects.filter(objectdb=room).first()
    if profile is None:
        return []
    active_bars = ExpulsionBar.objects.filter(room=profile, lifted_at__isnull=True)
    # Read from the table: a deleted persona leaves its id on a cached bar (Persona is not
    # on ``ArxSharedMemoryModel``, so SET_NULL does not reach the identity map).
    face_ids = dict(active_bars.values_list("pk", "barred_persona_id"))
    found = []
    for bar in active_bars.select_related("barred_sheet"):
        label = _barred_name(actor, bar, face_ids[bar.pk], typed)
        if label is not None:
            found.append((bar, label))
    return found


def bar_label(actor: ObjectDB, bar: ExpulsionBar) -> str:
    """What ``actor`` calls the one ``bar`` holds out: the face it was made against, else the
    character as ``actor`` sees them."""
    from world.scenes.known_faces import known_persona  # noqa: PLC0415

    face_id = ExpulsionBar.objects.filter(pk=bar.pk).values_list("barred_persona_id", flat=True)[0]
    face = known_persona(face_id) if face_id is not None else None
    if face is not None:
        return face.name
    return bar.barred_sheet.character.get_display_name(actor)


def lift_bar(*, actor: ObjectDB, bar: ExpulsionBar) -> tuple[bool, str]:
    """Lift one active ``bar`` (#5403). Returns ``(success, message)``."""
    if bar.lifted_at is not None:
        return False, "That bar is already lifted."
    label = bar_label(actor, bar)
    bar.lifted_at = timezone.now()
    bar.save(update_fields=["lifted_at"])
    return True, f"The bar on {label} has been lifted."


def _barred_name(actor: ObjectDB, bar: ExpulsionBar, face_id: int | None, typed: str) -> str | None:
    """What to call the barred one in the reply, or None when ``typed`` does not name them."""
    from world.scenes.known_faces import known_persona, matches_face_name  # noqa: PLC0415
    from world.scenes.name_search import matches_typed_name  # noqa: PLC0415

    if face_id is not None:
        face = known_persona(face_id)
        return face.name if matches_face_name(actor, face, typed) else None
    character = bar.barred_sheet.character
    if character is not None and matches_typed_name(actor, character, typed):
        return character.get_display_name(actor)
    return None


def active_bar_for(room: ObjectDB, sheet) -> ExpulsionBar | None:
    """Return the active ``ExpulsionBar`` for ``sheet`` in ``room``, or None.

    The read used by ``check_exit_traversal``/``perform_portal_travel``/
    ``HomeAction`` pre-move — called on EVERY attempted move anywhere, so
    the common (unbarred) case must create nothing and cost the fewest
    queries. Reads the room's own ``room_profile_or_none`` rather than
    ``world.areas.services.get_room_profile`` (which creates a missing
    profile — a write this hot path must never trigger).
    """
    profile = room.room_profile_or_none
    if profile is None:
        return None
    return next(
        (bar for bar in profile.cached_expulsion_bars if bar.barred_sheet_id == sheet.pk), None
    )
