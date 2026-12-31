"""Phase F — Items polish + fashion flow (#676).

Three event hooks + one recompute:

* ``place_item_in_room(item_instance, room, persona)`` — creates a
  RoomItem placement record, flows polish into RoomPolish (which
  credits tenant + rolls up to building owner via
  ``apply_room_polish_delta``).
* ``remove_item_from_room(item_instance)`` — reverses the placement
  and subtracts the polish.
* ``recompute_persona_prestige_from_items(persona)`` — sums
  ``polish_value`` of every item currently equipped on the persona's
  body. Reads through ``EquippedItem.character``, which FKs to
  ``character_sheets.CharacterSheet`` — NOT to Evennia's ObjectDB.
  Returns the new value.

Mutual exclusivity: place/equip are XOR. Placement is gated by
``EquippedItem.objects.filter(item_instance=...).exists()``; equipping
checks the reverse. Returns False on conflict rather than raising — the
service-layer caller turns this into a user-facing message.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Prefetch

from evennia_extensions.models import RoomProfile
from world.buildings.polish_services import apply_room_polish_delta
from world.items.gems.services import compute_gem_worth
from world.items.models import (
    EquippedItem,
    ItemInstance,
    RoomItem,
    accents_prefetch,
    materials_and_gems_prefetch,
)
from world.mechanics.constants import FINE_MATERIALS_TARGET_NAME, GEAR_PERCENT_CATEGORY_NAME
from world.mechanics.levers import lever_total, scale_by_percent
from world.scenes.models import Persona

logger = logging.getLogger(__name__)


@transaction.atomic
def place_item_in_room(
    item_instance: ItemInstance,
    room: RoomProfile,
) -> RoomItem | None:
    """Place ``item_instance`` as decor in ``room``.

    Returns the created RoomItem, or None when the item is currently
    equipped (the XOR rule). Idempotent on the same placement: if the
    item is already placed in this room, returns the existing row.

    XOR race-safety: locks ``item_instance`` for the duration of this
    transaction so concurrent place/equip attempts on the same item
    serialize. Without this lock, two callers could both pass their
    "is the other state set?" check and both create rows.
    """
    # Lock the item row first — any concurrent place or equip on this
    # same item now blocks until this transaction commits.
    ItemInstance.objects.select_for_update().get(pk=item_instance.pk)

    if EquippedItem.objects.filter(item_instance=item_instance).exists():
        return None

    existing = RoomItem.objects.filter(item_instance=item_instance).first()
    if existing is not None:
        if existing.room_id == room.pk:
            return existing
        # Moving from another room: subtract the old polish first.
        _flow_item_polish(item_instance, existing.room, delta_sign=-1)
        existing.delete()

    placement = RoomItem.objects.create(
        room=room,
        item_instance=item_instance,
    )
    _flow_item_polish(item_instance, room, delta_sign=1)
    return placement


@transaction.atomic
def remove_item_from_room(item_instance: ItemInstance) -> bool:
    """Reverse ``place_item_in_room``. Returns True iff there was a placement."""
    placement = RoomItem.objects.filter(item_instance=item_instance).first()
    if placement is None:
        return False
    _flow_item_polish(item_instance, placement.room, delta_sign=-1)
    placement.delete()
    return True


def _flow_item_polish(item_instance: ItemInstance, room: RoomProfile, *, delta_sign: int) -> None:
    """Apply (or reverse) this item's polish contribution to the room."""
    template = item_instance.template
    if template.polish_value <= 0 or template.polish_category_id is None:
        return
    apply_room_polish_delta(
        room=room,
        category=template.polish_category,
        delta=delta_sign * template.polish_value,
    )


def fine_materials_value(instance: ItemInstance, *, percent: int = 0) -> int:
    """What the piece's materials and set gems are worth, in coppers (#6158).

    ``percent`` is the wearer's ``fine_materials`` card lever, on the sum and rounded down.
    """
    worth = sum(row.template.value * row.quantity for row in instance.cached_materials)
    for adornment in instance.cached_adornments:
        gem = adornment.gem_instance.gem_or_none
        if gem is not None:
            worth += compute_gem_worth(gem)
    return scale_by_percent(worth, percent)


