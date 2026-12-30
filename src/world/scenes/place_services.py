"""Service functions for place management within scenes."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import OuterRef, QuerySet, Subquery

from core.message_text import as_written
from world.scenes.constants import PlaceStatus, SceneAction, ScenePrivacyMode
from world.scenes.models import Scene
from world.scenes.place_models import Place, PlacePresence

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.events.models import Event
    from world.scenes.models import Persona


def active_places(*, room_id: int | None = None) -> QuerySet[Place]:
    """Return authored active places, optionally restricted to one room.

    Args:
        room_id: A RoomProfile ID, or None for the existing unscoped list.

    Returns:
        Active places in the existing name order without creating a scene.
    """
    places = Place.objects.filter(status=PlaceStatus.ACTIVE).order_by("name")
    if room_id is not None:
        places = places.filter(room_id=room_id)
    return places


def create_scene_in_room(
    room: ObjectDB,
    *,
    name: str,
    privacy_mode: ScenePrivacyMode,
    event: Event | None = None,
    by_account: AccountDB | None = None,
) -> Scene:
    """Create the active scene of a room, and announce it to the people there (#5753).

    Every new scene that is held in a room is created here, so every one is announced. The
    announcement goes out when the transaction commits: whoever creates the scene marks its
    owners in the same transaction, and each page is told whether its player is one.
    ``by_account`` is the player whose own command begins the scene and answers them.
    """
    from world.scenes.interaction_services import invalidate_active_scene_cache  # noqa: PLC0415
    from world.scenes.scene_admin_services import tell_telnet_of_scene  # noqa: PLC0415
    from world.scenes.services import broadcast_scene_message  # noqa: PLC0415

    scene = Scene.objects.create(name=name, room=room, privacy_mode=privacy_mode, event=event)
    # The room remembers its active scene (``get_active_scene``), "none" included:
    # a line spoken here before the scene began left "none" cached, and until
    # #3657's journey asked, the new scene went unseen by every lookup after it
    # (lines not recorded in it, its GM refused the GM verbs) until a reload.
    invalidate_active_scene_cache(room)
    transaction.on_commit(lambda: broadcast_scene_message(scene, SceneAction.START))
    tell_telnet_of_scene(
        room, f"A scene begins here: {as_written(scene.name)}.", by_account=by_account
    )
    return scene


def lock_room_for_scene(room: ObjectDB) -> None:
    """Hold the room until the transaction ends, so that one scene at a time begins in it.

    Taken before asking whether a scene runs there: whoever asks second sees the first one's.
    """
    type(room).objects.select_for_update(no_key=True).values_list("pk", flat=True).get(pk=room.pk)


@transaction.atomic
def ensure_scene_for_location(
    room: ObjectDB,
    *,
    name: str | None = None,
    privacy_mode: ScenePrivacyMode | None = None,
    by_account: AccountDB | None = None,
) -> Scene:
    """Get or create an active scene for the given room.

    If an active scene already exists for the room, returns it (its existing
    privacy is preserved; ``privacy_mode`` is ignored). Otherwise creates a new
    scene with ``privacy_mode`` (derived from the room when not supplied).

    Args:
        room: The room to ensure a scene for.
        name: Optional name for a new scene. Defaults to room name.
        privacy_mode: Privacy for a newly-created scene. When omitted, derived
            from the room — PUBLIC if publicly listed, else PRIVATE.
        by_account: The player whose own command begins the scene, if one does.

    Returns:
        The active Scene for this room.
    """
    lock_room_for_scene(room)
    existing = Scene.objects.active_for_room(room).first()
    if existing is not None:
        return existing

    if privacy_mode is None:
        from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415

        privacy_mode = (
            ScenePrivacyMode.PUBLIC if room_is_publicly_listed(room) else ScenePrivacyMode.PRIVATE
        )

    scene = create_scene_in_room(
        room,
        name=name or f"Scene at {room.key}",
        privacy_mode=privacy_mode,
        by_account=by_account,
    )

    # Auto-engage Durance covenant for room occupants when a new scene starts (Slice B §4.10)
    from world.covenants.services import evaluate_scene_engagement  # noqa: PLC0415

    for obj in room.contents:
        sheet = obj.character_sheet
        if sheet is not None:
            evaluate_scene_engagement(character_sheet=sheet, room=room)

    return scene


def broadcast_room_state_for_persona(persona: Persona) -> None:
    """Re-broadcast room_state at the persona's character's location, if any.

    Guards on location being set (and carrying the broadcast hook) the same way
    ``world.conditions.services._refresh_room_if_concealing`` does, since not every persona
    fixture (or off-screen character) has a real room to broadcast into.
    """
    location = persona.character_sheet.character.location
    if location is not None and hasattr(location, "_broadcast_room_state"):
        location._broadcast_room_state()  # noqa: SLF001


@dataclass
class _HeldRoomList:
    """The one room list a ``single_room_list`` block still owes."""

    sheet_id: int
    persona: Persona | None = None


_HELD_ROOM_LIST: ContextVar[_HeldRoomList | None] = ContextVar("held_room_list", default=None)


def broadcast_room_state_after_commit(persona: Persona) -> None:
    """Send the persona's room its list once the change of face has committed (#5403).

    A change that rolls back sends nothing: the room must not be shown a face the wearer
    never ended up showing. Inside ``single_room_list`` for the same character the send
    waits for the end of that block.
    """
    held = _HELD_ROOM_LIST.get()
    if held is not None and held.sheet_id == persona.character_sheet_id:
        held.persona = persona
        return
    transaction.on_commit(partial(broadcast_room_state_for_persona, persona))


@contextmanager
def single_room_list(sheet: CharacterSheet) -> Iterator[None]:
    """Send ``sheet``'s room one list for a change of face made in more than one step.

    Without it the room is sent each face in between, which can show that two identities
    are one person (#5403). The send follows the block, so it reads the last face. A block
    that raises sends nothing.
    """
    held = _HeldRoomList(sheet.pk)
    token = _HELD_ROOM_LIST.set(held)
    try:
        yield
    finally:
        _HELD_ROOM_LIST.reset(token)
    if held.persona is not None:
        broadcast_room_state_after_commit(held.persona)


def counted_seats(room_id: int) -> QuerySet[PlacePresence]:
    """The seats in a room that count: the one each character took last there.

    Older code could leave a character with two seats in one room, under two faces. Every
    read of who sits where goes through here, so the older seat is not read anywhere.
    """
    last = PlacePresence.objects.filter(
        persona__character_sheet_id=OuterRef("persona__character_sheet_id"),
        place__room_id=room_id,
    ).order_by("-arrived_at", "-pk")
    return PlacePresence.objects.filter(place__room_id=room_id, pk=Subquery(last.values("pk")[:1]))


def current_place_for(persona: Persona) -> Place | None:
    """The place the persona's character sits at in the room they stand in, or None.

    A seat left behind in another room is not where they are: words said at the table here
    must never go to the table there (#5774). The seat is the character's under any face:
    one taken before a change of face carried it still has the old face on it. It is the
    seat that counts in the room (``counted_seats``).
    """
    room_id = persona.character_sheet.character.db_location_id
    if room_id is None:
        return None
    presence = (
        counted_seats(room_id)
        .filter(persona__character_sheet_id=persona.character_sheet_id)
        .select_related("place")
        .first()
    )
    return None if presence is None else presence.place


def kept_place_for(persona: Persona) -> Place | None:
    """``current_place_for``, or the seat a logged-out character keeps.

    For a result that arrives after the person who tried it has left the game: it was tried
    at the table, so it stays there. A character who is logged out stands in no room.
    """
    if persona.character_sheet.character.db_location_id is not None:
        return current_place_for(persona)
    presence = (
        PlacePresence.objects.filter(persona__character_sheet_id=persona.character_sheet_id)
        .select_related("place")
        .order_by("-arrived_at", "-pk")
        .first()
    )
    return None if presence is None else presence.place


def faces_seated_at(place: Place) -> list[Persona]:
    """The face that each character at ``place`` wears now.

    A seat may still carry a face its character has taken off. That face is not at the table.
    A character whose seat here is not the one that counts is not at the table either.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if place.room_id is None:
        return []
    seats = place.listeners.filter(pk__in=counted_seats(place.room_id).values("pk"))
    seated = (
        CharacterSheet.objects.filter(personas__place_presences__in=seats)
        .select_related("active_persona")
        .distinct()
    )
    return [active_persona_for_sheet(sheet) for sheet in seated]


def join_place(
    *,
    place: Place,
    persona: Persona,
) -> PlacePresence:
    """Add a persona to a place, removing their character from any other seat in the room.

    Args:
        place: The place to join.
        persona: The persona joining.

    Returns:
        The PlacePresence record.
    """
    if place.room_id is not None:
        # Remove any other seat in the same room, one under another face included.
        PlacePresence.objects.filter(
            persona__character_sheet_id=persona.character_sheet_id,
            place__room_id=place.room_id,
        ).exclude(place=place, persona=persona).delete()

    presence, _created = PlacePresence.objects.get_or_create(
        place=place,
        persona=persona,
    )
    broadcast_room_state_for_persona(persona)
    return presence


def carry_seat_to_face(sheet: CharacterSheet, persona: Persona) -> None:
    """Keep a character at their table when they change the face they wear (#5774).

    The room already shows them seated under the new face, because a seat is listed by
    character. The seat moves to that face, so the table hears them and they hear it.
    """
    seats = list(sheet.cached_place_seats)
    taken = {seat.place_id for seat in seats if seat.persona_id == persona.pk}
    for seat in seats:
        if seat.persona_id == persona.pk:
            continue
        if seat.place_id in taken:
            seat.delete()
            continue
        taken.add(seat.place_id)
        seat.persona = persona
        seat.save(update_fields=["persona"])


def leave_places_elsewhere(character: ObjectDB) -> None:
    """Take a character off every place that is not in the room they stand in now (#5774).

    ``Character.at_post_move`` calls it, so every way of moving from one room to another
    passes here: an exit, a portal, a voyage, being moved. The seats are
    those of every face the character has. They are kept on the sheet once read, so a step
    by somebody who sits nowhere costs no query.
    """
    sheet = character.character_sheet
    if sheet is None:
        return
    here = character.db_location_id
    left = [seat.pk for seat in sheet.cached_place_seats if seat.place.room_id != here]
    if left:
        PlacePresence.objects.filter(pk__in=left).delete()


def leave_place(
    *,
    place: Place,
    persona: Persona,
) -> bool:
    """Remove a persona's character from a place, whichever face the seat was taken under.

    Every seat the character has in that room goes with it, so no older seat takes its place.

    Args:
        place: The place to leave.
        persona: The persona leaving.

    Returns:
        True if the persona was present and removed, False otherwise.
    """
    seats = PlacePresence.objects.filter(persona__character_sheet_id=persona.character_sheet_id)
    was_there = seats.filter(place=place).exists()
    if was_there:
        if place.room_id is None:
            seats.filter(place=place).delete()
        else:
            seats.filter(place__room_id=place.room_id).delete()
    broadcast_room_state_for_persona(persona)
    return was_there
