"""Create items for characters, and give a row-only ItemInstance its Evennia object (#1909).

The inventory lists an item by where its game object is, and dropping, giving, stowing
and stealing read the same place. So an item a character gets is created by
``create_item_for_character``, which makes the row and the object together (#5757).

A row-only ItemInstance (``game_object`` null) is in no inventory. That is right for
something no character carries: a building permit, a stone still in a mine, an item in the
custody of an org vault or a letter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia.utils.create import create_object

if TYPE_CHECKING:
    from typing import Any

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance, ItemTemplate

# Plain object typeclass — the same one item ObjectDBs use throughout the
# test factories (``evennia_extensions.factories.ObjectDBFactory`` default);
# items have no bespoke typeclass in this codebase.
ITEM_TYPECLASS_PATH = "typeclasses.objects.Object"


def apply_template_properties(obj: ObjectDB, item_template: ItemTemplate) -> None:  # noqa: OBJECTDB_PARAM
    """Copy ``item_template``'s declared default Properties onto ``obj``.

    Bridge-object half of #2503: a bare object's affordances (flammable,
    heavy, ...) come from its template's authored ``ItemTemplateProperty``
    rows, read by the same oracle that reads granted-technique Properties
    (``mechanics.ObjectProperty``). Upserts per-property
    (``update_or_create``, mirroring ``effect_handlers._add_property``) so
    re-materializing the same instance never duplicates rows. A template
    with no declared rows is a no-op — no writes issued.
    """
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    for template_property in item_template.default_properties.select_related("property").all():
        ObjectProperty.objects.update_or_create(
            object=obj,
            property=template_property.property,
            defaults={"value": template_property.value},
        )


def _create_item_object_db(instance: ItemInstance, location: ObjectDB) -> ObjectDB:  # noqa: OBJECTDB_PARAM
    """Create + link the physical ``ObjectDB`` for ``instance`` at ``location``.

    The shared chokepoint underlying both public materialize functions below —
    mirrors the ``ObjectDBFactory`` creation pattern (``create_object`` with an
    explicit typeclass and ``nohome=True``), links ``instance.game_object`` back,
    and applies the template's default ``ObjectProperty`` rows
    (``apply_template_properties``). ``location`` may be a character (inventory
    placement) or a room (GM-staged prop, #2503) — this function doesn't care
    which, which is the point: there is exactly one place an ``ItemInstance``
    gains a physical ``ObjectDB``.
    """
    game_object = create_object(
        typeclass=ITEM_TYPECLASS_PATH,
        key=instance.display_name,
        location=location,
        nohome=True,
    )
    instance.game_object = game_object
    instance.save(update_fields=["game_object"])
    apply_template_properties(game_object, instance.template)
    return game_object


def require_name_fits(name: str) -> None:
    """Refuse a name the item's game object cannot keep. Ask before anything is written."""
    from world.items.exceptions import ITEM_NAME_MAX_LENGTH, ItemNameTooLong  # noqa: PLC0415

    if len(name) > ITEM_NAME_MAX_LENGTH:
        raise ItemNameTooLong


def sync_item_object_key(instance: ItemInstance) -> None:
    """Keep the item's game object key equal to the instance's display name (#4338).

    The key is what ``look`` and the room listing show; the inventory and the web
    read ``display_name``. ``_create_item_object_db`` sets one from the other once,
    when the object is made, so every later rename of the instance has to carry the
    new name across, or the two places show different names. A row-only instance
    has no object and nothing to sync.
    """
    game_object = instance.game_object
    if game_object is not None and game_object.db_key != instance.display_name:
        game_object.key = instance.display_name


def set_item_name(instance: ItemInstance, name: str) -> None:
    """Name an item: its instance's ``custom_name`` and its game object's key together."""
    instance.custom_name = name
    instance.save(update_fields=["custom_name"])
    sync_item_object_key(instance)


def create_item_for_character(
    template: ItemTemplate, sheet: CharacterSheet, **fields: Any
) -> ItemInstance:
    """Create an item of ``template`` and put it in the inventory of ``sheet`` (#5757).

    Every new item a character is given comes from here. A consumable starts with all the uses
    its template names, and the item has its game object from the start, so the character
    can use, wear, drop and give it. ``fields`` are the other columns of the instance
    (``quantity``, ``quality_tier``, the crafter). The caller owns the transaction.
    """
    from world.items.models import ItemInstance  # noqa: PLC0415

    instance = ItemInstance.objects.create(
        template=template,
        holder_character_sheet=sheet,
        charges=template.max_charges,
        **fields,
    )
    materialize_item_game_object(instance, sheet)
    return instance


def materialize_item_game_object(
    instance: ItemInstance,
    holder_sheet: CharacterSheet,
) -> ObjectDB | None:
    """Create + link the physical ``ObjectDB`` for ``instance`` in the holder's inventory.

    The object is placed on the holder's character (location = the character
    ObjectDB) and the character's ``carried_items`` cache is invalidated so
    the next inventory read sees the new item.

    Returns ``None`` (leaving the instance row-only) when the sheet has no
    character object to place the item on — a defensive guard;
    ``CharacterSheet.character`` is the PK so a live sheet always has one.
    """
    character = holder_sheet.character
    if character is None:
        return None
    game_object = _create_item_object_db(instance, character)
    if hasattr(character, "carried_items"):
        character.carried_items.invalidate()
    return game_object


def materialize_item_game_object_in_room(instance: ItemInstance, room: ObjectDB) -> ObjectDB:  # noqa: OBJECTDB_PARAM
    """Create + link the physical ``ObjectDB`` for ``instance`` directly in ``room``.

    The GM stage-prop path (#2503) — a conjured torch belongs to the room itself,
    not to any character's inventory, so there is no holder/carried-items step
    (unlike ``materialize_item_game_object``). Always returns an ``ObjectDB``
    (``room`` is caller-resolved and never ``None``, unlike the holder-sheet
    defensive-``None`` case above).
    """
    return _create_item_object_db(instance, room)
