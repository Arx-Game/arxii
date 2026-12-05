"""Body markings (#2985): grant, removal, visibility, and reveal/cover state.

Markings are features of a specific body (``FormMarking.form`` → ``CharacterForm``).
A viewer reads the true form's markings, or a kit disguise's while one is worn
(``appearance.presented_form``); a shapeshift does not change which show. The true
form's markings a kit covers are what a look can find beneath it (#5403).
Markings carry no visibility state of their own: the shared skin predicate decides
(``world.items.services.appearance.covered_regions`` — a marking shows iff every
worn layer at its region is see-through: exposing cut, sheer material, or worn
open via the show verb). A persona or kit that says how it hides a marking keeps
it from a viewer until a look turns it up (#5403).

``grant_marking`` is the single write seam — CG finalization, staff grants, and
the future combat/soulfray scar writers (TehomCD's domain) all land through it.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from django.db.models import Q

from core_management.permissions import is_staff_observer
from world.forms.constants import MarkingKind, MarkingSource
from world.forms.models import (
    CharacterForm,
    CharacterFormState,
    FormMarking,
    FormType,
    HiddenFeature,
)
from world.forms.types import NOTHING_REVEALED, AppearanceReveal

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona


def ensure_true_form(sheet: CharacterSheet) -> CharacterForm:
    """Return the sheet's TRUE form, creating a bare one (and its form state) if absent.

    A finalized character legally has no form when their species declares no
    required ``SpeciesFormTrait`` rows (``_create_true_form`` early-returns), so
    marking writers must not assume one exists.
    """
    form, created = CharacterForm.objects.get_or_create(character=sheet, form_type=FormType.TRUE)
    if created:
        CharacterFormState.objects.get_or_create(character=sheet, defaults={"active_form": form})
    return form


def grant_marking(  # noqa: PLR0913 — the seam mirrors FormMarking's columns
    sheet: CharacterSheet,
    *,
    body_region: str,
    kind: str,
    name: str,
    description: str = "",
    source: str = MarkingSource.GM_GRANT,
) -> FormMarking:
    """Create a marking on ``sheet``'s TRUE form — the single write seam (#2985)."""
    form = ensure_true_form(sheet)
    return FormMarking.objects.create(
        form=form,
        body_region=body_region,
        kind=MarkingKind(kind),
        name=name,
        description=description,
        source=MarkingSource(source),
    )


def remove_marking(marking: FormMarking) -> None:
    """Delete a marking (admin-only surface in MVP — magical removal later)."""
    marking.delete()


def marking_detail_key(marking_id: int) -> str:
    """The detail key of one marking, as an ``AppearanceReveal`` names it (#5403)."""
    return f"marking:{marking_id}"


def _said_hidden_ids(sheet: CharacterSheet, persona: Persona | None = None) -> set[int]:
    """The markings a face says how it hides: the persona's rows and a worn kit's.

    ``persona`` is the face read; without one it is the face worn now. A kit's rows count
    only for the face worn now.
    """
    from world.forms.services.appearance import worn_overlay  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    boxes = Q(pk__in=[])
    with contextlib.suppress(Persona.DoesNotExist):
        boxes |= Q(box__persona=persona or active_persona_for_sheet(sheet))
    overlay = worn_overlay(sheet, persona)
    if overlay is not None:
        boxes |= Q(box__disguise_form=overlay)
    return set(
        HiddenFeature.objects.filter(boxes, marking__isnull=False).values_list(
            "marking_id", flat=True
        )
    )


def _face_markings(
    sheet: CharacterSheet, persona: Persona | None = None
) -> tuple[list[FormMarking], list[FormMarking]]:
    """The markings a face puts on show, and the true form's that a worn kit covers.

    A kit's markings go with the face worn now; any other face has the true form's and
    covers none.
    """
    from world.forms.services.appearance import presented_form, worn_overlay  # noqa: PLC0415

    kit_worn = worn_overlay(sheet, persona) is not None
    form = presented_form(sheet, pierced=not kit_worn)
    shown = list(form.markings.all()) if form is not None else []
    true_form = presented_form(sheet, pierced=True) if kit_worn else None
    beneath = list(true_form.markings.all()) if true_form is not None else []
    return shown, beneath


def _needs_a_look(
    marking: FormMarking,
    *,
    said_hidden: set[int],
    beneath: set[int],
    clothed: set[str],
) -> bool:
    """Whether ``marking`` shows only to a viewer whose reveal has its key.

    The face says how it hides it, or a worn kit covers it and no clothing does. What only
    clothing covers is never found.
    """
    return marking.pk in said_hidden or (
        marking.pk in beneath and marking.body_region not in clothed
    )


def revealable_marking_keys(
    sheet: CharacterSheet, *, persona: Persona | None = None
) -> frozenset[str]:
    """The keys of the markings a look could still turn up.

    Those the face hides, and the true form's that a worn kit covers. Server side only:
    sending the keys to a viewer would say that something is hidden.
    """
    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    shown, beneath = _face_markings(sheet, persona)
    said_hidden = _said_hidden_ids(sheet, persona)
    beneath_ids = {marking.pk for marking in beneath}
    clothed = covered_regions(sheet.character) if beneath else set()
    return frozenset(
        marking_detail_key(marking.pk)
        for marking in (*shown, *beneath)
        if _needs_a_look(marking, said_hidden=said_hidden, beneath=beneath_ids, clothed=clothed)
    )


def visible_markings_for(
    character: ObjectDB,
    observer: object | None = None,
    *,
    reveal: AppearanceReveal = NOTHING_REVEALED,
) -> list[FormMarking]:
    """Markings of ``character`` visible to ``observer`` (#2985).

    A worn kit presents its own markings and covers the true form's, since identifying
    marks are exactly what a disguise exists to hide. A reveal that has a covered marking's
    key reads it beside the kit's (#5403), and ``reveal.everything`` reads both in full.
    The owner and staff, asking with no reveal, read the true form's alone.

    Markings hold no state of their own. One that the face says it hides, or that the kit
    covers, is hidden until ``reveal`` finds it; otherwise it shows iff every worn layer at
    its region is see-through (cut/material/worn-open).

    Missing form state or form ⇒ ``[]``, never a raise.
    """
    from world.forms.services.appearance import presented_form  # noqa: PLC0415
    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    bypass = observer is character or is_staff_observer(observer)
    sheet = character.character_sheet
    if sheet is None:
        return []
    if bypass and not reveal.everything:
        form = presented_form(sheet, pierced=True)
        return list(form.markings.all()) if form is not None else []
    shown, beneath = _face_markings(sheet)
    markings = [*shown, *beneath]
    if not markings or reveal.everything:
        return markings
    clothed = covered_regions(character)
    said_hidden = _said_hidden_ids(sheet)
    beneath_ids = {marking.pk for marking in beneath}
    return [
        marking
        for marking in markings
        if (
            reveal.shows(marking_detail_key(marking.pk))
            if _needs_a_look(marking, said_hidden=said_hidden, beneath=beneath_ids, clothed=clothed)
            else marking.pk not in beneath_ids and marking.body_region not in clothed
        )
    ]


def marking_is_concealed(character: ObjectDB, marking: FormMarking) -> bool:
    """Whether ``marking`` is currently hidden by the worn layers at its region."""
    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    return marking.body_region in covered_regions(character)
