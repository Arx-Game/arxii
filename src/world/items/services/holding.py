"""Who holds an item now, since when, and how they came by it (#4500), and the hand-over.

``ItemInstance.holder_character_sheet`` says who. ``held_since`` and ``holding_event``
say when and how, and they are what the carry gate and the gift and heirloom meaning
signals read (``items/services/meaning.py``). They are fields rather than ledger rows
because a GIVEN, STOLEN, TRANSFERRED, INHERITED or RECOVERED row spares an item from the
time-based purge, and writing a row on every pickup would keep worthless items from ever
being cleaned up.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.utils import timezone

from world.items.exceptions import NotReachable

if TYPE_CHECKING:
    from collections.abc import Callable

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance, OwnershipEvent


def hand_item_over(
    item: ItemInstance, to_sheet: CharacterSheet, *, event: OwnershipEvent | None
) -> None:
    """Move ``item`` into the inventory of ``to_sheet`` (#5757).

    A gift, a trade, a sale, a theft, a granted boon, an inheritance, a reclaimed item and a
    pried or collected gem all go through here. The game object moves, the item comes out of
    its container and off the body that wore it, both inventories are read afresh and
    ``set_item_holder`` records the new holder. What is inside a container stays in it. An
    item that was only a row gets its game object here. One that ``to_sheet`` already carries
    stays where it is, worn or in a bag, and only the record changes.

    ``event`` is the ledger row behind the move, as in ``set_item_holder``; None for a
    sale, which the ``MarketSale`` row records. Who may move the item is the caller's
    check. Raises ``NaturalWeaponNotRemovable`` or ``NotReachable`` (the object would not
    move) before anything changes. The caller owns the transaction.
    """
    from world.items.services.materialize import materialize_item_game_object  # noqa: PLC0415
    from world.items.services.natural_weapons import require_removable  # noqa: PLC0415

    require_removable(item)
    carrier = carrier_of(item)
    if item.game_object is None:
        materialize_item_game_object(item, to_sheet)
        leave_container_and_body(item)
    elif carrier != to_sheet.character:
        if not item.game_object.move_to(to_sheet.character, quiet=True):
            raise NotReachable
        leave_container_and_body(item)
    set_item_holder(item, to_sheet, event=event)
    refresh_carried_items(carrier)
    refresh_carried_items(to_sheet.character)


def leave_container_and_body(item: ItemInstance) -> None:
    """Take ``item`` out of its container and off whoever wears it. Its object stays put."""
    from world.items.services.usage import unequip_everywhere  # noqa: PLC0415

    if item.contained_in is not None:
        item.contained_in = None
        item.save(update_fields=["contained_in"])
    unequip_everywhere(item)


def can_hand_over(item: ItemInstance, giver: CharacterSheet, receiver: CharacterSheet) -> bool:
    """Whether ``giver`` still holds ``item`` and may give it to ``receiver``.

    ``can_give`` is the gate a gift passes: the giver carries the item, and no behavior on it
    refuses. Ask with the item's row locked, or the answer can be old.
    """
    from flows.object_states.item_state import ItemState  # noqa: PLC0415
    from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415

    if item.holder_character_sheet_id != giver.pk:
        return False
    sdm = SceneDataManager()
    return ItemState(item, context=sdm).can_give(  # ty: ignore[invalid-argument-type]
        giver=sdm.initialize_state_for_object(giver.character),
        recipient=sdm.initialize_state_for_object(receiver.character),
    )


def leave_contents(
    bag: ItemInstance,
    place: ObjectDB,  # noqa: OBJECTDB_PARAM - the character or the room the bag was with
    *,
    stays: Callable[[ItemInstance], bool] = lambda _inner: True,
) -> None:
    """Take out of ``bag`` what does not change hands with it, and lay it at ``place``.

    A sale, a trade, an inheritance and a reclaimed bag use it, after ``hand_item_over``, with the
    ``carrier_of`` the bag had before. ``stays`` says which piece stays behind, every piece
    unless one is given. One that stays keeps its holder and what is in it. One that goes
    along is asked the same about its own contents. Raises ``NotReachable`` when a piece will
    not move. The caller owns the transaction.
    """
    from world.items.models import ItemInstance  # noqa: PLC0415

    # Locked, so that a piece a trade is moving at this moment stays where the trade puts it.
    for inner in ItemInstance.objects.in_play().select_for_update().filter(contained_in=bag):
        if not stays(inner):
            leave_contents(inner, place, stays=stays)
            continue
        if inner.game_object is not None and not inner.game_object.move_to(place, quiet=True):
            raise NotReachable
        leave_container_and_body(inner)
    refresh_carried_items(place)


def carrier_of(item: ItemInstance) -> ObjectDB | None:
    """Where ``item`` is now, seen from outside any container: a character or a room."""
    outermost = item
    while outermost.contained_in is not None:
        outermost = outermost.contained_in
    return outermost.game_object.location if outermost.game_object is not None else None


def refresh_carried_items(
    place: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a room or a character an item left
) -> None:
    """Make ``place`` read its inventory afresh. A room, which has none, is a no-op."""
    if place is not None and hasattr(place, "carried_items"):
        place.carried_items.invalidate()


def set_item_holder(
    item: ItemInstance, sheet: CharacterSheet | None, *, event: OwnershipEvent | None = None
) -> None:
    """Hand ``item`` to ``sheet``: the holder, the date it started and the event behind it.

    Use this for every change of an existing item to a new holder (``sheet`` None clears the
    holder, as a sheet-less taker leaves it); a freshly created item
    gets ``held_since`` from its default. ``event`` is the ledger row that moved it (a
    gift, an inheritance), when one is written; it is None for a move that writes none.
    Saves with ``update_fields`` (ADR-0008); the caller owns the transaction and writes
    ``event`` BEFORE calling so the pointer can be set.

    Raises ``NaturalWeaponNotRemovable`` when the item is its holder's natural weapon and
    ``sheet`` is anyone else (#4898): no transfer path moves claws off their owner.
    """
    if sheet is None or sheet.pk != item.holder_character_sheet_id:
        from world.items.services.natural_weapons import require_removable  # noqa: PLC0415

        require_removable(item)
    item.holder_character_sheet = sheet
    item.held_since = timezone.now()
    item.holding_event = event
    item.save(update_fields=["holder_character_sheet", "held_since", "holding_event"])
