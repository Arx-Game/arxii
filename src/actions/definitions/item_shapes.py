"""Shapes for the commands that name things in reach, and the typed menu's item wire (#5350).

Each shape is one rule with the three helpers ``actions.inputs.shapes.Shape`` declares, and
reads the same scope rules the typed menu already uses (``resolve_menu_target``,
``resolve_worn_menu_items``). The web names an item by the menu's typed wire
(``{"kind": "items", "target_id": 12}``), so ``lookup_id`` reads that wire; ``admits`` is
always the check that follows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from evennia.objects.models import ObjectDB

from actions.inputs.shapes import Carried, Present, WornBy, best_named, perceives
from actions.kwarg_parsing import id_kwarg
from actions.target_menu_types import MenuTargetKind, MenuTargetRequest
from actions.target_resolution import resolve_menu_target
from world.items.models import ItemInstance
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from collections.abc import Iterable

ITEMS_WIRE_KIND = "items"


def wire_item_id(raw_id: object) -> int | None:
    """The item number a web client sent: a bare id, or the typed menu's items wire."""
    if isinstance(raw_id, dict):
        if raw_id.get("kind") != ITEMS_WIRE_KIND:
            return None
        return id_kwarg(raw_id.get("target_id"))
    return id_kwarg(raw_id)


@dataclass(frozen=True)
class CarriedByWire(Carried):
    """An item the actor carries, named on the web by the typed menu's items wire."""

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        item_id = wire_item_id(raw_id)
        return None if item_id is None else actor.carried_items.get(item_id)


_HERE_KEYWORD = "here"


@dataclass(frozen=True)
class LookedAt(Present):
    """What a look may name: the room, themself, what is here and perceived, and what is held.

    ``here``, ``me`` and ``self`` name the room and the looker, as a room search always did.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        room = actor.location
        if room is None or not isinstance(value, ObjectDB):
            return False
        if value.pk in (actor.pk, room.pk):
            return True
        if value.location == actor:
            return perceives(actor, value)
        return super().admits(actor, value, bound)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        room = actor.location
        wanted = text.strip().lower()
        if room is not None and wanted in ("me", "self"):
            return [actor]
        if room is not None and wanted == _HERE_KEYWORD:
            return [room]
        found = super().named(actor, text, bound)
        if found:
            return found
        held = [each for each in actor.contents if perceives(actor, each)]
        return best_named(text, held, lambda each: [each.key, *each.aliases.all()])


def _is_open(container: ItemInstance) -> bool:
    return not container.template.supports_open_close or container.is_open


def _open_contents(container: ItemInstance) -> list[ItemInstance]:
    return list(container.contents.all()) if _is_open(container) else []


def _container_instance(value: object) -> ItemInstance | None:
    """The item a bound container is: the row itself, or the object a row is attached to."""
    if isinstance(value, ItemInstance):
        return value
    if isinstance(value, ObjectDB):
        try:
            return value.item_instance
        except ObjectDB.item_instance.RelatedObjectDoesNotExist:  # type: ignore[attr-defined]
            return None
    return None


def _reachable_containers(actor: ObjectDB) -> list[ItemInstance]:
    """The containers the actor holds or sees in the room, and perceives."""
    room = actor.location
    here: Iterable[ObjectDB] = [*actor.contents, *(room.contents if room is not None else [])]
    return [
        row
        for each in here
        if (row := _container_instance(each)) is not None
        and row.template.is_container
        and perceives(actor, each)
    ]


@dataclass(frozen=True)
class ContainerNear(Present):
    """A container the actor holds or sees here: an item whose template holds other items."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        row = _container_instance(value)
        return row is not None and any(row.pk == each.pk for each in _reachable_containers(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        rows = best_named(text, _reachable_containers(actor), lambda each: [each.display_name])
        return [row.game_object or row for row in rows]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return [row.game_object or row for row in _reachable_containers(actor)]


def _in_reach(actor: ObjectDB, item: ItemInstance) -> bool:
    """Whether the typed menu can present ``item`` to ``actor`` in any of its three contexts:
    carried or on the floor, worn by someone here, or inside an open container."""
    requests = [MenuTargetRequest(MenuTargetKind.ITEMS, item.pk)]
    if item.contained_in_id is not None:
        requests.append(
            MenuTargetRequest(MenuTargetKind.ITEMS, item.pk, container_item_id=item.contained_in_id)
        )
    sheet = item.holder_character_sheet
    if sheet is not None:
        face = active_persona_for_sheet(sheet)
        requests.append(MenuTargetRequest(MenuTargetKind.ITEMS, item.pk, owner_persona_id=face.pk))
    return any(resolve_menu_target(actor, request) is not None for request in requests)


@dataclass(frozen=True)
class LookedAtItem(WornBy):
    """An item a look may name, found by what the line gave before it.

    With an owner bound it is one worn by that person (``WornBy``). With a container bound it
    is in that container, and only an open one answers. With neither (``look <item> on <owner>``
    reads the item first, and the web names an item by id) it is any item the typed menu can
    present: worn on someone here, held, on the floor, or in an open container in reach.
    """

    container_input: str = "container"
    # A study also names a thing held or on the floor, with no owner or container typed.
    loose: bool = False

    def _container(self, bound: dict[str, Any]) -> ItemInstance | None:
        return _container_instance(bound.get(self.container_input))

    def _worn_by_anyone(self, actor: ObjectDB) -> list[ItemInstance]:
        from actions.inputs.shapes import PersonSeen  # noqa: PLC0415

        items: list[ItemInstance] = []
        for person in PersonSeen().offered(actor, {}) or []:
            items.extend(self._items(actor, {self.owner_input: person}))
        return items

    def _held_or_on_the_floor(self, actor: ObjectDB) -> list[ItemInstance]:
        room = actor.location
        here: list[ObjectDB] = [*actor.contents, *(room.contents if room is not None else [])]
        return [
            row
            for each in here
            if (row := _container_instance(each)) is not None
            and row.contained_in_id is None
            and perceives(actor, each)
        ]

    def _everywhere(self, actor: ObjectDB) -> list[ItemInstance]:
        found = self._worn_by_anyone(actor)
        if self.loose:
            found.extend(self._held_or_on_the_floor(actor))
        for container in _reachable_containers(actor):
            found.extend(_open_contents(container))
        return list({row.pk: row for row in found}.values())

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        container = self._container(bound)
        if container is not None:
            pool = _open_contents(container)
        elif self._owner(bound) is not None:
            pool = self._items(actor, bound)
        else:
            pool = self._everywhere(actor)
        return best_named(text, pool, lambda each: [each.display_name])

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if not isinstance(value, ItemInstance):
            return False
        container = self._container(bound)
        if container is not None:
            return value.contained_in_id == container.pk and _is_open(container)
        if self._owner(bound) is not None:
            return super().admits(actor, value, bound)
        return _in_reach(actor, value)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return None

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        from actions.definitions.item_helpers import resolve_typed_item  # noqa: PLC0415

        if isinstance(raw_id, dict):
            resolved = resolve_typed_item(actor, {"menu_target": raw_id})
            return None if resolved is None else resolved.item
        item_id = id_kwarg(raw_id)
        if item_id is None:
            return None
        return ItemInstance.objects.in_play().filter(pk=item_id).first()
