"""Dream realm service functions (#2290, #3003)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.dreams.models import DreamwalkPresence


def get_dream_space(*, room: ObjectDB) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM
    """Return the dream room for a physical waking room.

    Returns the DreamReflection's dream_room if one exists and is active;
    falls back to the liminal dream room (#2287) if not.

    Returns an **ObjectDB** deliberately, even though `DreamReflection.dream_room`
    is a RoomProfile since #2608: three of the four callers (`look` perception,
    `Character.msg_room_state`, the dreamwalk action) want a room object to
    perceive or move into, and only `is_dream_engaged` wants a profile — and it
    gets there with a pk lookup, since RoomProfile shares ObjectDB's pk. Handing
    back the profile would push a `.objectdb` hop onto the majority.

    Args:
        room: An ObjectDB room instance (the physical waking room) — the
            caller almost always holds ``character.location``.

    Returns:
        The ObjectDB dream room to perceive, or None on an unseeded database.
    """
    from world.dreams.models import DreamReflection  # noqa: PLC0415

    reflection = DreamReflection.objects.for_waking_room(room)
    if reflection is not None:
        return reflection.dream_room.objectdb
    from world.vitals.services import get_dream_room  # noqa: PLC0415

    return get_dream_room()


def _character_location(sheet: CharacterSheet | None) -> ObjectDB | None:
    """The sheet's puppet location, or None when unbound/roomless."""
    if sheet is None:
        return None
    character = sheet.character
    if character is None:
        return None
    return character.location


def active_dreamwalk_of(sheet: CharacterSheet) -> DreamwalkPresence | None:
    """The stored dreamwalk of ``sheet``, with its host, or None.

    Always reads the row. ``sheet.dreamwalk_presence`` stays remembered on the shared sheet
    after the row is gone (#5710), so nothing reads the walk through it.
    """
    from world.dreams.models import DreamwalkPresence  # noqa: PLC0415

    return DreamwalkPresence.objects.filter(dreamer=sheet).select_related("host").first()


def dreamwalk_host_of(sheet: CharacterSheet) -> CharacterSheet | None:
    """The host whose dream a dreaming ``sheet`` is in, or None while it is in its own.

    The stored walk outlasts a host who wakes, and then the walker is back in their own dream.
    """
    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    presence = active_dreamwalk_of(sheet)
    if presence is None or not perceives_dreamside(presence.host):
        return None
    return presence.host


def dreamspace_for(sheet: CharacterSheet | None) -> ObjectDB | None:
    """The dreamspace this sheet perceives, honouring an active dreamwalk.

    The single resolution point for "whose dreamspace is this character in".
    Every viewer-facing caller (look, the web room-state push, the
    dream-engagement wake gate) must route through here so telnet and web
    never disagree.
    """
    if sheet is None:
        return None
    host = dreamwalk_host_of(sheet)
    if host is not None:
        host_location = _character_location(host)
        if host_location is not None:
            return get_dream_space(room=host_location)
    own_location = _character_location(sheet)
    if own_location is None:
        return None
    return get_dream_space(room=own_location)


