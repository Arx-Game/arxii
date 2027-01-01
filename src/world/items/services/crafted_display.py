"""Crafted-provenance display line (#2878), with what a piece is made of and set with (#6158).

The examine layer at the bottom of an item's description: the mechanical
line rendered as prose ("Of divine quality, quite menacing and slightly
alluring."), then the persona-scoped credits ("Designed by X; crafted by
Y."). The ladders' names ARE the display grammar — no translation layer.

Shared by the telnet appearance section and the web serializer field so the
two surfaces can never drift.

The credits are shown only to the people they name (#5423): the maker, the designer and the
person the piece was made for, and staff. Anyone else learns them by studying the piece
(``world.forms.services.study``), which reads ``credit_sentences``. Quality, form and accents
are the piece's appearance and stay visible to everyone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.text import with_indefinite_article

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.items.crafting.models import ItemAccent
    from world.items.models import ItemInstance
    from world.scenes.models import Persona


def _accent_phrase(accent: ItemAccent) -> str:
    adjective = accent.target.styleable_adjective or accent.target.name
    return f"{accent.level.name} {adjective}"


def _primary_or_none(sheet: CharacterSheet | None) -> Persona | None:
    """The sheet's PRIMARY persona, or None (broken invariant / no sheet)."""
    if sheet is None:
        return None
    from world.scenes.models import Persona  # noqa: PLC0415

    try:
        return sheet.primary_persona
    except Persona.DoesNotExist:
        return None


def _join_prose(parts: list[str]) -> str:
    if len(parts) <= 1:
        return parts[0] if parts else ""
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _credit_sentences(
    instance: ItemInstance, maker: Persona | None, designer: Persona | None
) -> list[str]:
    """ "Made by X for Y." and "Designed by Z." (one "Made and designed by X" when the maker
    also wrote the design)."""
    made_for = instance.dedicated_to_persona
    for_clause = f" for {made_for.name}" if made_for is not None else ""
    same = maker is not None and designer is not None and designer.pk == maker.pk
    if same:
        return [f"Made and designed by {maker.name}{for_clause}."]
    sentences: list[str] = []
    if maker is not None:
        sentences.append(f"Made by {maker.name}{for_clause}.")
    elif made_for is not None:
        sentences.append(f"Made for {made_for.name}.")
    if designer is not None:
        sentences.append(f"Designed by {designer.name}.")
    return sentences


def _facet_workers(instance: ItemInstance) -> list[str]:
    """Names of the artists who did crafting-service work on it, in order, once each."""
    workers: list[str] = []
    for sale in instance.cached_service_sales:
        seller = sale.seller_persona
        if seller is not None and seller.name not in workers:
            workers.append(seller.name)
    return workers


@dataclass(frozen=True)
class CreditedNames:
    """Who examine names on a piece (#4512): the maker, the designer and the facet workers."""

    maker: str | None
    designer: str | None
    facet_workers: list[str]


def _credit_personas(instance: ItemInstance) -> tuple[Persona | None, Persona | None]:
    """The maker's and the designer's personas, with the documented fallback
    (persona_display, then the sheet's primary persona)."""
    maker = instance.crafter_persona_display or _primary_or_none(instance.crafter_character_sheet)
    designer = instance.designer_persona_display or _primary_or_none(
        instance.designer_character_sheet
    )
    return maker, designer


def credited_names(instance: ItemInstance) -> CreditedNames:
    """The names examine credits on ``instance`` (the commission form previews them)."""
    maker, designer = _credit_personas(instance)
    return CreditedNames(
        maker=maker.name if maker is not None else None,
        designer=designer.name if designer is not None else None,
        facet_workers=_facet_workers(instance),
    )


def _facet_work_and_lineage(instance: ItemInstance) -> list[str]:
    """ "Facet work by W." for each artist who did crafting-service work on it, and
    "Worked from <name>." for what it was made from (marked when that is gone)."""
    sentences: list[str] = []
    workers = _facet_workers(instance)
    if workers:
        sentences.append(f"Facet work by {_join_prose(workers)}.")
    for row in instance.cached_lineage:
        source = row.source_item
        gone = source is None or source.destroyed_at is not None
        sentences.append(
            f"Worked from {row.source_name}, which is gone."
            if gone
            else f"Worked from {row.source_name}."
        )
    return sentences


def _materials_and_gems(instance: ItemInstance) -> list[str]:
    """ "Silk and Velvet Gown." and "Adorned with a Ruby and Lace." (#6158)."""
    materials = _join_prose([row.template.name for row in instance.cached_materials])
    sentences = [f"{materials} {instance.template.name}."] if materials else []
    ornaments = [adornment.gem_instance for adornment in instance.cached_adornments]
    if ornaments:
        # A gem is one stone. Lace and precious metal are not counted, so each is named once.
        names: list[str] = []
        for item in ornaments:
            if item.gem_or_none is not None:
                names.append(with_indefinite_article(item.display_name))
            elif item.display_name not in names:
                names.append(item.display_name)
        sentences.append(f"Adorned with {_join_prose(names)}.")
    return sentences


