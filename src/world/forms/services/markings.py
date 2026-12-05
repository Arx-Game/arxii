"""Body markings (#2985): grant, removal, visibility, and reveal/cover state.

Markings are features of a specific body (``FormMarking.form`` → ``CharacterForm``).
A viewer reads the true form's markings, or a kit disguise's while one is worn
(``appearance.presented_form``); a shapeshift does not change which show.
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


def revealable_marking_keys(
    sheet: CharacterSheet, *, persona: Persona | None = None
) -> frozenset[str]:
    """The keys of the markings a look could still turn up: those the face hides.

    Server side only: sending the keys to a viewer would say that something is hidden.
    """
    from world.forms.services.appearance import presented_form, worn_overlay  # noqa: PLC0415

    # A kit's markings go with the face worn now; any other face has the true form's.
    form = presented_form(sheet, pierced=worn_overlay(sheet, persona) is None)
    if form is None:
        return frozenset()
    shown = {marking.pk for marking in form.markings.all()}
    return frozenset(marking_detail_key(pk) for pk in _said_hidden_ids(sheet, persona) & shown)


def visible_markings_for(
    character: ObjectDB,
    observer: object | None = None,
    *,
    reveal: AppearanceReveal = NOTHING_REVEALED,
) -> list[FormMarking]:
    """Markings of ``character`` visible to ``observer`` (#2985).

    Resolves the *presented* form first (``appearance.presented_form``): an unpierced
    fake overlay presents the overlay form's markings — identifying marks are
    exactly what a disguise exists to hide. MVP "unpierced" is every observer
    except self/staff, mirroring ``visible_worn_items_for``'s bypass contract;
    per-viewer ``PersonaDiscovery`` piercing is out of scope. Markings hold no
    state of their own. One is hidden when the face worn now says how it hides it
    (#5403), until ``reveal`` finds it; otherwise it shows iff every worn layer at
    its region is see-through (cut/material/worn-open).

    Missing form state or form ⇒ ``[]``, never a raise.
    """
    from world.forms.services.appearance import presented_form  # noqa: PLC0415
    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    bypass = observer is character or is_staff_observer(observer)
    sheet = character.character_sheet
    form = presented_form(sheet, pierced=bypass) if sheet is not None else None
    if form is None:
        return []
    markings = list(form.markings.all())
    if not markings or bypass or reveal.everything:
        return markings
    covered = covered_regions(character)
    said_hidden = _said_hidden_ids(sheet)
    return [
        marking
        for marking in markings
        if (
            reveal.shows(marking_detail_key(marking.pk))
            if marking.pk in said_hidden
            else marking.body_region not in covered
        )
    ]


def marking_is_concealed(character: ObjectDB, marking: FormMarking) -> bool:
    """Whether ``marking`` is currently hidden by the worn layers at its region."""
    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    return marking.body_region in covered_regions(character)
