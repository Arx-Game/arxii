"""Which characters a typed name finds, by the face each one wears (#5403).

Evennia's search matches a typed name against a character's key and aliases, which are the
real name. A character in a mask must not be found that way: someone typing every real name in
the roster would learn who is under the mask. So a searcher finds a character by the name of
the persona worn now, and by the real name only where the searcher may know who is under the
face (their own character, staff or a GM acting as a GM, a face they have seen through, or a
face that hides nothing). A GM acts as a GM through a GM or staff character, or through a GM
tool whose gate their GM standing passed (``gm_tool_lookup``); otherwise the same person
playing an ordinary character searches like any other player.

``ObjectParent.get_search_result`` calls ``narrow_to_worn_names`` on every result of a search,
which is the one seam every typed lookup (look, glance, and any command that resolves a typed
name through ``caller.search``) passes.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from core_management.permissions import is_staff_observer
from typeclasses.characters import Character
from world.scenes.constants import PersonaType
from world.scenes.models import Persona
from world.scenes.persona_display import identity_revealed_to_viewer
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet


# Set only around a GM tool's own name lookup. Evennia's search takes no argument that would
# reach ``get_search_result``, so the lookup is marked here for its duration.
_GM_TOOL_LOOKUP: ContextVar[bool] = ContextVar("gm_tool_lookup", default=False)


@contextmanager
def gm_tool_lookup(*, authorized: bool = True) -> Iterator[None]:
    """Let the name lookup inside this block find a masked character by real name (#5403).

    For a GM tool only, around its own search and nothing else. Pass ``authorized`` False, or
    leave the block out, wherever the tool's gate was passed without GM standing (a scene
    owner, a story owner).
    """
    token = _GM_TOOL_LOOKUP.set(authorized)
    try:
        yield
    finally:
        _GM_TOOL_LOOKUP.reset(token)


def _worn_persona(character: ObjectDB) -> Persona | None:
    """The face this object wears now, or None for anything with no sheet or no persona."""
    sheet = character.character_sheet
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def _finds_by_real_name(viewer: ObjectDB) -> bool:
    """Whether the viewer finds any character by real name: staff, or a GM acting as a GM.

    A GM is acting as one inside a GM tool's lookup (``gm_tool_lookup``) or when the character
    searching is a GM or staff character (``is_story_runner``), never merely because the
    account holds GM trust. Only a character carries that flag; a room or an item that
    searches has none.
    """
    if _GM_TOOL_LOOKUP.get() or is_staff_observer(viewer):
        return True
    return isinstance(viewer, Character) and viewer.is_story_runner


def _real_name_hidden(character: ObjectDB, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether the viewer may not know who is under the face ``character`` wears."""
    persona = _worn_persona(character)
    return persona is not None and not identity_revealed_to_viewer(
        persona, viewer_sheet=viewer_sheet
    )


def _knows_real_name(viewer: ObjectDB, character: ObjectDB) -> bool:
    """Whether ``character``'s real name reaches them for ``viewer``."""
    return (
        character == viewer
        or _finds_by_real_name(viewer)
        or not _real_name_hidden(character, viewer.character_sheet)
    )


def _matching_worn_names(
    characters: Iterable[ObjectDB], searchdata: str, *, exact: bool
) -> list[ObjectDB]:
    """Characters whose worn persona's name is ``searchdata`` (exact, else a prefix of it).

    Evennia prefers an exact match and falls back to a prefix; this does the same.
    """
    wanted = searchdata.strip().lower()
    named = [(c, p.name.lower()) for c in characters if (p := _worn_persona(c)) is not None]
    exact_matches = [c for c, name in named if name == wanted]
    if exact_matches or exact:
        return exact_matches
    return [c for c, name in named if name.startswith(wanted)]


def _globally_worn(searchdata: str) -> list[ObjectDB]:
    """Every character now wearing a persona named ``searchdata`` (a global search is exact)."""
    personas = Persona.objects.filter(name__iexact=searchdata.strip()).select_related(
        "character_sheet__character"
    )
    return [
        persona.character_sheet.character
        for persona in personas
        if active_persona_for_sheet(persona.character_sheet).pk == persona.pk
    ]


