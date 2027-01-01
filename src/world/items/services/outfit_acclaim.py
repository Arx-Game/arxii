"""What makes an outfit the same outfit, and what its acclaim is worth (#6160).

An outfit is remembered by the pieces it had when it was last shown off. While at least half
of them are kept it is the same outfit, whatever else changes, and each showing starts the
count again from the pieces it has then (ApostateCD: a ship of Theseus). An outfit never
shown is measured against the pieces saved in it.

Acclaim counts while the outfit is worn: it is the one its owner last changed into, and at
least half of those pieces are on and in sight.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING, cast

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from world.game_clock.services import get_ic_now
from world.items.constants import OUTFIT_ACCENT_BONUS_STEPS
from world.items.models import Outfit, OutfitShownPiece, OutfitSlot

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.items.models import CachetWallet
    from world.items.services.visibility import WornVisibility


def accent_bonus_for(acclaim: int) -> int:
    """What an outfit with this much acclaim adds to each accent on it."""
    return next((bonus for needed, bonus in OUTFIT_ACCENT_BONUS_STEPS if acclaim >= needed), 0)


def saved_piece_pks(outfit: Outfit) -> set[int]:
    """The pieces saved in the outfit now, each once however many slots it fills."""
    return {slot.item_instance_id for slot in outfit.cached_outfit_slots}


def pieces_last_shown(outfit: Outfit) -> tuple[set[int], int]:
    """The pieces of its last showing that still exist, and how many there were."""
    shown = outfit.cached_shown_pieces
    alive = {
        row.item_instance_id
        for row in shown
        if row.item_instance is not None and row.item_instance.destroyed_at is None
    }
    return alive, len(shown)


def _measured_against(outfit: Outfit) -> tuple[set[int], int]:
    """The pieces that make it this outfit and still exist, and how many there were."""
    if outfit.cached_shown_pieces:
        return pieces_last_shown(outfit)
    pks = saved_piece_pks(outfit)
    return pks, len(pks)


def is_same_outfit(outfit: Outfit, piece_pks: Collection[int]) -> bool:
    """Whether these pieces are still at least half of what the outfit was last shown with."""
    alive, total = _measured_against(outfit)
    return total > 0 and 2 * len(alive.intersection(piece_pks)) >= total


def can_be_put_on(outfit: Outfit, piece_pks: Collection[int]) -> bool:
    """Whether these pieces are enough of the outfit to change into it.

    An outfit with nothing saved in it has nothing missing, so it can always go on.
    """
    _alive, total = _measured_against(outfit)
    return total == 0 or is_same_outfit(outfit, piece_pks)


def edit_splits_off(outfit: Outfit, piece_pks: Collection[int]) -> bool:
    """Whether saving these pieces makes a new outfit instead of changing this one.

    Never for an outfit not yet shown: nobody has seen it, so any edit is free.
    """
    return bool(outfit.cached_shown_pieces) and not is_same_outfit(outfit, piece_pks)


def outfit_in_effect(sheet_pk: int, visibility: WornVisibility) -> Outfit | None:
    """The outfit this character is wearing, or None when too little of it is on and in sight."""
    outfit = Outfit.objects.filter(character_sheet_id=sheet_pk, is_worn=True).first()
    if outfit is None:
        return None
    visible = [pk for pk, slots in visibility.visible_slot_counts.items() if slots > 0]
    return outfit if is_same_outfit(outfit, visible) else None


def refresh_worn_bonuses(sheet: CharacterSheet) -> None:
    """Work out again what the character's clothes give, after an outfit of theirs changed."""
    from world.items.services.equip import recompute_worn_prestige  # noqa: PLC0415

    sheet.character.equipped_items.invalidate()
    recompute_worn_prestige(sheet)


@transaction.atomic
def set_worn_outfit(sheet: CharacterSheet, outfit: Outfit | None) -> None:
    """Record which outfit the character changed into, or that they are in none."""
    for other in Outfit.objects.filter(character_sheet=sheet, is_worn=True):
        if other != outfit:
            other.is_worn = False
            other.save(update_fields=["is_worn"])
    if outfit is not None:
        # Saved even when the row in memory says it is worn: an earlier save may have been undone.
        outfit.is_worn = True
        outfit.save(update_fields=["is_worn"])
    refresh_worn_bonuses(sheet)


