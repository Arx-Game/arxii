"""Shared helpers for item-related actions.

Resolve an explicitly typed ItemInstance or a legacy ObjectDB target to the
item used by inventory services. Resolution does not grant permission to act.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from evennia.objects.models import ObjectDB

from actions.errors import TARGET_INVALID_MESSAGE
from actions.inputs.requirements import Miss, Requirement
from actions.inputs.shapes import Carried, ItemSeen, NamedRow, perceives
from actions.target_menu_types import (
    MENU_TARGET_KEY,
    MenuTargetKind,
    MenuTargetRequest,
    ResolvedMenuTarget,
)
from actions.target_resolution import resolve_menu_target
from actions.types import ActionContext, ActionResult
from world.forms.models import FormMarking, FormType
from world.items.models import EquippedItem, ItemFacet, ItemInstance, ItemTemplate, Outfit, Style
from world.magic.models import Facet


def resolve_item_instance(target: ObjectDB | ItemInstance | None) -> ItemInstance | None:
    """Return the item represented by an explicitly typed target.

    This helper does not resolve integer IDs or authorize an operation.

    Args:
        target: A resolved object, an item instance, or no target.

    Returns:
        The explicit item or the object's related item, otherwise None.
    """
    if isinstance(target, ItemInstance):
        return target
    if not isinstance(target, ObjectDB):
        return None
    try:
        return target.item_instance
    except ObjectDB.item_instance.RelatedObjectDoesNotExist:  # type: ignore[attr-defined]
        return None


_TARGET_ID_KEY = "target_id"
_OWNER_PERSONA_ID_KEY = "owner_persona_id"
_CONTAINER_ITEM_ID_KEY = "container_item_id"

_TYPED_ITEM_LEGACY_FIELDS = frozenset(
    {
        "target",
        "target_id",
        "item",
        "item_id",
        "item_instance_id",
        "item_name",
        "owner_id",
        "container_id",
        "target_persona_id",
        "owner_persona_id",
        "container_item_id",
    }
)
_TYPED_ITEM_WIRE_FIELDS = frozenset({"kind", "target_id", "owner_persona_id", "container_item_id"})


_ITEM_TARGET_KINDS = frozenset({MenuTargetKind.ITEMS})


def typed_item_request(
    kwargs: dict[str, Any], *, allowed_kinds: frozenset[MenuTargetKind] = _ITEM_TARGET_KINDS
) -> MenuTargetRequest | None:
    """Parse a strict typed item request without competing legacy targets."""
    if _TYPED_ITEM_LEGACY_FIELDS.intersection(kwargs):
        return None
    wire = kwargs.get("menu_target")
    if not isinstance(wire, dict) or set(wire).difference(_TYPED_ITEM_WIRE_FIELDS):
        return None
    kind = next((kind for kind in allowed_kinds if wire.get("kind") == kind.value), None)
    if kind is None or _TARGET_ID_KEY not in wire:
        return None
    for name in ("target_id", "owner_persona_id", "container_item_id"):
        if name in wire and (type(wire[name]) is not int or wire[name] <= 0):
            return None
    if _OWNER_PERSONA_ID_KEY in wire and _CONTAINER_ITEM_ID_KEY in wire:
        return None
    if kind is MenuTargetKind.OBJECTS and (
        _OWNER_PERSONA_ID_KEY in wire or _CONTAINER_ITEM_ID_KEY in wire
    ):
        return None
    return MenuTargetRequest(
        kind,
        wire["target_id"],
        owner_persona_id=wire.get("owner_persona_id"),
        container_item_id=wire.get("container_item_id"),
    )


def resolve_typed_item(
    actor: ObjectDB,
    kwargs: dict[str, Any],
    *,
    allowed_kinds: frozenset[MenuTargetKind] = _ITEM_TARGET_KINDS,
) -> ResolvedMenuTarget | None:
    """Resolve current readable item scope without retaining permission."""
    request = typed_item_request(kwargs, allowed_kinds=allowed_kinds)
    if request is None:
        return None
    resolved = resolve_menu_target(actor, request)
    return resolved if resolved is not None and resolved.item is not None else None


def emit_typed_item_intent(
    context: ActionContext,
    actor: ObjectDB | None,
    emit: Callable[[ActionContext, ObjectDB | None], ActionResult | None],
    *,
    allowed_kinds: frozenset[MenuTargetKind] = _ITEM_TARGET_KINDS,
) -> ActionResult | None:
    """Adapt typed item intent, preserving asserted scope on redirects."""
    if actor is None or MENU_TARGET_KEY not in context.kwargs:
        return emit(context, actor)
    request = typed_item_request(context.kwargs, allowed_kinds=allowed_kinds)
    if request is None:
        return emit(context, actor)
    resolved = resolve_typed_item(actor, context.kwargs, allowed_kinds=allowed_kinds)
    original = resolved.game_object if resolved is not None else None
    context.kwargs["target"] = original
    cancelled = emit(context, actor)
    redirected = context.kwargs.pop("target")
    if cancelled is not None:
        return cancelled
    if redirected is original:
        return None
    if type(redirected) is int and redirected > 0:
        redirected = ObjectDB.objects.filter(pk=redirected).first()
    if not isinstance(redirected, ObjectDB):
        context.kwargs["menu_target"] = None
        return None
    item = resolve_item_instance(redirected)
    if item is None:
        context.kwargs["menu_target"] = None
        return None
    wire = {
        "kind": request.kind.value,
        "target_id": redirected.pk if request.kind is MenuTargetKind.OBJECTS else item.pk,
    }
    if request.owner_persona_id is not None:
        wire["owner_persona_id"] = request.owner_persona_id
    if request.container_item_id is not None:
        wire["container_item_id"] = request.container_item_id
    context.kwargs["menu_target"] = wire
    return None


# -- What a crafting, outfit or fashion verb names: rows the actor holds or may choose from -----
# One shape per kind of row, read by every action that takes it, so a typed name, a web id and a
# REST caller's row are checked by the one rule (#5350).


def _held_items(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The items in play whose holder is the actor's own sheet, in a container or not: the
    ownership ``OwnsItemInstancePrerequisite`` reads. The piece need not be in their hands."""
    return ItemInstance.objects.in_play().filter(holder_character_sheet=actor.character_sheet)


