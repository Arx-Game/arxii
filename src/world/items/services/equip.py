"""Service: equip and unequip items on character slots."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction

from world.items.exceptions import ItemPlacedNotEquippable, SlotConflict, SlotIncompatible
from world.items.models import EquippedItem, ItemInstance
from world.mechanics.constants import FINE_MATERIALS_TARGET_NAME, GEAR_PERCENT_CATEGORY_NAME
from world.scenes.name_search import worn_persona_of_sheet

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.distinctions.models import CharacterDistinction

logger = logging.getLogger(__name__)


@transaction.atomic
def equip_item(
    *,
    character_sheet: CharacterSheet,  # .character is the ObjectDB.
    item_instance: ItemInstance,
    body_region: str,
    equipment_layer: str,
) -> EquippedItem:
    """Place ``item_instance`` on ``character_sheet``'s slot.

    Args:
        character_sheet: The CharacterSheet whose character will wear the item.
            We accept CharacterSheet (not raw ObjectDB) so callers remain in the
            character-data layer and avoid passing bare ObjectDB references.
        item_instance: The item to equip.
        body_region: A BodyRegion choice value.
        equipment_layer: An EquipmentLayer choice value.

    Returns:
        The newly created EquippedItem row.

    Raises:
        SlotConflict: Another EquippedItem already occupies the slot.
        SlotIncompatible: The item template doesn't declare this slot.
        ItemPlacedNotEquippable: ``item_instance`` is currently placed in
            a room as decor (#676 place-XOR-equip invariant).
    """
    from world.items.polish_services import can_equip_item  # noqa: PLC0415

    # #676: serialize against concurrent place_item_in_room — lock the
    # ItemInstance row, then re-check the XOR gate under the lock.
    ItemInstance.objects.select_for_update().get(pk=item_instance.pk)
    if not can_equip_item(item_instance):
        raise ItemPlacedNotEquippable
    char_obj = character_sheet.character
    if EquippedItem.objects.filter(
        character=character_sheet,
        body_region=body_region,
        equipment_layer=equipment_layer,
    ).exists():
        raise SlotConflict
    template_slots = item_instance.template.cached_slots
    if not any(
        s.body_region == body_region and s.equipment_layer == equipment_layer
        for s in template_slots
    ):
        raise SlotIncompatible
    already_worn = EquippedItem.objects.filter(item_instance=item_instance).exists()
    equipped = EquippedItem.objects.create(
        character=character_sheet,
        item_instance=item_instance,
        body_region=body_region,
        equipment_layer=equipment_layer,
    )
    char_obj.equipped_items.invalidate()
    _reconcile_sun_exposure(char_obj)
    # A second slot of an item already worn is not putting it on: a condition dispelled
    # since stays off until the item comes off and goes back on (#5074 decision 4).
    _reconcile_worn_conditions(character_sheet, put_on=None if already_worn else item_instance)
    _close_opened_layers(character_sheet, body_region)
    # After the layers close, because a piece out of sight gives an outfit's acclaim nothing.
    recompute_worn_prestige(character_sheet)
    _settle_vows_for_armor(character_sheet, item_instance)
    return equipped


def equip_at_every_free_slot(sheet: CharacterSheet, instance: ItemInstance) -> None:
    """Equip ``instance`` at each of its template's slots that nothing fills yet.

    For items the game puts on a character itself: a gift's natural weapon (#4898) and what
    comes with a species' weakness (#6272). A slot another item fills is left to that item
    and logged. A player's own equip swaps instead (``flows...inventory.equip``).
    """
    occupied = {
        (row.body_region, row.equipment_layer): row.item_instance_id
        for row in EquippedItem.objects.filter(character=sheet)
    }
    for slot in instance.template.cached_slots:
        key = (slot.body_region, slot.equipment_layer)
        holder_id = occupied.get(key)
        if holder_id == instance.pk:
            continue
        if holder_id is not None:
            logger.warning(
                "Item %s not equipped at %s/%s on sheet %s: slot already filled.",
                instance.pk,
                slot.body_region,
                slot.equipment_layer,
                sheet.pk,
            )
            continue
        equip_item(
            character_sheet=sheet,
            item_instance=instance,
            body_region=slot.body_region,
            equipment_layer=slot.equipment_layer,
        )


@transaction.atomic
def unequip_item(*, equipped_item: EquippedItem) -> None:
    """Remove an EquippedItem and invalidate the character's handler cache.

    Args:
        equipped_item: The row to delete.

    Raises:
        NaturalWeaponNotRemovable: The item is its wearer's natural weapon (#4898).
            Every path that takes an item off a body (drop, give, a trade, a sale, a
            vault, an offering, using it up) unequips through here, so this is the
            backstop behind each path's own front-door check.
    """
    from world.items.services.natural_weapons import require_removable  # noqa: PLC0415

    require_removable(equipped_item.item_instance)
    sheet = equipped_item.character
    equipped_item.delete()
    sheet.character.equipped_items.invalidate()
    recompute_worn_prestige(sheet)
    _reconcile_sun_exposure(sheet.character)
    _reconcile_worn_conditions(sheet)
    _settle_vows_for_armor(sheet, equipped_item.item_instance)


def _settle_vows_for_armor(sheet: CharacterSheet, item_instance: ItemInstance) -> None:
    """Armor the wearer's fighting style does not list puts their vows out while worn (#5967)."""
    from world.covenants.services import settle_vows_after_armor  # noqa: PLC0415

    settle_vows_after_armor(sheet, item_instance.template.gear_archetype)


def _close_opened_layers(character_sheet: object, body_region: str) -> None:
    """Dressing re-closes (#2985): equipping at a region clears the worn-open
    state on every layer there — you dressed; you're covered. Per-row saves so
    cached idmapper instances stay coherent; N is tiny."""
    from world.items.models import EquippedItem  # noqa: PLC0415

    rows = EquippedItem.objects.filter(
        character=character_sheet, body_region=body_region, opened_at__isnull=False
    )
    for row in rows:
        row.opened_at = None
        row.save(update_fields=["opened_at"])


def _reconcile_worn_conditions(
    character_sheet: CharacterSheet,
    *,
    put_on: ItemInstance | None = None,
) -> None:
    """Wardrobe changed: re-reconcile the conditions her worn items give her (#5074).

    ``put_on`` names the item just equipped, whose conditions are applied; an unequip
    names none, so it only removes and repoints. Unlike the sun reconcile this runs inside
    the equip transaction with no broad catch: a gear condition that fails to apply is a
    real error and the equip fails with it.
    """
    from world.items.models import ItemWornCondition  # noqa: PLC0415
    from world.items.services.worn_conditions import reconcile_worn_conditions  # noqa: PLC0415

    rows = ItemWornCondition.objects.filter(item_instance=put_on) if put_on is not None else []
    reconcile_worn_conditions(character_sheet, apply_rows=rows)


def _reconcile_sun_exposure(char_obj: object) -> None:
    """Wardrobe changed: re-reconcile sunlight exposure so mitigation feels responsive
    (#2846). Cheap no-op for characters without a sun-sensitivity distinction; a
    failure inside never breaks the equip transaction (isolated in the shared
    safe wrapper)."""
    from world.species.services import reconcile_sun_exposure_safely  # noqa: PLC0415

    if char_obj is None:
        return
    reconcile_sun_exposure_safely(char_obj)


def recompute_worn_prestige(character_sheet: CharacterSheet) -> None:
    """Re-credit ``prestige_from_items`` on the face being worn (#676, #5403).

    Equipment is body-keyed and the presented face is the one credited, so what a masked
    character puts on never shows in their primary persona's prestige.
    """
    from world.items.polish_services import recompute_persona_prestige_from_items  # noqa: PLC0415

    persona = worn_persona_of_sheet(character_sheet)
    if persona is None:
        # Sheet invariant violated (no persona at all): no prestige credit, but log it.
        logger.error("no persona for sheet %s", character_sheet.pk)
        return
    recompute_persona_prestige_from_items(persona)


def refresh_fine_materials_lever(character_distinction: CharacterDistinction) -> None:
    """Re-credit what the holder wears when a card on fine materials changes (#6158).

    The stored prestige is otherwise written only when they change clothes. Called where
    ``refresh_comfort_lever`` is, for the same reason.
    """
    if character_distinction.distinction.effects.filter(
        target__category__name=GEAR_PERCENT_CATEGORY_NAME, target__name=FINE_MATERIALS_TARGET_NAME
    ).exists():
        recompute_worn_prestige(character_distinction.character)