def _item_worth_prestige(instance: ItemInstance, *, fine_percent: int = 0) -> int:
    """Prestige a single worn piece confers beyond its polish (#2878, #6158).

    Expensive items are much higher prestige (Apostate's ruling): the garment's own
    value scaled by quality, then what it is made of and set with, plus each
    Accent's rung, plus the item's own legend. All coefficients PLACEHOLDER —
    the tuning pass sets real weights.
    """
    from world.items.constants import (  # noqa: PLC0415
        ACCENT_PRESTIGE_WEIGHT,
        PRESTIGE_VALUE_DIVISOR,
    )

    multiplier = (
        float(instance.quality_tier.stat_multiplier) if instance.quality_tier is not None else 1.0
    )
    value = int(instance.template.value * multiplier)
    value += fine_materials_value(instance, percent=fine_percent)
    worth = value // PRESTIGE_VALUE_DIVISOR
    accents = ACCENT_PRESTIGE_WEIGHT * sum(a.level.level for a in instance.cached_item_accents)
    return worth + accents + instance.legend_value


def _visible_piece_prestige(instance: ItemInstance, *, fine_percent: int) -> int:
    """Prestige of a worn piece that is in sight: its polish and its worth."""
    template = instance.template
    polish = template.polish_value if template.polish_category_id is not None else 0
    return max(0, polish) + _item_worth_prestige(instance, fine_percent=fine_percent)


def recompute_persona_prestige_from_items(persona: Persona) -> int:
    """Sum what the persona's body wears, and its outfit's acclaim, into prestige_from_items.

    Reads ``EquippedItem`` rows on the persona's character (body), sums
    each item's ``template.polish_value``. Writes through to the persona
    and updates ``total_prestige``.

    Body-keyed equipment (per #684) means all equipped items on the body
    are visible regardless of currently-presented persona, but only the
    persona presented now is credited: any other gets 0. ``set_active_persona``
    calls this for both faces, and dressing calls it for the one worn.
    """
    from world.items.constants import OUTFIT_ACCLAIM_PRESTIGE  # noqa: PLC0415
    from world.items.models import TemplateSlot  # noqa: PLC0415
    from world.items.services.outfit_acclaim import outfit_in_effect  # noqa: PLC0415
    from world.items.services.visibility import compute_worn_visibility  # noqa: PLC0415
    from world.scenes.name_search import worn_persona_of_sheet  # noqa: PLC0415

    sheet = persona.character_sheet
    if sheet is None or sheet.character_id is None:
        return persona.prestige_from_items
    total = 0
    # A face that is not worn now gets nothing for what the body wears (#6160).
    is_worn = worn_persona_of_sheet(sheet) == persona
    equipped = list(
        EquippedItem.objects.filter(character_id=sheet.character_id if is_worn else None)
        .select_related("item_instance__template", "item_instance__quality_tier")
        .prefetch_related(
            accents_prefetch("item_instance__"),
            *materials_and_gems_prefetch("item_instance__"),
            Prefetch(
                "item_instance__template__slots",
                queryset=TemplateSlot.objects.all(),
                to_attr="cached_slots",
            ),
        )
    )
    # #2965 (Apostate's coverage ruling): prestige is PER PIECE, never
    # slot-multiplied — a multi-slot gown is one masterwork. Social-facing
    # terms (polish, quality worth, accents) read only VISIBLE pieces;
    # LEGEND pierces concealment (it is magical — ownership carries it).
    visibility = compute_worn_visibility(equipped)
    fine_percent = (
        lever_total(sheet, GEAR_PERCENT_CATEGORY_NAME, FINE_MATERIALS_TARGET_NAME)
        if equipped
        else 0
    )
    seen: set[int] = set()
    for slot in equipped:
        instance = slot.item_instance
        if instance.pk in seen:
            continue
        seen.add(instance.pk)
        if visibility.is_visible(instance.pk):
            total += _visible_piece_prestige(instance, fine_percent=fine_percent)
        else:
            total += instance.legend_value
    outfit = outfit_in_effect(sheet.pk, visibility) if equipped else None
    if outfit is not None:
        total += OUTFIT_ACCLAIM_PRESTIGE * outfit.acclaim
    if total == persona.prestige_from_items:
        return total
    persona.prestige_from_items = total
    persona.total_prestige = (
        persona.prestige_from_dwellings
        + persona.prestige_from_items
        + persona.prestige_from_orgs
        + persona.prestige_from_deeds
        + persona.prestige_from_fashion
    )
    persona.save(update_fields=["prestige_from_items", "total_prestige"])
    return total


def can_equip_item(item_instance: ItemInstance) -> bool:
    """XOR gate the equipment service should consult before equipping.

    Returns False iff the item is currently placed in a room (must be
    removed first). True otherwise (including for items neither placed
    nor equipped).
    """
    return not RoomItem.objects.filter(item_instance=item_instance).exists()
