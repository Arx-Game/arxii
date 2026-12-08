"""Which of a character's ties counts toward the person in front of them (#5403, ADR-5403-D).

A tie is between faces. For a mechanic it counts only for the face the holder shows and the
face the other person shows, until the holder has discovered that two of the other's faces
are one person; then it counts for both. A bonus or a surge that fired for an undiscovered
face would say who is under it, so every mechanic that reads a tie asks here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.relationships.models import CharacterRelationship
from world.scenes.models import Persona
from world.scenes.persona_display import identity_revealed_to_viewer
from world.scenes.services import active_persona_for_sheet, faces_known_as

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.character_sheets.models import CharacterSheet


def presented_face(sheet: CharacterSheet) -> Persona | None:
    """The face ``sheet`` wears now, or None for a sheet with no persona."""
    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def knows_who_wears(viewer: CharacterSheet, other: CharacterSheet) -> bool:
    """Whether ``viewer`` knows which character is behind the face ``other`` wears now."""
    worn = presented_face(other)
    return worn is None or other.primary_persona.pk in faces_known_as(viewer, worn)


def sides_that_count(
    holder: CharacterSheet,
    other: CharacterSheet,
    *,
    holder_face: Persona | None = None,
    other_face: Persona | None = None,
) -> QuerySet[CharacterRelationship]:
    """``holder``'s sides that count toward the face ``other`` shows.

    ``holder_face`` and ``other_face`` default to the face each wears now. Pass them where the
    act happened under a known face (a pose, a request, an opponent's face). Usually one row;
    two once the holder has discovered that two faces they hold ties with are one person.
    """
    holder_face = holder_face or presented_face(holder)
    other_face = other_face or presented_face(other)
    if holder_face is None or other_face is None:
        return CharacterRelationship.objects.none()
    return CharacterRelationship.objects.filter(
        source_persona_id=holder_face.pk,
        target_persona_id__in=faces_known_as(holder, other_face),
    )


def counting_side(
    holder: CharacterSheet,
    other: CharacterSheet,
    *,
    holder_face: Persona | None = None,
    other_face: Persona | None = None,
    active_only: bool = True,
) -> CharacterRelationship | None:
    """The deepest-claimed of ``sides_that_count``, or None."""
    sides = sides_that_count(holder, other, holder_face=holder_face, other_face=other_face)
    if active_only:
        sides = sides.filter(is_active=True)
    return sides.order_by("-tier", "pk").first()


def side_holds_for(
    side: CharacterRelationship, other: CharacterSheet, *, other_face: Persona | None = None
) -> bool:
    """Whether this one side (a thread's anchor, say) applies to ``other`` as they appear.

    A Soul Tether binds the people, so it holds whatever either wears. Any other side holds
    while its holder wears the face that holds it and ``other`` shows the face it names, or
    one the holder has discovered is the same person. No query once the rows are cached.
    """
    if side.target_id != other.pk:
        return False
    if side.is_soul_tether:
        return True
    holder = side.source
    holder_face = presented_face(holder)
    if holder_face is None or side.source_persona_id != holder_face.pk:
        return False
    other_face = other_face or presented_face(other)
    return other_face is not None and side.target_persona_id in faces_known_as(holder, other_face)


def own_side_toward(holder: CharacterSheet, face: Persona) -> CharacterRelationship | None:
    """The holder's active side about exactly ``face``, preferring the face worn now.

    For a choice the holder makes about a tie of their own (weaving a thread on it): they
    may pick one held by a face they are not wearing.
    """
    worn = presented_face(holder)
    sides = list(
        CharacterRelationship.objects.filter(
            source=holder, target_persona=face, is_active=True
        ).order_by("pk")
    )
    held_by_worn = [s for s in sides if worn is not None and s.source_persona_id == worn.pk]
    return next(iter(held_by_worn or sides), None)


def face_is_known(
    face: Persona | None, *, viewer_sheet: CharacterSheet | None, is_staff: bool = False
) -> bool:
    """Whether this viewer may be told which character is behind ``face``.

    False for no face (a removed mask), so a row never falls back to naming the character.
    """
    return face is not None and identity_revealed_to_viewer(
        face, viewer_sheet=viewer_sheet, is_staff=is_staff
    )
