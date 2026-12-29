"""Singleton 'Narrator' persona that authors system OUTCOME interactions.

The Narrator is a scenes-layer concept: a shared system Persona that authors
durable OUTCOME lines so they appear in the scene log. Moved here from
world/combat/narrator so scenes-layer code can import it without a
wrong-direction dependency.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.scenes.models import Persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Interaction

NARRATOR_PERSONA_NAME = "Narrator"


def get_or_create_narrator_persona() -> Persona:
    """Return the singleton Narrator persona, creating it on first use.

    Looked up by the unique persona name. When absent, creates a Character +
    CharacterSheet + PRIMARY Persona triple via create_character_with_sheet
    (the same invariant-preserving path factories use), then returns its
    persona.
    """
    existing = Persona.objects.filter(
        name=NARRATOR_PERSONA_NAME  # noqa: PERSON_LOOKUP - system row
    ).first()
    if existing is not None:
        # Heal rows that predate the is_system flag (#643).
        if not existing.is_system:
            existing.is_system = True
            existing.save(update_fields=["is_system"])
        return existing

    from world.character_sheets.services import (  # noqa: PLC0415
        create_character_with_sheet,
    )

    _character, _sheet, persona = create_character_with_sheet(
        character_key=NARRATOR_PERSONA_NAME,
        primary_persona_name=NARRATOR_PERSONA_NAME,
    )
    persona.is_system = True
    persona.save(update_fields=["is_system"])
    return persona


def narrate_room_outcome(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room is any ObjectDB location
    text: str,
) -> Interaction:
    """Narrator OUTCOME line to everyone in ``room``: a row in a browser, text on telnet.

    ``text`` is a finished line, shown as it is: the names in it are never read as a template.
    """
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        _broadcast_to_location,
        _build_interaction_payload,
        create_interaction,
        get_active_scene,
        room_profile_of,
        send_text_to_non_web,
    )

    narrator = get_or_create_narrator_persona()
    scene = get_active_scene(room)
    interaction = create_interaction(
        persona=narrator,
        content=text,
        mode=InteractionMode.OUTCOME,
        scene=scene,
        # No scene running: the line belongs to this room's own conversation (#5482).
        room=room_profile_of(room) if scene is None else None,
    )
    payload = _build_interaction_payload(
        interaction_id=interaction.pk,
        persona=narrator,
        content=interaction.content,
        mode=interaction.mode,
        timestamp=interaction.timestamp.isoformat(),
        scene_id=interaction.scene_id,
        receiver_persona_ids=None,
        interaction=interaction,
    )
    _broadcast_to_location(room, payload)
    for obj in room.contents:
        send_text_to_non_web(obj, text)
    return interaction