def co_dreamers_for(sheet: CharacterSheet) -> list[CharacterSheet]:
    """Other dreamside sheets resolving to the same dreamspace as ``sheet``.

    Resolves the anchor sheet (the host being dreamwalked to, or ``sheet``
    itself when not walking), then a single query for every sheet anchored
    on it (the anchor plus anyone dreamwalking to the anchor) — no queries
    in a loop.

    Also includes dreamside sheets sharing the anchor's *waking* room
    (#3003 finding 3) — two characters asleep in the same physical room share
    a dreamspace automatically, no dreamwalk needed (see ``DreamwalkAction``'s
    docstring and ``docs/systems/dreams.md``). That same-room membership is
    only well-defined when the room has a real ``DreamReflection``: the
    liminal placeholder fallback (``ensure_dream_room``) is shared by every
    unreflected sleeper in the game, so "same dreamspace" there would be
    unbounded — this is the real constraint the anchor/presence-only query
    above was protecting against, so the room branch is skipped for it.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.dreams.models import DreamReflection  # noqa: PLC0415
    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    target = dreamspace_for(sheet)
    if target is None:
        return []
    presence = active_dreamwalk_of(sheet)
    anchor = presence.host if presence is not None else sheet
    filters = Q(pk=anchor.pk) | Q(dreamwalk_presence__host=anchor)

    anchor_location = _character_location(anchor)
    if anchor_location is not None and DreamReflection.objects.for_waking_room(anchor_location):
        filters |= Q(character__db_location_id=anchor_location.pk)

    candidates = CharacterSheet.objects.filter(filters).exclude(pk=sheet.pk)
    return [candidate for candidate in candidates if perceives_dreamside(candidate)]


def start_dreamwalk(*, dreamer: CharacterSheet, host: CharacterSheet) -> DreamwalkPresence:
    """Anchor ``dreamer``'s perception to ``host``'s dreamspace (idempotent)."""
    from world.dreams.models import DreamwalkPresence  # noqa: PLC0415

    presence, _ = DreamwalkPresence.objects.update_or_create(
        dreamer=dreamer, defaults={"host": host}
    )
    return presence


def announce_dreamwalk_arrival(walker: CharacterSheet) -> None:
    """Tell everyone already in the walker's new dreamspace that someone arrived (#5534).

    A dreamwalk moves perception, not the body, so no move hook announces it. Each
    co-dreamer is sent the nameless arrival line and a fresh room state, which also
    refreshes their dream panel's list of who is there, where the walker is named.
    The line is nameless on purpose (#5534): a dreamer arrives as a presence, and the
    panel says who. Nobody watches a dream unannounced.
    """
    from core.wire_options import TextFrameType  # noqa: PLC0415
    from world.stealth.constants import UNSEEN_ARRIVAL_LINE  # noqa: PLC0415

    for sheet in co_dreamers_for(walker):
        character = sheet.character
        if character is None:
            continue
        character.msg((UNSEEN_ARRIVAL_LINE, {"type": TextFrameType.ARRIVE.value}))
        if hasattr(character, "send_room_state"):
            character.send_room_state()


def end_dreamwalk(sheet: CharacterSheet) -> ObjectDB | None:
    """Clear any dreamwalk and return the host's location (the wake escape lever)."""
    presence = active_dreamwalk_of(sheet)
    if presence is None:
        return None
    destination = _character_location(presence.host)
    presence.delete()
    return destination


def dreamwalk_candidates_for(sheet: CharacterSheet) -> list[CharacterSheet]:
    """Bonded characters ``sheet`` could dreamwalk to right now (#3003).

    Narrows to "asleep or unconscious" with a single bulk query (an active
    Sleeping/Unconscious ConditionInstance, alive sheets only — both
    conditions are UNTIL_CURED, so there is no lazy in-game-time expiry to
    replicate here), then applies ``has_dream_bond`` and
    ``perceives_dreamside`` per remaining candidate. A sleeper holding no
    condition that opens the dream side is not dreaming (#5381), and the
    dreamwalk action would refuse her, so she is not offered. Those
    per-candidate checks are bounded by how many characters are asleep
    right now, not by the size of the character table, so they do not
    reintroduce a query-per-row scan — and they reuse the existing bond
    logic rather than re-deriving Thread/soul-tether rules in bulk.

    The "active" predicate mirrors the canonical one in
    ``world.conditions.services.get_active_conditions`` (kept in sync with
    ``world.conditions.handlers.is_active_at`` per that module's own comment):
    a condition counts as active if it is not suppressed, OR its temporary
    suppression window has already lapsed.
    """
    from django.db.models import Q  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.vitals.constants import (  # noqa: PLC0415
        SLEEPING_CONDITION_NAME,
        CharacterLifeState,
    )

    dreaming_target_ids = (
        ConditionInstance.objects.filter(
            condition__name__in=(SLEEPING_CONDITION_NAME, UNCONSCIOUS_CONDITION_NAME),
        )
        .filter(
            Q(is_suppressed=False)
            | Q(suppressed_until__isnull=False, suppressed_until__lt=timezone.now())
        )
        .values_list("target_id", flat=True)
    )
    candidates = (
        CharacterSheet.objects.filter(pk__in=dreaming_target_ids)
        .exclude(pk=sheet.pk)
        .exclude(vitals__life_state=CharacterLifeState.DEAD)
    )
    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    return [
        candidate
        for candidate in candidates
        if has_dream_bond(sheet, candidate)
        and perceives_dreamside(candidate)
        and _may_be_listed(sheet, candidate)
    ]


def _may_be_listed(walker: CharacterSheet, candidate: CharacterSheet) -> bool:
    """Whether the dream list may name ``candidate``'s character to ``walker`` (#5403).

    The list sends the character itself. A bond with a face whose character the walker
    does not know is left off, unless a Soul Tether already joins the two people.
    """
    from world.relationships.faces import face_is_known, presented_face  # noqa: PLC0415
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415

    if face_is_known(presented_face(candidate), viewer_sheet=walker):
        return True
    return CharacterRelationship.objects.filter(
        source=walker, target=candidate, is_soul_tether=True
    ).exists()


def has_dream_bond(source_sheet: CharacterSheet, target_sheet: CharacterSheet) -> bool:
    """Check if the source has a thread or soul tether bond to the target."""
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models import Thread  # noqa: PLC0415
    from world.relationships.faces import side_holds_for  # noqa: PLC0415
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415

    # Check for RELATIONSHIP_TRACK or RELATIONSHIP_CAPSTONE threads
    relationship_kinds = {TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE}
    threads = Thread.objects.filter(
        owner=source_sheet,
        target_kind__in=relationship_kinds,
        retired_at__isnull=True,
    )
    for thread in threads:
        if thread.target_kind == TargetKind.RELATIONSHIP_TRACK:
            side = thread.target_relationship
            if side is not None and side_holds_for(side, target_sheet):
                return True
        elif thread.target_kind == TargetKind.RELATIONSHIP_CAPSTONE:
            capstone = thread.target_capstone
            if capstone is not None and side_holds_for(capstone.relationship, target_sheet):
                return True

    # Check for soul tether bond
    return CharacterRelationship.objects.filter(
        source=source_sheet,
        target=target_sheet,
        is_soul_tether=True,
    ).exists()
