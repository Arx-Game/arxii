"""Outfit-related service functions.

The action-layer entry points (called from the action layer for IC actions
that have game-state consequences). Save / delete / slot-edit services
live alongside but are called from the REST layer for player bookkeeping.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from flows.object_states.character_state import CharacterState
from flows.object_states.item_state import ItemState
from flows.object_states.outfit_state import OutfitState
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.inventory import equip, unequip
from world.items.exceptions import (
    NotAContainer,
    NotReachable,
    OutfitIncomplete,
    OutfitNominated,
    PermissionDenied,
    SlotIncompatible,
)
from world.items.models import EquippedItem, ItemInstance, Outfit, OutfitSlot
from world.items.services.outfit_acclaim import (
    can_be_put_on,
    edit_splits_off,
    refresh_worn_bonuses,
    saved_piece_pks,
    set_worn_outfit,
    split_off_new_outfit,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


@transaction.atomic
def apply_outfit(character: CharacterState, outfit_state: OutfitState) -> list[ItemInstance]:
    """Put on the pieces of ``outfit_state`` the character has with them; returns the rest.

    Slots not specified by the outfit are left as-is (no clean-strip). Items
    already equipped at the same (region, layer) are auto-swapped via the
    existing ``equip()`` policy.

    Validation order (raises on first failure):
        1. Outfit's character_sheet matches the actor → PermissionDenied
        2. Wardrobe is reachable by the actor → NotReachable
        3. Too few pieces are with the character for it to be this outfit (#6160) → OutfitIncomplete
    """
    outfit = outfit_state.outfit
    if outfit.character_sheet.character != character.obj:
        raise PermissionDenied
    if not outfit_state.can_apply(actor=character):
        raise NotReachable

    slot_states = [
        (slot, ItemState(slot.item_instance, context=character.context))
        for slot in outfit.slots.all()
    ]
    carried = {
        slot.item_instance_id: item_state
        for slot, item_state in slot_states
        if item_state.is_in_possession(character.obj)
    }
    if not can_be_put_on(outfit, carried):
        raise OutfitIncomplete

    for item_state in carried.values():
        # equip() fills every slot of the piece, with auto-swap, inside the
        # outer transaction.
        equip(character, item_state)
    set_worn_outfit(outfit.character_sheet, outfit)
    missing = {
        slot.item_instance_id: slot.item_instance
        for slot, _state in slot_states
        if slot.item_instance_id not in carried
    }
    return list(missing.values())


@transaction.atomic
def undress(character: CharacterState) -> None:
    """Unequip every item currently worn by the character.

    Items stay in inventory (the existing unequip behavior). Idempotent on
    a naked character. A natural weapon (#4898) stays on: it is part of the body,
    so undressing leaves it rather than refusing.
    """
    item_ids = list(
        EquippedItem.objects.filter(character_id=character.obj.pk)
        .values_list("item_instance_id", flat=True)
        .distinct()
    )
    worn = ItemInstance.objects.filter(id__in=item_ids, natural_weapon_gift__isnull=True)
    for item in worn:
        unequip(character, ItemState(item, context=character.context))
    set_worn_outfit(character.obj.sheet_data, None)


def save_outfit(
    *,
    character_sheet: CharacterSheet,
    wardrobe: ItemInstance,
    name: str,
    description: str = "",
) -> Outfit:
    """Snapshot the character's currently-equipped items into a new Outfit.

    Validation:
        - ``wardrobe.template.is_wardrobe`` is True (raises ``NotAContainer``)
        - Wardrobe is reachable by the character (raises ``NotReachable``).
          Validated here at the service layer, not in a permission class —
          both REST and any future caller (e.g. a save command from telnet)
          get the check for free.
        - Uniqueness of (character_sheet, name) is enforced at the database
          level via UniqueConstraint; callers see ``IntegrityError`` on
          collision.

    Returns the new Outfit with its OutfitSlot rows populated.
    """
    if not wardrobe.template.is_wardrobe:
        raise NotAContainer

    sdm = SceneDataManager()
    # ItemState wraps ItemInstance (Django model); BaseState type-hints
    # ArxTypeclass for typeclass-backed objects like Character/Room. The
    # state class itself accepts ItemInstance — the existing apply_outfit
    # below does the same. ty: ignore[invalid-argument-type]
    wardrobe_state = ItemState(wardrobe, context=sdm)  # ty: ignore[invalid-argument-type]
    if not wardrobe_state.is_reachable_by(character_sheet.character):
        raise NotReachable

    with transaction.atomic():
        outfit = Outfit.objects.create(
            character_sheet=character_sheet,
            wardrobe=wardrobe,
            name=name,
            description=description,
        )
        # A natural weapon (#4898) is part of the body, not of the look.
        rows = EquippedItem.objects.filter(
            character=character_sheet, item_instance__natural_weapon_gift__isnull=True
        )
        OutfitSlot.objects.bulk_create(
            [
                OutfitSlot(
                    outfit=outfit,
                    item_instance=row.item_instance,
                    body_region=row.body_region,
                    equipment_layer=row.equipment_layer,
                )
                for row in rows
            ]
        )
        # The look saved is the look worn (#6160).
        set_worn_outfit(character_sheet, outfit)
    character_sheet.saved_outfits.invalidate()
    return outfit


def delete_outfit(outfit: Outfit) -> None:
    """Delete an outfit definition.

    Items are not touched — the OutfitSlot rows cascade-delete with the
    Outfit, but never the underlying ItemInstance.

    Raises:
        OutfitNominated: Its Fashion Review is not counted yet (#6166).
    """
    if outfit.nominations.filter(review__tallied_at=None).exists():
        raise OutfitNominated
    sheet = outfit.character_sheet
    was_worn = outfit.is_worn
    outfit.delete()
    sheet.saved_outfits.invalidate()
    if was_worn:
        refresh_worn_bonuses(sheet)


def rename_outfit(*, outfit: Outfit, name: str, description: str = "") -> Outfit:
    """Rename/redescribe an outfit definition. Only ``name``/``description`` change.

    Extracted from ``OutfitRenameSerializer.save()``'s inline model update
    (#1866) so the Action layer calls a service function instead of touching
    the model directly.
    """
    outfit.name = name
    outfit.description = description
    outfit.save(update_fields=["name", "description", "updated_at"])
    outfit.character_sheet.saved_outfits.invalidate()
    return outfit


@transaction.atomic
def add_outfit_slot(
    *,
    outfit: Outfit,
    item_instance: ItemInstance,
    body_region: str,
    equipment_layer: str,
) -> OutfitSlot:
    """Add or replace a slot in an outfit.

    If the same (body_region, equipment_layer) already has a slot, the old
    one is deleted first and the new one inserted. When that would leave too few of the
    pieces the outfit was last shown with, the edit is saved as a new outfit and this one
    goes back to those pieces (#6160): the returned slot's ``outfit`` says which it is.

    Validation order (raises on first failure):
        1. The item's template declares (region, layer) → ``SlotIncompatible``
        2. The item is owned by the outfit's character's account →
           ``PermissionDenied``

    The ownership check uses CharacterSheet-level ownership rather than
    current possession: outfits are configuration ("when applied, equip
    these"), so the question that matters is "will this character ever be
    able to apply this slot," not "are they carrying the item right now."
    Apply-time enforces reach separately, so this is the right boundary
    for the configuration layer.
    """
    template_slots = item_instance.template.cached_slots
    if not any(
        s.body_region == body_region and s.equipment_layer == equipment_layer
        for s in template_slots
    ):
        raise SlotIncompatible

    # #684: ownership is keyed by the body (CharacterSheet), not the account.
    # An outfit is character-scoped — even a same-account alt can't equip
    # gear from a different body.
    if item_instance.holder_character_sheet_id != outfit.character_sheet_id:
        raise PermissionDenied

    outfit = _empty_slot(outfit, body_region, equipment_layer, adding=item_instance)
    slot = OutfitSlot.objects.create(
        outfit=outfit,
        item_instance=item_instance,
        body_region=body_region,
        equipment_layer=equipment_layer,
    )
    _invalidate_outfit_slot_caches(outfit)
    return slot


@transaction.atomic
def remove_outfit_slot(
    *,
    outfit: Outfit,
    body_region: str,
    equipment_layer: str,
) -> Outfit:
    """Remove a slot from an outfit. Idempotent — no error if not present.

    Returns the outfit the edit landed in: a new one when it would take away too many of
    the pieces this one was last shown with (#6160).
    """
    outfit = _empty_slot(outfit, body_region, equipment_layer)
    _invalidate_outfit_slot_caches(outfit)
    return outfit


def _empty_slot(
    outfit: Outfit, body_region: str, equipment_layer: str, *, adding: ItemInstance | None = None
) -> Outfit:
    """Clear one slot, in a new outfit when the edit makes one; returns the outfit edited."""
    _invalidate_outfit_slot_caches(outfit)
    place = (body_region, equipment_layer)
    left = {
        slot.item_instance_id
        for slot in outfit.cached_outfit_slots
        if (slot.body_region, slot.equipment_layer) != place
    }
    if adding is not None:
        left.add(adding.pk)
    if left != saved_piece_pks(outfit) and edit_splits_off(outfit, left):
        original, outfit = outfit, split_off_new_outfit(outfit)
        _invalidate_outfit_slot_caches(original)
    OutfitSlot.objects.filter(
        outfit=outfit, body_region=body_region, equipment_layer=equipment_layer
    ).delete()
    return outfit


def _invalidate_outfit_slot_caches(outfit: Outfit) -> None:
    """Invalidate the per-outfit slot cache AND the parent sheet's outfits cache.

    The per-outfit ``cached_outfit_slots`` lives in ``outfit.__dict__``. The
    parent ``CharacterSheetOutfitsHandler`` caches a list of Outfit instances
    that were loaded with their slots prefetched — those instances may be
    different Python objects than ``outfit`` here (SharedMemoryModel identity
    is path-dependent on FK access patterns), so we also invalidate the
    sheet-level handler to be safe.
    """
    if hasattr(outfit, "cached_outfit_slots"):
        del outfit.cached_outfit_slots
    outfit.character_sheet.saved_outfits.invalidate()
    if outfit.is_worn:
        refresh_worn_bonuses(outfit.character_sheet)


hooks = {
    "apply_outfit": apply_outfit,
    "undress": undress,
}