def _worn_items(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The items the actor's sheet has equipped."""
    worn = EquippedItem.objects.filter(character=actor).values("item_instance")
    return ItemInstance.objects.in_play().filter(pk__in=worn)


def _own_outfits(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    return Outfit.objects.filter(character_sheet=actor.character_sheet)


def _attached_facets(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The facets still on items the actor holds."""
    return ItemFacet.attached().filter(
        item_instance__holder_character_sheet=actor.character_sheet,
        item_instance__destroyed_at__isnull=True,
    )


def _own_markings(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The markings on the actor's TRUE form."""
    return FormMarking.objects.filter(
        form__character=actor.character_sheet, form__form_type=FormType.TRUE
    )


HELD_ITEM = NamedRow(ItemInstance, _held_items, name_field="display_name")
WORN_ITEM = NamedRow(ItemInstance, _worn_items, name_field="display_name")
OWN_OUTFIT = NamedRow(Outfit, _own_outfits)
ATTACHED_FACET = NamedRow(ItemFacet, _attached_facets, name_field="facet.name")
OWN_MARKING = NamedRow(FormMarking, _own_markings)
ANY_FACET = NamedRow(Facet, lambda _: Facet.objects.all())
ANY_STYLE = NamedRow(Style, lambda _: Style.objects.all())
CRAFTABLE_TEMPLATE = NamedRow(ItemTemplate, lambda _: ItemTemplate.objects.filter(is_active=True))
ANY_TEMPLATE = NamedRow(ItemTemplate, lambda _: ItemTemplate.objects.all())


class IsItemObject(Requirement):
    """The input is an item, or the game object of one: ``IsItem`` for an act whose callers
    (a servant, a staged flow, a REST view) hold the object and not the row."""

    line = TARGET_INVALID_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the rule reads the input alone
        value: object,
    ) -> Miss | None:
        return None if resolve_item_instance(value) is not None else (None, {})


@dataclass(frozen=True)
class CarriedAndSeen(Carried):
    """``Carried`` for the acts on an item she holds: a thing hidden from her (a condition that
    conceals it from perception) is neither named nor admitted, as the item menu never lists
    one."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if not super().admits(actor, value, bound):
            return False
        row = resolve_item_instance(value)
        game_object = row.game_object if row is not None else None
        if game_object is None or game_object.location not in (actor, actor.location):
            # Inside a carried container, what is held is read through the container.
            return True
        return perceives(actor, game_object)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return [
            each for each in super().named(actor, text, bound) if self.admits(actor, each, bound)
        ]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        listed = super().offered(actor, bound)
        return (
            None if listed is None else [each for each in listed if self.admits(actor, each, bound)]
        )


@dataclass(frozen=True)
class ItemSeenOrObject(ItemSeen):
    """``ItemSeen`` that also takes an item's game object, as the callers that hold the object
    (a combat round using an item) pass it; the same rule then reads the row it belongs to."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        row = resolve_item_instance(value) if isinstance(value, ObjectDB) else value
        return row is not None and super().admits(actor, row, bound)
