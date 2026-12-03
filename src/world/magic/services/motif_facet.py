"""Player-facing Motif facet-binding services (#5021).

A player ties a staff-authored ``Facet`` (Wolf, Silk, Scythe) to one of their *claimed*
resonances, writing the ``MotifResonanceAssociation`` row four readers already use: the
facet gate on thread perks (``ThreadPerk.required_facet``, checked when a perk is bought),
the facet route for ritual offerings (``services/drift.py``), the cast-narration fallback
and the sheet's Motif section. The sibling of ``services/motif_style.py``, with two
differences the owner ruled (#5021): one facet may sit on several of a character's
resonances (no move semantics), and a facet a held perk needs cannot be removed until that
perk is refunded. Binding and unbinding are free.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction

from world.magic.exceptions import (
    FacetBindingCapExceeded,
    FacetNeededByFlourish,
    FacetNotBound,
    StyleResonanceUnclaimed,
)
from world.magic.models import (
    CharacterResonance,
    Motif,
    MotifResonance,
    MotifResonanceAssociation,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Facet, Resonance


def bind_motif_facet(
    sheet: CharacterSheet, facet: Facet, resonance: Resonance
) -> MotifResonanceAssociation:
    """Tie *facet* to *resonance* on *sheet*'s motif, creating the substrate lazily.

    Idempotent when the facet is already tied there. Raises ``StyleResonanceUnclaimed``
    when the character hasn't claimed the resonance and ``FacetBindingCapExceeded`` at the
    per-resonance cap (``MotifResonanceAssociation.MAX_PER_RESONANCE``).
    """
    if not CharacterResonance.objects.filter(character_sheet=sheet, resonance=resonance).exists():
        raise StyleResonanceUnclaimed

    with transaction.atomic():
        Motif.objects.get_or_create(character=sheet)
        # Lock the character's Motif so two binds at once cannot both pass the cap count.
        motif = Motif.objects.select_for_update().get(character=sheet)
        motif_resonance, _ = MotifResonance.objects.get_or_create(motif=motif, resonance=resonance)
        existing = MotifResonanceAssociation.objects.filter(
            motif_resonance=motif_resonance, facet=facet
        ).first()
        if existing is not None:
            return existing
        try:
            return MotifResonanceAssociation.objects.create(
                motif_resonance=motif_resonance, facet=facet
            )
        except ValidationError as exc:
            raise FacetBindingCapExceeded from exc


def unbind_motif_facet(sheet: CharacterSheet, facet: Facet, resonance: Resonance) -> None:
    """Remove *sheet*'s tie of *facet* to *resonance*.

    Raises ``FacetNotBound`` when there is no such tie, and ``FacetNeededByFlourish`` when
    it is the motif's last tie of that facet and she holds a thread perk that needs it (the
    perk would stop qualifying).
    """
    with transaction.atomic():
        # Same lock as bind, so a bind and an unbind on one Motif never interleave.
        Motif.objects.select_for_update().filter(character=sheet).first()
        association = MotifResonanceAssociation.objects.filter(
            motif_resonance__motif__character=sheet,
            motif_resonance__resonance=resonance,
            facet=facet,
        ).first()
        if association is None:
            raise FacetNotBound
        still_carried = (
            MotifResonanceAssociation.objects.filter(
                motif_resonance__motif__character=sheet, facet=facet
            )
            .exclude(pk=association.pk)
            .exists()
        )
        if not still_carried:
            _refuse_if_a_held_perk_needs(sheet, facet)
        association.delete()


def _refuse_if_a_held_perk_needs(sheet: CharacterSheet, facet: Facet) -> None:
    """Refuse while she holds a perk (held, never refunded) whose ``required_facet`` is ``facet``.

    A perk on a retired thread never works again, so it does not hold the facet.
    """
    from world.magic.models import ThreadPerkHolding  # noqa: PLC0415

    holding = (
        ThreadPerkHolding.objects.filter(
            thread__owner=sheet,
            thread__retired_at__isnull=True,
            perk__required_facet=facet,
        )
        .held()
        .select_related("perk")
        .first()
    )
    if holding is not None:
        raise FacetNeededByFlourish(holding.perk.name)


def tie_creation_facets(
    motif_resonance: MotifResonance, facet_ids: list[int]
) -> list[MotifResonanceAssociation]:
    """Tie a new character's creation facet picks to their gift resonance (CG finalize).

    ``motif_resonance`` is the one ``seed_motif_from_gift_resonance`` returned. The picks
    were validated on the draft (distinct, existing, at most the cap); a facet deleted
    since is skipped. Idempotent.
    """
    from world.magic.models import Facet  # noqa: PLC0415

    facets = Facet.objects.in_bulk(facet_ids)
    return [
        MotifResonanceAssociation.objects.get_or_create(
            motif_resonance=motif_resonance, facet=facets[facet_id]
        )[0]
        for facet_id in facet_ids
        if facet_id in facets
    ]


def motif_facet_bindings(sheet: CharacterSheet) -> list[MotifResonanceAssociation]:
    """Return the sheet's facet ties (empty when no Motif exists)."""
    return list(
        MotifResonanceAssociation.objects.filter(motif_resonance__motif__character=sheet)
        .select_related("facet", "motif_resonance__resonance")
        .order_by("motif_resonance__resonance__name", "facet__name")
    )