def _trophy_and_keepsake(instance: ItemInstance) -> list[str]:
    """ "Trophy of <deed>." for each active deed the piece is linked to, and the holder's
    keepsake words when they chose to show them (#4530). The words are the player's own and
    are shown as written; examine never says what a keepsake is worth."""
    sentences = [f"Trophy of {deed.title}." for deed in instance.cached_trophy_deeds]
    holder = instance.holder_character_sheet
    if holder is None:
        return sentences
    keepsake = next(
        (row for row in instance.cached_shown_keepsakes if row.character_sheet_id == holder.pk),
        None,
    )
    if keepsake is not None and keepsake.text:
        persona = _primary_or_none(holder)
        who = persona.name if persona is not None else "its holder"
        sentences.append(f"Kept as a keepsake by {who}: {keepsake.text}")
    return sentences


def _gone_sentence(instance: ItemInstance) -> str:
    """Why a piece that is no longer in play is gone, from the note on its last event: the
    record of who made and designed it outlives it (#4512)."""
    event = instance.ownership_events.order_by("-created_at", "-pk").first()
    # A give-up note reads "Given up to <being>: <reason>"; examine names the place, not the
    # machine reason after the colon.
    note = (
        event.notes.partition(":")[0].strip().rstrip(".")
        if event is not None and event.notes
        else ""
    )
    return f"Gone: {note}." if note else "It is gone."


def is_credited(instance: ItemInstance, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether ``viewer_sheet`` is named by the piece's credits: its maker, its designer or
    the person it was made for (#5423). Staff read every credit too."""
    if viewer_sheet is None:
        return False
    from core_management.permissions import is_staff_observer  # noqa: PLC0415

    maker, designer = _credit_personas(instance)
    named = {
        instance.crafter_character_sheet_id,
        instance.designer_character_sheet_id,
        *(
            persona.character_sheet_id
            for persona in (maker, designer, instance.dedicated_to_persona)
            if persona is not None
        ),
    }
    return viewer_sheet.pk in named or is_staff_observer(viewer_sheet.character)


def credit_sentences(instance: ItemInstance) -> list[str]:
    """The piece's credits: who made it, for whom, and who designed it (#2066, #4512)."""
    maker, designer = _credit_personas(instance)
    return _credit_sentences(instance, maker, designer)


def crafted_provenance_line(
    instance: ItemInstance, viewer_sheet: CharacterSheet | None = None
) -> str | None:
    """The mechanical + credits line for a crafted piece, or None.

    None for items with no quality tier, no accents, and no credits —
    found/spawned objects stay prose-only. The credits are in the line only when
    ``viewer_sheet`` is one of the people they name (``is_credited``, #5423).
    """
    sentences: list[str] = []

    quality = instance.quality_tier
    # cached_item_accents (not a fresh query): free when the equipment-walk
    # prefetch populated it, and cached on the idmapper instance thereafter —
    # keeps the warm-list endpoints at their locked query counts.
    accents = instance.cached_item_accents
    accent_prose = _join_prose([_accent_phrase(a) for a in accents])
    if quality is not None and accents:
        sentences.append(f"Of {quality.name.lower()} quality, {accent_prose}.")
    elif quality is not None:
        sentences.append(f"Of {quality.name.lower()} quality.")
    elif accents:
        sentences.append(f"{accent_prose[0].upper()}{accent_prose[1:]}.")

    sentences.extend(_materials_and_gems(instance))

    # Form (#2907): prose skin by wear family — garments have a "cut",
    # jewelry a "setting", everything else a "silhouette".
    silhouette = instance.effective_silhouette
    if silhouette is not None:
        sentences.append(f"Its {silhouette.prose_noun} is the {silhouette.name.lower()}.")

    # Credits (#2066 dual provenance, #4512): "Made by X for Y. Designed by Z. Facet work
    # by W." The designer is credited only when they wrote text; the maker's tie and the
    # fee are not shown. A piece worked from another item lists it, marked when it is gone.
    if is_credited(instance, viewer_sheet):
        sentences.extend(credit_sentences(instance))
    sentences.extend(_facet_work_and_lineage(instance))
    sentences.extend(_trophy_and_keepsake(instance))
    if instance.destroyed_at is not None:
        sentences.append(_gone_sentence(instance))

    if not sentences:
        return None
    return " ".join(sentences)
