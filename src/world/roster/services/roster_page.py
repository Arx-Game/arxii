"""Whose page a roster page is (#5403, ADR-5403-F).

A roster page is a persona's page: a person is looked up by identity. Today only the primary
face has one, and pages for other personas are expected later; this module is where that
changes. The character sheet payload, the roster entry payload and the room list's page link
all ask here, so what is worn now never decides whose page a reader gets. Nothing read off the
body as it is now is on that page for anyone but the owner and staff: it is seen by looking in
the room.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from world.scenes.constants import PersonaType

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona

#: The one kind of persona that has a roster page today.
ROSTER_PAGE_PERSONA_TYPE = PersonaType.PRIMARY


def has_roster_page(persona: Persona) -> bool:
    """Whether ``persona`` has a roster page of its own."""
    return persona.persona_type == ROSTER_PAGE_PERSONA_TYPE


def roster_page_persona(sheet: CharacterSheet) -> Persona | None:
    """The face the character's roster page is the page of; None for a sheet with no face.

    Read from the sheet's prefetched faces when a list is there, else its cached primary
    persona, so a repeat read runs no query.
    """
    from world.scenes.models import Persona  # noqa: PLC0415

    prefetched = (
        cast("list[Persona]", sheet.cached_personas) if hasattr(sheet, "cached_personas") else []
    )
    for face in prefetched:
        if has_roster_page(face):
            return face
    try:
        return sheet.primary_persona
    except Persona.DoesNotExist:
        return None


def roster_page_entry_id(persona: Persona) -> int | None:
    """The roster entry whose page is ``persona``'s, or None when the face has no page."""
    if not has_roster_page(persona):
        return None
    entry = persona.character_sheet.roster_entry_or_none
    return entry.pk if entry is not None else None
