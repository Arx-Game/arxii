"""Per-viewer persona display resolution (#1109, slice 2).

The viewer is ONE character: the sheet of the character doing the looking (#4413). What the
account's other characters discovered or see through is theirs, not this one's; a player on
Hobb meets a stranger Maud has unmasked, a reminder that Hobb does not know. Only staff are
universal discoverers (#1279). How a persona's name renders to that viewer:

- **The viewer's own faces** (the personas on the viewer's sheet) and **named public faces**
  render by their real name. A character is never restricted from its own identities.
- **Anonymous faces** (`is_fake_name`) the viewer has **discovered** (a ``PersonaDiscovery``
  row of this sheet's) render as ``"<mask> (<real>)"`` — the presented face, with the real
  identity pierced in parens. The parens are load-bearing: presenting under a mask is easy to
  lose track of, and a GM running a scene needs to know who they're actually looking at.
- **Anonymous faces** the viewer has not discovered render as a composed **sdesc**. Sight
  through a kind of disguise (#4396) never reveals one here: since #5337 it is a bonus on the
  identification check (``world.forms.services.identification``), and only a check or a
  discovery reveals a face.

Callers hand the resolvers the viewing character's sheet: ``obj.character_sheet`` for a
puppet or an actor, ``view.acting_persona.character_sheet`` for a web request (the character
this browser tab plays, ``ActingPersonaMixin``).

``build_persona_display_map`` resolves a whole page of personas from the viewer's own kept
discoveries (``CharacterSheet.cached_persona_discoveries``), so the interaction feed stays
query-bounded and a repeat costs nothing (#5642).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import inflect

from world.scenes.constants import PersonaType
from world.scenes.models import Persona

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from world.character_sheets.models import CharacterSheet

# Apparent gender for the anonymous-face short description (#1109): from the gender the face
# presents (#5403); non-binary and unfilled render as "person".
_GENDER_NOUN = {"male": "man", "female": "woman"}
_INFLECT = inflect.engine()


def compose_sdesc(persona: Persona) -> str:
    """An anonymous face's short description: ``"a man/woman/person wearing a <mask name>"``.

    The mask's article is the right one for its name ("an owl mask"), and one the player
    typed is never doubled. The noun is the gender the face presents, never the
    character's real one (#5403): a mask or kit that claims none reads "person", and so
    does a full-concealment disguise (#1272).
    """
    return _compose_sdescs([persona])[persona.pk]


def _compose_sdescs(personas: Sequence[Persona]) -> dict[int, str]:
    """``compose_sdesc`` for a whole page of faces, by persona id."""
    from world.forms.services.appearance import face_kinds  # noqa: PLC0415

    kinds = face_kinds(personas)
    sdescs = {}
    for persona in personas:
        gender = kinds[persona.pk].gender
        noun = _GENDER_NOUN.get(gender.key, "person") if gender is not None else "person"
        sdescs[persona.pk] = f"a {noun} wearing {_with_indefinite_article(persona.name)}"
    return sdescs


def mask_description(persona: Persona | None) -> str:
    """The prose a viewer who has not seen through ``persona`` reads in place of the real one.

    A mask's own description (#4033), written by its player. The PRIMARY face has none: its
    prose is the character's real description, which a viewer reads only when
    ``written_description_revealed_to_viewer`` says so. Empty for a mask whose player wrote
    nothing.
    """
    if persona is None or persona.persona_type == PersonaType.PRIMARY:
        return ""
    return persona.description


def kit_hides_written_description(sheet: CharacterSheet) -> bool:
    """Whether a kit disguise over the character's own face withholds their description (#5403).

    This is about the person standing in the room (``look`` and ``glance``). The roster page
    and entry never change for a kit (ADR-5403-F). The caller exempts the character and
    staff. No ``PersonaDiscovery`` lifts it: with no mask under the kit there is no identity
    link to discover. The text is kept and reads again once the kit comes off.
    """
    state = sheet.form_state_or_none
    if state is None or state.active_fake_overlay_id is None:
        return False
    # The persona is read only under a kit. A kit over a mask follows the mask's own rule.
    return sheet.active_persona_id is None or sheet.active_persona_id == sheet.primary_persona.pk


def written_description_revealed_to_viewer(
    persona: Persona,
    *,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> bool:
    """Whether this viewer reads the real written description of ``persona``'s character."""
    if _is_own_face(persona, viewer_sheet) or is_staff:
        return True
    if kit_hides_written_description(persona.character_sheet):
        return False
    return identity_revealed_to_viewer(persona, viewer_sheet=viewer_sheet)


def _with_indefinite_article(name: str) -> str:
    """*name* with the indefinite article English wants, typed by the player or not.

    ``inflect`` (Evennia's own dependency) drops a leading "a"/"an" the player typed and
    picks the right one, so "a scarred sellsword" and "scarred sellsword" both read
    "a scarred sellsword", and "owl mask" reads "an owl mask" (#4802). A name that begins
    with "the" already has its article: "the Stag".
    """
    if name.lower().startswith("the "):
        return name
    return _INFLECT.a(name)


def _build_revealed_map(
    fake_ids: list[int],
    viewer_sheet: CharacterSheet | None,
) -> dict[int, Persona]:
    """The viewer's own discoveries, as a map of fake persona pk → revealed persona. No query
    once her sheet has them."""
    if not fake_ids or viewer_sheet is None:
        return {}
    revealed: dict[int, Persona] = {}
    for discovery in viewer_sheet.cached_persona_discoveries:
        if discovery.persona_id in fake_ids:
            revealed[discovery.persona_id] = discovery.linked_to
        if discovery.linked_to_id in fake_ids:
            revealed[discovery.linked_to_id] = discovery.persona
    return revealed


def _staff_reveal(persona: Persona) -> tuple[str, bool]:
    """Staff always see the real identity behind a mask (#1279).

    Staff are treated as universal discoverers: a fake-name persona renders as
    ``"<mask> (<real>)"`` where ``<real>`` is the character sheet's primary persona
    — the same reveal format a player gets after discovery, without needing a
    PersonaDiscovery row.
    """
    primary = persona.character_sheet.primary_persona
    if primary is not None and primary.pk != persona.pk:
        return f"{persona.name} ({primary.name})", True
    return persona.name, False


def _is_own_face(persona: Persona, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether ``persona`` is one of the viewing character's own faces (#4413).

    Own = on the viewer's sheet. The faces of the account's other characters are not this
    character's; while playing Hobb, Maud's mask is a stranger's mask.
    """
    return viewer_sheet is not None and persona.character_sheet_id == viewer_sheet.pk


def _resolve_single_display(
    persona: Persona,
    viewer_sheet: CharacterSheet | None,
    revealed: dict[int, Persona],
    sdescs: dict[int, str],
    *,
    is_staff: bool = False,
) -> tuple[str, bool, bool]:
    """Return ``(display_name, is_discovered, reveal_allowed)`` for one persona.

    ``reveal_allowed`` is the identity-reveal predicate (#2378): True whenever the viewer may
    know who is really behind this persona, by ``identity_revealed_to_viewer`` (#5403): their
    own face, a PRIMARY face, staff or a discovered mask. A named alter ego renders its own
    name and is not revealed. Consumers that need to gate a *different* piece of
    identity-linked data (e.g. the shared character-sheet id behind an endorsement target) key
    off this flag rather than ``is_discovered``, since a PRIMARY face is revealed without
    ever going through discovery.
    """
    if _is_own_face(persona, viewer_sheet) or not persona.is_fake_name:
        revealed_here = identity_revealed_to_viewer(
            persona, viewer_sheet=viewer_sheet, is_staff=is_staff
        )
        return persona.name, False, revealed_here
    if is_staff:
        name, is_discovered = _staff_reveal(persona)
        return name, is_discovered, True
    if persona.pk in revealed:
        # A link to another mask names the pair, not the person: only a trail to the
        # character's own face clears the viewer.
        cleared = _knows_who_wears(persona, viewer_sheet)
        return f"{persona.name} ({revealed[persona.pk].name})", True, cleared
    return sdescs[persona.pk], False, False


def build_persona_display_map(
    personas: Iterable[Persona],
    *,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> dict[int, tuple[str, bool, bool]]:
    """Map each persona's pk -> ``(display_name, is_discovered, reveal_allowed)`` (#1109, #2378).

    ``viewer_sheet`` is the one character doing the looking (#4413); None is a viewer who
    plays nobody (a stranger to every mask). An anonymous, non-owned persona is looked up in
    the discoveries the viewer's sheet keeps. Owned and named-public personas resolve to
    their real name. When ``is_staff`` is True no discovery is read:
    staff are universal discoverers (#1279). ``reveal_allowed`` (see
    ``_resolve_single_display``) is the shared per-viewer identity-reveal predicate — reuse it
    instead of re-deriving reveal logic for any other identity-linked field.
    """
    unique = {p.pk: p for p in personas}
    # Owned faces are never restricted — resolved as the real name without a discovery lookup.
    fake_ids = [
        p.pk for p in unique.values() if p.is_fake_name and not _is_own_face(p, viewer_sheet)
    ]
    # Staff don't need discovery rows — they see through every mask (#1279).
    revealed = {} if is_staff else _build_revealed_map(fake_ids, viewer_sheet)
    unseen = [] if is_staff else [unique[pk] for pk in fake_ids if pk not in revealed]
    sdescs = _compose_sdescs(unseen)
    return {
        persona.pk: _resolve_single_display(
            persona, viewer_sheet, revealed, sdescs, is_staff=is_staff
        )
        for persona in unique.values()
    }


def resolve_display_for_viewer(
    persona: Persona,
    *,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> tuple[str, bool]:
    """Resolve one persona's ``(display_name, is_discovered)`` for one viewer (#1109).

    The single-target form of ``build_persona_display_map`` — for the look / room-contents
    paths, which resolve one character at a time. ``viewer_sheet`` is the looking character's
    sheet (#4413), None for a viewer who plays nobody. Own faces and named-public faces render
    real; a discovered anonymous face reveals; otherwise the composed sdesc. One discovery
    query, and only for an anonymous, non-owned face. When ``is_staff`` is True, the discovery
    query is skipped — staff are universal discoverers (#1279).
    """
    if _is_own_face(persona, viewer_sheet) or not persona.is_fake_name:
        return persona.name, False
    if is_staff:
        return _staff_reveal(persona)
    linked = _discovered_link(persona, viewer_sheet)
    if linked is not None:
        return f"{persona.name} ({linked.name})", True
    return compose_sdesc(persona), False


def _discovered_link(persona: Persona, viewer_sheet: CharacterSheet | None) -> Persona | None:
    """The face the viewer's own ``PersonaDiscovery`` links to ``persona``, or None."""
    if viewer_sheet is None:
        return None
    # The viewer's own discoveries, cached on the sheet: asking again costs nothing (#5403).
    discovery = next(
        (
            row
            for row in viewer_sheet.cached_persona_discoveries
            if persona.pk in (row.persona_id, row.linked_to_id)
        ),
        None,
    )
    if discovery is None:
        return None
    return discovery.linked_to if discovery.persona_id == persona.pk else discovery.persona


def _faces_linked_to(face_id: int, viewer_sheet: CharacterSheet) -> Iterator[Persona]:
    """The faces the viewer's own discoveries join to the face ``face_id``, one step away."""
    for row in viewer_sheet.cached_persona_discoveries:
        if face_id in (row.persona_id, row.linked_to_id):
            yield row.linked_to if row.persona_id == face_id else row.persona


def _knows_who_wears(persona: Persona, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether the viewer's discoveries lead from ``persona`` to its character's own face.

    A link between two masks says they are one figure and not who that figure is, so the
    trail is followed from face to face until it reaches the PRIMARY face (#5403). Read from
    the viewer's cached discoveries, so asking again costs nothing.
    """
    if viewer_sheet is None:
        return False
    seen = {persona.pk}
    unread = [persona.pk]
    while unread:
        for other in _faces_linked_to(unread.pop(), viewer_sheet):
            if other.pk in seen:
                continue
            if (
                other.persona_type == PersonaType.PRIMARY
                and other.character_sheet_id == persona.character_sheet_id
            ):
                return True
            seen.add(other.pk)
            unread.append(other.pk)
    return False


def identity_revealed_to_viewer(
    persona: Persona,
    *,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> bool:
    """Whether this viewer may see the real character behind ``persona`` (#1325, #4030).

    The one rule for identity-linked prose (the free-text description on the sheet and in
    ``look``): the viewer's own face, staff, the PRIMARY public face and a mask the viewer
    has traced to the character's own face reveal; a named alt (its link to the primary
    stays hidden), an undiscovered mask and a mask linked only to another mask or alt do
    not. The viewer is the one character doing the looking (#4413). One discovery query,
    only for an anonymous face the viewer doesn't own.
    """
    if _is_own_face(persona, viewer_sheet) or is_staff:
        return True
    if not persona.is_fake_name:
        return persona.persona_type == PersonaType.PRIMARY
    return _knows_who_wears(persona, viewer_sheet)


def sheet_id_for_viewer(view: Any, *, sheet_id: int, face: Persona | None) -> int | None:
    """``sheet_id`` when this view's viewer may link ``face`` to it, else None (#5403).

    ``view`` is the DRF view the request came through (an ``ActingPersonaMixin`` view), or
    None when there is none: then only what everyone may see. For a payload that carries a
    record's character beside the face it was made with. A PRIMARY face is linked for
    everyone. The account that plays the character and staff get the id for any face; anyone
    else only when ``identity_revealed_to_viewer`` allows, read as the character this tab
    acts as (``view.acting_persona``). No face (a removed mask) hides it from them.
    """
    if face is not None and identity_revealed_to_viewer(face, viewer_sheet=None):
        return sheet_id
    user = view.request.user if view is not None else None
    if user is None or not user.is_authenticated:
        return None
    if user.is_staff or sheet_id in user.played_character_sheet_ids:
        return sheet_id
    if face is None:
        return None
    acting = view.acting_persona
    viewer_sheet = acting.character_sheet if acting is not None else None
    if not identity_revealed_to_viewer(face, viewer_sheet=viewer_sheet):
        return None
    return sheet_id