@transaction.atomic
def record_outfit_shown(outfit: Outfit) -> None:
    """Remember the outfit as it is now, and when: later changes are measured against these
    pieces."""
    outfit.last_shown_ic_at = get_ic_now()
    outfit.save(update_fields=["last_shown_ic_at"])
    outfit.shown_pieces.all().delete()
    # Read from the table: a piece deleted for good is still in the list held in memory.
    saved = OutfitSlot.objects.filter(outfit=outfit).values_list("item_instance_id", flat=True)
    OutfitShownPiece.objects.bulk_create(
        OutfitShownPiece(outfit=outfit, item_instance_id=pk) for pk in set(saved)
    )
    refresh_worn_bonuses(outfit.character_sheet)


def add_to_counter(row: Outfit | CachetWallet, field: str, amount: int) -> None:
    """Add to a number column so that two changes at the same moment both count.

    ``refresh_from_db`` after an ``F()`` save leaves the expression on the shared row, and the
    next read of the number fails. The new number is set on the row here instead.
    """
    stored = type(row).objects.filter(pk=row.pk)
    stored.update_with_reason(
        reason="the shared row is given the new number below", **{field: F(field) + amount}
    )
    setattr(row, field, stored.values_list(field, flat=True).get())


def grant_outfit_acclaim(outfit: Outfit, amount: int, *, qualifies_for_review: bool = True) -> None:
    """Add to the outfit's acclaim. The only writer of it.

    Acclaim won in a Fashion Review does not qualify the outfit for the next one (#6166).
    """
    add_to_counter(outfit, "acclaim", amount)
    if qualifies_for_review:
        outfit.acclaim_gained_at = timezone.now()
        outfit.save(update_fields=["acclaim_gained_at"])
    outfit.character_sheet.saved_outfits.invalidate()
    if outfit.is_worn:
        refresh_worn_bonuses(outfit.character_sheet)


@transaction.atomic
def split_off_new_outfit(outfit: Outfit) -> Outfit:
    """A new outfit with no acclaim and the pieces saved in ``outfit`` now.

    ``outfit`` goes back to the pieces it was last shown with, less any that are gone, so its
    owner can return to it.
    """
    new = Outfit.objects.create(
        character_sheet=outfit.character_sheet,
        wardrobe=outfit.wardrobe,
        name=_free_name(outfit),
        description=outfit.description,
    )
    OutfitSlot.objects.bulk_create(
        OutfitSlot(
            outfit=new,
            item_instance=slot.item_instance,
            body_region=slot.body_region,
            equipment_layer=slot.equipment_layer,
        )
        for slot in outfit.cached_outfit_slots
    )
    alive, _total = pieces_last_shown(outfit)
    outfit.slots.all().delete()
    rows = OutfitShownPiece.objects.filter(outfit=outfit, item_instance_id__in=alive)
    OutfitSlot.objects.bulk_create(
        [
            OutfitSlot(
                outfit=outfit,
                item_instance=row.item_instance,
                body_region=slot.body_region,
                equipment_layer=slot.equipment_layer,
            )
            for row in rows.select_related("item_instance__template").order_by("pk")
            for slot in row.item_instance.template.cached_slots
        ],
        # Two shown pieces never share a slot when worn, but a hand-edited outfit can hold two
        # that would: the first keeps it.
        ignore_conflicts=True,
    )
    return new


def _free_name(outfit: Outfit) -> str:
    """The outfit's name with the first number no other outfit of theirs has."""
    taken = set(
        Outfit.objects.filter(character_sheet=outfit.character_sheet).values_list("name", flat=True)
    )
    limit = cast(int, Outfit._meta.get_field("name").max_length)  # noqa: SLF001 - documented API
    number = 2
    while True:
        ending = f" ({number})"
        name = outfit.name[: limit - len(ending)] + ending
        if name not in taken:
            return name
        number += 1
