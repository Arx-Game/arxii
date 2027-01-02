"""The Real Person Service: who is behind a face (#5403, ADR-5403-C).

One of the three services that find another person. The other two are ``name_search`` (someone
I can see) and ``known_faces`` (a face I know). This one answers two separate questions, and a
caller asks only the one it needs:

- Which CHARACTER is behind this, in character: GM and staff tools, a clicked face an action
  has already been allowed to reach, and the ties between two characters. The player is never
  read.
- Which PLAYER is behind this, out of character only: ``page`` and the consent blacklist.

Neither answer causes a real name to be shown to a viewer who does not know it: both hand back
rows, and the caller words its reply for the viewer.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Q
from evennia.utils import search

from core.plain_names import NAME_LOOKUPS, rows_called
from world.character_sheets.models import CharacterSheet

if TYPE_CHECKING:
    from collections.abc import Iterator

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.roster.models import RosterTenure
    from world.scenes.models import Persona


# Set only inside this module's GM lookups. Evennia's search takes no argument that would
# reach ``get_search_result``, so the lookup is marked here for its duration.
_GM_TOOL_ASKING: ContextVar[bool] = ContextVar("gm_tool_asking", default=False)


@contextmanager
def _as_gm_tool(gate_passed: bool) -> Iterator[None]:
    token = _GM_TOOL_ASKING.set(gate_passed)
    try:
        yield
    finally:
        _GM_TOOL_ASKING.reset(token)


def gm_tool_asking() -> bool:
    """Whether the name lookup now running is a GM tool's whose gate passed."""
    return _GM_TOOL_ASKING.get()


# --- Which character, in character ---------------------------------------------------


def character_behind(persona: Persona) -> ObjectDB:
    """The character wearing or owning ``persona``."""
    return persona.character_sheet.character


def find_for_gm_tool(
    searcher: ObjectDB,
    typed: str,
    *,
    gate_passed: bool = True,
    **search_kwargs: Any,
) -> Any:
    """A GM tool's ``searcher.search``: a masked character is also found by real name.

    Pass ``gate_passed`` False where the tool's gate was passed without GM standing (a scene
    owner, a story owner); the search then answers as any player's does. ``search_kwargs`` are
    Evennia's own (``global_search``, ``quiet``).
    """
    with _as_gm_tool(gate_passed):
        return searcher.search(typed, **search_kwargs)


def sheet_in_room_for_gm_tool(
    # Any puppet may type a GM verb: a player's character, a GM's or staff's.
    caller: ObjectDB,  # noqa: OBJECTDB_PARAM
    name_or_id: str,
    *,
    room: object,
    gate_passed: bool = True,
) -> CharacterSheet:
    """``resolve_character_sheet_in_room`` for a GM tool: see ``find_for_gm_tool``.

    Raises ``CommandError`` when no one in ``room`` answers to ``name_or_id``.
    """
    from commands.utils.gm_resolution import resolve_character_sheet_in_room  # noqa: PLC0415

    with _as_gm_tool(gate_passed):
        return resolve_character_sheet_in_room(caller, name_or_id, room=room)


def sheets_by_real_name(typed: str) -> QuerySet[CharacterSheet]:
    """Every character whose real name is ``typed`` (any case), whatever face they wear."""
    return rows_called(CharacterSheet.objects.all(), "character__db_key", typed)


def rows_by_real_name(queryset: QuerySet, sheet_field: str, typed: str) -> QuerySet:
    """The rows whose ``sheet_field`` character has the real name ``typed`` (any case)."""
    return rows_called(queryset, f"{sheet_field}__character__db_key", typed)


def sheet_by_any_name(typed: str) -> CharacterSheet | None:
    """A staff tool's lookup: the character called ``typed``, by real name or any face."""
    name = typed.strip()
    if not name:
        return None
    for lookup in NAME_LOOKUPS:
        sheet = (
            CharacterSheet.objects.filter(
                Q(**{f"character__db_key__{lookup}": name})
                | Q(**{f"personas__name__{lookup}": name})
            )
            .distinct()
            .first()
        )
        if sheet is not None:
            return sheet
    return None


# --- Which player, out of character only ---------------------------------------------


def objects_for_page(typed: str) -> list[ObjectDB]:
    """What ``page <typed>`` may mean: the real name or an alias, whatever is worn."""
    from world.apartments.doors import without_apartment_doors  # noqa: PLC0415

    found = list(search.object_search(typed, exact=True))
    if not found:
        found = [sheet.character for sheet in sheets_by_real_name(typed)]
    return without_apartment_doors(found)


def player_tenure_behind(persona: Persona | None) -> RosterTenure | None:
    """The current tenure of the player behind ``persona``, or None when nobody plays it."""
    if persona is None:
        return None
    try:
        entry = persona.character_sheet.roster_entry
    except (AttributeError, ObjectDoesNotExist):
        return None
    return entry.current_tenure if entry is not None else None
