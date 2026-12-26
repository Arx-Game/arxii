"""Someone I can see: a typed name or a clicked face of someone in front of me (#5403).

One of the three services that find another person (ADR-5403-C). The other two are
``known_faces`` (a face I know) and ``real_person`` (who is behind a face).

The rule, for a typed name and a clicked id alike:

- The answer is the face worn here. The name of that face always reaches its wearer.
- A face not worn now reaches nobody, and a masked character's real name reaches nobody,
  except for someone who may know the two are one person: the character themself, staff, and
  a viewer who has seen through the face. A real name also reaches a GM acting as a GM,
  through a GM or staff character or a GM tool whose gate their GM standing passed
  (``real_person.find_for_gm_tool``).

Evennia's search matches a typed name against a character's key and aliases, which are the
real name, so ``ObjectParent.get_search_result`` calls ``narrow_to_worn_names`` on every
result. That is the one seam every typed lookup (look, glance, and any command that resolves a
typed name through ``caller.search``) passes. ``matches_typed_name`` and ``rows_named`` apply
the rule to a command's own rows, and ``face_reaches`` applies it to a persona id. A line that
opens with ``@`` reads its names from ``people_here`` and ``names_here`` (#5703).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from core_management.permissions import is_staff_observer
from typeclasses.characters import Character
from typeclasses.mixins import perceived_by
from world.conditions.services import can_perceive
from world.scenes.models import Persona
from world.scenes.persona_display import identity_revealed_to_viewer, resolve_display_for_viewer
from world.scenes.real_person import gm_tool_asking
from world.scenes.services import active_persona_for_sheet, same_face_for

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet

# One word of a name, as an ``@`` target reads one (``commands.parsing``).
_NAME_WORD = re.compile(r"[\w-]+")


def worn_persona_of_sheet(sheet: CharacterSheet) -> Persona | None:
    """The face this character wears now, or None for a sheet with no persona."""
    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def worn_name(sheet: CharacterSheet) -> str:
    """The name of the face this character wears: what others see them called (#5403)."""
    face = worn_persona_of_sheet(sheet)
    return face.name if face is not None else sheet.character.db_key


def worn_persona(character: ObjectDB) -> Persona | None:
    """The face this object wears now, or None for anything with no sheet or no persona."""
    sheet = character.character_sheet
    return None if sheet is None else worn_persona_of_sheet(sheet)


def shown_name(obj: ObjectDB) -> str:  # noqa: OBJECTDB_PARAM - a prop or a character
    """What others see ``obj`` called: a character's worn face, else the object's key."""
    face = worn_persona(obj)
    return obj.db_key if face is None else face.name


def finds_by_real_name(viewer: ObjectDB) -> bool:
    """Whether the viewer finds any character by real name: staff, or a GM acting as a GM.

    A GM is acting as one inside a GM tool's lookup (``real_person.find_for_gm_tool``) or when
    the character searching is a GM or staff character (``is_story_runner``), never merely
    because the account holds GM trust. Only a character carries that flag; a room or an item
    that searches has none.
    """
    if gm_tool_asking() or is_staff_observer(viewer):
        return True
    return isinstance(viewer, Character) and viewer.is_story_runner


def perceives(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a thing or character near the actor
) -> bool:
    """``can_perceive``, with the exemption today's room search gives (``perceived_by``).

    Staff, and a GM acting as one, find a concealed character as they find one by real name,
    so their tools can name a hidden character. Where the target is is still checked.
    """
    if finds_by_real_name(actor):
        return target.location in (actor.location, actor)
    return can_perceive(actor, target)


def face_reaches(viewer: ObjectDB, persona: Persona) -> bool:
    """Whether naming ``persona`` by id reaches the character behind it for ``viewer``.

    Only the face being worn is answered, so a click on an old pose never connects one face
    to another. The character, staff, and a viewer whose ``PersonaDiscovery`` already links
    the two faces are answered for any of them.
    """
    sheet = persona.character_sheet
    if sheet.pk == viewer.pk or is_staff_observer(viewer):
        return True
    worn = worn_persona_of_sheet(sheet)
    return worn is not None and same_face_for(viewer.character_sheet, persona, worn)


def _real_name_hidden(character: ObjectDB, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether the viewer may not know who is under the face ``character`` wears."""
    persona = worn_persona(character)
    return persona is not None and not identity_revealed_to_viewer(
        persona, viewer_sheet=viewer_sheet
    )


def _knows_real_name(viewer: ObjectDB, character: ObjectDB) -> bool:
    """Whether ``character``'s real name reaches them for ``viewer``."""
    return (
        character == viewer
        or finds_by_real_name(viewer)
        or not _real_name_hidden(character, viewer.character_sheet)
    )


def _matching_worn_names(
    characters: Iterable[ObjectDB], searchdata: str, *, exact: bool
) -> list[ObjectDB]:
    """Characters whose worn persona's name is ``searchdata`` (exact, else a prefix of it).

    Evennia prefers an exact match and falls back to a prefix; this does the same.
    """
    wanted = searchdata.strip().lower()
    named = [(c, p.name.lower()) for c in characters if (p := worn_persona(c)) is not None]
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


def _names_reaching(viewer: ObjectDB, character: ObjectDB) -> Iterator[str]:
    """Every name that reaches ``character`` when ``viewer`` types it whole.

    The name of the face worn now, the real name where the viewer may know it, and, for an
    anonymous face, what the viewer sees it called ("a man wearing a stag mask", "Stag Mask
    (Rook)"): the room list and the composer's suggestions show that one (#5703).
    """
    persona = worn_persona(character)
    if persona is not None:
        yield persona.name
    if _knows_real_name(viewer, character):
        yield character.key
    if persona is not None and persona.is_fake_name:
        shown, _is_discovered = resolve_display_for_viewer(
            persona, viewer_sheet=viewer.character_sheet, is_staff=is_staff_observer(viewer)
        )
        yield shown


def people_here(viewer: ObjectDB, location: ObjectDB) -> list[ObjectDB]:
    """The characters in ``location`` that ``viewer`` perceives, the viewer among them.

    Someone concealed is left out, as a search near the viewer leaves them out
    (``perceived_by``, which also says who is exempt).
    """
    return perceived_by(viewer, [obj for obj in location.contents if isinstance(obj, Character)])


def names_here(viewer: ObjectDB, location: ObjectDB) -> list[str]:
    """Every name ``viewer`` can type whole to reach one of the ``people_here`` (#5703)."""
    return [
        name
        for character in people_here(viewer, location)
        for name in _names_reaching(viewer, character)
    ]


def matches_typed_name(viewer: ObjectDB, character: ObjectDB, typed: str) -> bool:
    """Whether ``typed`` names ``character`` exactly (any case) for ``viewer`` (#5403).

    For a command that matches a typed name against its own rows (a combat ally, a round
    participant): the name of the face worn now always matches, and the real name matches only
    where the viewer may know it (their own character, staff or a GM acting as a GM, a face
    seen through, or a face that hides nothing). ``narrow_to_worn_names`` applies the same two
    rules to a search. Here a mask also matches by the words the viewer sees in place of a
    name, which a search does not match (#5703).
    """
    wanted = typed.strip().lower()
    if not wanted:
        return False
    return any(name.lower() == wanted for name in _names_reaching(viewer, character))


def someone_called(viewer: ObjectDB, people: list[ObjectDB], typed: str) -> ObjectDB | None:
    """The one of ``people`` that ``typed`` names for ``viewer``, or None.

    A whole name wins. Failing that, one word of a name does ("Bram" for Bram Holloway) when
    it is a word of one person's name only. The web composer takes any such word for somebody
    here (``personWords`` in ``frontend/src/game/composerLine.ts``).
    """
    whole = next((each for each in people if matches_typed_name(viewer, each, typed)), None)
    if whole is not None:
        return whole
    word = typed.strip().lower()
    called = [
        each
        for each in people
        if any(word in _NAME_WORD.findall(name.lower()) for name in _names_reaching(viewer, each))
    ]
    return called[0] if len(called) == 1 else None


def face_called(viewer: ObjectDB, character: ObjectDB, typed: str) -> Persona:
    """Which face of ``character``, found by a search, ``typed`` names for ``viewer`` (#5403).

    A record is about the face that was named: the character's own face when the viewer
    typed their real name and may know it, otherwise the face worn now.
    """
    wanted = typed.strip().lower()
    sheet = character.character_sheet
    worn = active_persona_for_sheet(sheet)
    if worn.name.lower().startswith(wanted):
        return worn
    if _knows_real_name(viewer, character) and character.key.lower().startswith(wanted):
        return sheet.primary_persona
    return worn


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
    knows_all = finds_by_real_name(searcher)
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
