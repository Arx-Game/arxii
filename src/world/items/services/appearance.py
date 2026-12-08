"""Visibility computation for worn equipment — the look-output service.

Which of a character's worn items (and how much skin) an observer can see,
under the #2985 layer walk: plain cuts conceal beneath by default; a layer is
see-through by cut (``Silhouette.exposes_beneath``), material
(``ItemTemplate.is_revealing``), or being worn open (``EquippedItem.opened_at``
— the show verb). See ``world.items.services.visibility`` for the walk itself.

Layer hiding is bypassed for self-look and staff observers — see
``visible_worn_items_for`` for the contract.

The handler does the DB load on its first access for a given character;
this service runs zero queries thereafter. The handler's prefetch chain
covers ``item_instance.template.cached_slots``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from evennia.objects.models import ObjectDB

from core_management.permissions import is_staff_observer
from world.items.constants import EquipmentLayer
from world.items.services.visibility import is_see_through

if TYPE_CHECKING:
    from world.items.models import EquippedItem, ItemInstance

# Layer order from skin (lowest, closest to body) to accessory (highest).
LAYER_ORDER = (
    EquipmentLayer.SKIN.value,
    EquipmentLayer.UNDER.value,
    EquipmentLayer.BASE.value,
    EquipmentLayer.OVER.value,
    EquipmentLayer.OUTER.value,
    EquipmentLayer.ACCESSORY.value,
)
LAYER_RANK = {layer: idx for idx, layer in enumerate(LAYER_ORDER)}


@dataclass(frozen=True)
class VisibleWornItem:
    """One visible piece of a character's worn equipment."""

    item_instance: ItemInstance
    body_region: str
    equipment_layer: str


def visible_worn_items_for(
    character: ObjectDB,
    observer: object | None = None,
) -> list[VisibleWornItem]:
    """Return ``character``'s worn items visible to ``observer``.

    Runs the #2985 layer walk over the cached ``EquippedItem`` rows: per
    region, the outermost layer shows; deeper layers show iff everything
    above them is see-through (cut / material / worn open).

    Layer hiding is bypassed when:
        - ``observer is character`` (looking at yourself), OR
        - ``observer`` is a staff user (via ``is_staff_observer``).

    An item destroyed, or whose game object is no longer on her, is not worn and shows to
    nobody (#4184). The same two see every other item she wears. Anyone else also misses
    an item while its game object carries a concealing condition they have not detected
    (#1225). This is the one
    list of what a viewer sees worn: the telnet "Wearing:" line, the web look's worn rows
    and the visible-worn endpoint all read it (#5403). Seeing is not acting: the worn-item
    menu (``resolve_worn_menu_items``) also refuses a concealed item to its own wearer until
    she detects it (#4184). ``observer=None`` (the default) applies hiding and has
    detected nothing.
    """
    bypass_hiding = observer is character or is_staff_observer(observer)

    # Read from the cached equipment handler — one DB load per character on
    # first access, zero queries thereafter (Spec D §3.3).
    rows = list(character.equipped_items)
    if not rows:
        return []

    # The layer walk runs over every equipped row, so a layer that left her still hides
    # what it covered: the list fails closed (#4184).
    shown = rows if bypass_hiding else [row for row in rows if _slot_shows(rows, row)]
    shown = [row for row in shown if _on_her(row, character)]
    unseen = frozenset() if bypass_hiding else _concealed_worn(shown, observer)
    return [
        VisibleWornItem(
            item_instance=row.item_instance,
            body_region=row.body_region,
            equipment_layer=row.equipment_layer,
        )
        for row in shown
        if row.item_instance.game_object_id not in unseen
    ]


def _on_her(row: EquippedItem, character: ObjectDB) -> bool:
    """Whether the item behind ``row`` is still in play and on ``character`` (#4184).

    Free on a repeat: the game object is loaded once onto the cached item.
    """
    item = row.item_instance
    if item.destroyed_at is not None:
        return False
    return item.game_object_id is None or item.game_object.location == character


def _concealed_worn(rows: list[EquippedItem], observer: object | None) -> frozenset[int]:
    """The game-object ids among ``rows`` that ``observer`` cannot perceive (#5403).

    Free on a repeat: each game object is loaded once onto its cached item, and
    ``concealed_from`` reads their cached condition rows.
    """
    from world.conditions.services import concealed_from  # noqa: PLC0415

    objects = [row.item_instance.game_object for row in rows if row.item_instance.game_object_id]
    if not objects:
        return frozenset()
    sheet = observer.character_sheet if isinstance(observer, ObjectDB) else None
    return concealed_from(sheet, [obj.pk for obj in objects])


def _slot_shows(rows: list[EquippedItem], row: EquippedItem) -> bool:
    """Whether this specific (region, layer) slot survives the walk."""
    rank = LAYER_RANK.get(row.equipment_layer, 99)
    return all(
        is_see_through(other)
        for other in rows
        if other.body_region == row.body_region and LAYER_RANK.get(other.equipment_layer, 99) > rank
    )


def covered_regions(character: ObjectDB) -> set[str]:
    """Body regions whose SKIN is covered (#2846/#2985).

    The layer walk reduced to its bottom: skin at a region is covered iff ANY
    worn layer there is not see-through — order doesn't matter for the bottom
    of the stack. The slit gown over stockings shows stockings (skin covered);
    over nothing, skin and its markings. Consumers: felt sun exposure
    (``world.species.sun_exposure``) and body-marking visibility
    (``world.forms.services.markings``). Zero queries — reads the cached
    equipment handler.

    A natural weapon (#4898) is part of the body, so it covers nothing: claws do not
    shade the hands from the sun or hide a marking there.
    """
    return {
        row.body_region
        for row in character.equipped_items
        if not is_see_through(row) and row.item_instance.natural_weapon_gift_id is None
    }
