"""A face I know: a name or a persona id (#5403, ADR-5403-C).

One of the three services that find another person. The other two are ``name_search`` (someone
I can see) and ``real_person`` (who is behind a face). This one answers with exactly the
persona named. It never swaps it for the face worn now and never reduces it to the character.

Three kinds of caller:

- A record about a person (an accusation, a keepsake, a dedication, an honour) may name any
  face: ``known_persona`` and ``faces_named``. The game keeps no list of the faces a character
  has met, so a name is not checked against one.
- A list or picker a player can browse, and a letter, reach primary and established faces
  only: ``listed_faces``. A temporary mask is on no list, worn or not, because the list would
  show which masks are out in the world.
- Contact where the player types a face's whole name or clicks it (vault access, an
  invitation, a hire) also reaches any other face while it is worn: ``contact_faces``. A
  temporary mask that has been taken off cannot be contacted.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db.models import F, Q

from core.plain_names import called, plain, rows_called
from world.scenes.constants import PersonaType
from world.scenes.models import Persona
from world.scenes.name_search import finds_by_real_name, worn_persona_of_sheet
from world.scenes.persona_display import identity_revealed_to_viewer

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB


_LASTING_TYPES = (PersonaType.PRIMARY, PersonaType.ESTABLISHED)


def _pk_of(value: object) -> object:
    """Typed digits as an int, so the identity map can answer without a query."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return value


def known_persona(persona_id: object) -> Persona | None:
    """Exactly the persona with this id, or None for no id or an id nobody has."""
    if persona_id is None or persona_id == "":
        return None
    try:
        return Persona.objects.get(pk=_pk_of(persona_id))
    except (Persona.DoesNotExist, TypeError, ValueError):
        return None


def _best_first(personas: Iterable[Persona]) -> list[Persona]:
    """Several faces of one name: one worn now first, then primary, established, the rest."""

    def rank(persona: Persona) -> tuple[bool, int, int]:
        worn = worn_persona_of_sheet(persona.character_sheet)
        lasting = (
            _LASTING_TYPES.index(persona.persona_type)
            if persona.persona_type in _LASTING_TYPES
            else len(_LASTING_TYPES)
        )
        return (worn is None or worn.pk != persona.pk, lasting, persona.pk)

    return sorted(personas, key=rank)


def faces_named(typed: str) -> list[Persona]:
    """Every face called ``typed`` (any case), worn or not, for a record about a person."""
    wanted = typed.strip()
    if not wanted:
        return []
    return _best_first(
        rows_called(Persona.objects.select_related("character_sheet"), "name", wanted)
    )


def listed_faces() -> QuerySet[Persona]:
    """The faces a list, a picker or a letter may reach: primary or established, no system one."""
    return Persona.objects.filter(persona_type__in=_LASTING_TYPES, is_system=False)


def is_listed_face(persona: Persona) -> bool:
    """Whether ``persona`` is one of ``listed_faces``, read off the row in hand."""
    return persona.persona_type in _LASTING_TYPES and not persona.is_system


def listed_faces_named(typed: str) -> list[Persona]:
    """The listed faces called ``typed`` (any case), whether worn or not."""
    wanted = typed.strip()
    if not wanted:
        return []
    return list(rows_called(listed_faces().select_related("character_sheet"), "name", wanted))


def browsable_by(queryset: QuerySet[Persona], account: Any) -> QuerySet[Persona]:
    """``queryset`` as ``account`` may browse it (#5403).

    Listed faces for everyone, every face of the account's own characters, and every face for
    staff.
    """
    if account.is_staff:
        return queryset
    shown = Q(pk__in=listed_faces().values("pk"))
    if account.is_authenticated:
        shown |= Q(character_sheet_id__in=account.played_character_sheet_ids)
    return queryset.filter(shown)


def contact_faces() -> QuerySet[Persona]:
    """Every face that can be contacted now: primary, established, or worn; never a system one."""
    return Persona.objects.filter(
        Q(persona_type__in=_LASTING_TYPES) | Q(character_sheet__active_persona=F("pk")),
        is_system=False,
    )


def contact_face(persona_id: object) -> Persona | None:
    """The face with this id if it can be contacted now, else None."""
    persona = known_persona(persona_id)
    if persona is None or not contact_faces().filter(pk=persona.pk).exists():
        return None
    return persona


def contact_faces_named(typed: str) -> list[Persona]:
    """The faces called ``typed`` (any case) that can be contacted now."""
    wanted = typed.strip()
    if not wanted:
        return []
    return _best_first(
        rows_called(contact_faces().select_related("character_sheet"), "name", wanted)
    )


def person_named_anywhere(
    searcher: ObjectDB, typed: str, *, quiet: bool = False
) -> tuple[Any, Persona | None]:
    """``(character, face)`` for a command that names somebody wherever they are (#5403).

    Whom the searcher's own global search finds comes first, with ``face`` None. A name it
    does not find is then read as a primary or established face, so somebody who shows
    another face is answered as anybody elsewhere is. A caller given a ``face`` acts on that
    face only: it never says what the character shows now, and never goes to them. With
    neither, ``(None, None)`` comes back, and unless ``quiet`` the searcher has been told
    the usual line.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    if not isinstance(searcher, ObjectDB):  # out of character, an account searches
        return searcher.search(typed, global_search=True), None
    # Several matches are the usual search's to sort out, unless the caller is quiet.
    found = searcher.search(typed, global_search=True, quiet=True)
    if not found:
        face = next(iter(listed_faces_named(typed)), None)
        if face is not None:
            return face.character_sheet.character, face
    if quiet or len(found) == 1:
        return (found[0] if found else None), None
    return searcher.search(typed, global_search=True), None


def matches_face_name(viewer: ObjectDB, face: Persona, typed: str) -> bool:
    """Whether ``typed`` names ``face``, a face a row was made against, worn now or not.

    The face's own name always matches. The character's real name matches only where the
    viewer may know who is behind that face.
    """
    wanted = plain(typed.strip())
    if not wanted:
        return False
    if plain(face.name) == wanted:
        return True
    knows = finds_by_real_name(viewer) or identity_revealed_to_viewer(
        face, viewer_sheet=viewer.character_sheet
    )
    return knows and plain(face.character_sheet.character.key) == wanted


def rows_with_face_named(
    rows: Iterable[Any], typed: str, *, face: Callable[[Any], Persona | None]
) -> list[Any]:
    """The ``rows`` whose face is called ``typed`` (any case). ``face`` reads a row's face."""
    return called(rows, typed, lambda row: [persona.name] if (persona := face(row)) else [])


def filter_by_face_name(queryset: QuerySet, face_field: str, typed: str) -> QuerySet:
    """The rows of ``queryset`` whose ``face_field`` persona is called ``typed`` (any case).

    For a command that names a face on rows it already holds (a block, a mute, an asset).
    """
    return rows_called(queryset, f"{face_field}__name", typed)