def matches_typed_name(viewer: ObjectDB, character: ObjectDB, typed: str) -> bool:
    """Whether ``typed`` names ``character`` exactly (any case) for ``viewer`` (#5403).

    The same rule ``narrow_to_worn_names`` applies to a search, for a command that matches a
    typed name against its own rows (a combat ally, a round participant): the name of the face
    worn now always matches, and the real name matches only where the viewer may know it
    (their own character, staff or a GM acting as a GM, a face seen through, or a face that
    hides nothing).
    """
    wanted = typed.strip().lower()
    if not wanted:
        return False
    persona = _worn_persona(character)
    if persona is not None and persona.name.lower() == wanted:
        return True
    return _knows_real_name(viewer, character) and character.key.lower() == wanted


def matches_face_name(viewer: ObjectDB, face: Persona, typed: str) -> bool:
    """Whether ``typed`` names ``face``, a face a row was made against, worn now or not (#5403).

    The face's own name always matches. The character's real name matches only where the
    viewer may know who is behind that face.
    """
    wanted = typed.strip().lower()
    if not wanted:
        return False
    if face.name.lower() == wanted:
        return True
    knows = _finds_by_real_name(viewer) or identity_revealed_to_viewer(
        face, viewer_sheet=viewer.character_sheet
    )
    return knows and face.character_sheet.character.key.lower() == wanted


def rows_named(
    viewer: ObjectDB,
    rows: Iterable[Any],
    typed: str,
    *,
    character: Callable[[Any], ObjectDB],
) -> list[Any]:
    """The ``rows`` whose character ``typed`` names for ``viewer`` (see ``matches_typed_name``).

    ``character`` reads a row's character, for example ``lambda p: p.character_sheet.character``.
    """
    return [row for row in rows if matches_typed_name(viewer, character(row), typed)]


def personas_named(viewer: ObjectDB, typed: str) -> list[Persona]:
    """The faces ``typed`` reaches for ``viewer`` when it names someone who need not be here.

    For a command that looks a persona up by name across the game (hire, a vault list, a
    keepsake, a commission). It reaches a character only through the face they wear now, and
    through their real name only where the viewer may know who is under that face; either way
    the answer is the face worn now. A face taken off reaches nobody.
    """
    wanted = typed.strip()
    if not wanted:
        return []
    faces: dict[int, Persona] = {}
    named = Persona.objects.filter(name__iexact=wanted).select_related("character_sheet__character")
    for persona in named:
        worn = active_persona_for_sheet(persona.character_sheet)
        if worn.pk == persona.pk or (
            persona.persona_type == PersonaType.PRIMARY
            and _knows_real_name(viewer, persona.character_sheet.character)
        ):
            faces[worn.pk] = worn
    return list(faces.values())


def invitable_persona_named(typed: str) -> Persona | None:
    """The persona ``event invite persona=<typed>`` reaches: one worn now, or a primary one.

    A face taken off reaches nobody (#5403). A primary face's name still reaches its
    character whatever they wear.
    """
    named = Persona.objects.filter(name__iexact=typed.strip()).select_related("character_sheet")
    return next(
        (
            persona
            for persona in named
            if persona.persona_type == PersonaType.PRIMARY
            or active_persona_for_sheet(persona.character_sheet).pk == persona.pk
        ),
        None,
    )


def narrow_to_worn_names(
    searcher: ObjectDB,
    searchdata: object,
    results: Iterable[ObjectDB],
    *,
    candidates: Iterable[ObjectDB] | None,
    exact: bool,
) -> list[ObjectDB]:
    """``results`` of a name search, with characters matched only by the face they wear.

    A character whose real name the searcher may not know is dropped from ``results``; every
    character (other than the searcher) whose worn persona carries the typed name is added.
    Staff, a GM acting as a GM, and a searcher looking at their own character lose nothing
    Evennia found, and still match by the face worn. ``candidates`` is None for a global
    search.
    """
    found = list(results)
    if not isinstance(searchdata, str) or not searchdata.strip():
        return found
    knows_all = _finds_by_real_name(searcher)
    viewer_sheet = searcher.character_sheet
    kept = [
        obj
        for obj in found
        if knows_all or obj == searcher or not _real_name_hidden(obj, viewer_sheet)
    ]
    pool: Iterable[ObjectDB] = _globally_worn(searchdata) if candidates is None else candidates
    by_face: list[Any] = _matching_worn_names(
        (c for c in pool if c != searcher and c.character_sheet is not None),
        searchdata,
        exact=exact or candidates is None,
    )
    return kept + [c for c in by_face if c not in kept]
