"""Market actions (#2066) — the buy/list/finish/service seam.

Thin REGISTRY wrappers over ``world.items.market.services``; shared by the
web market center dispatch and the telnet ``market`` namespace. Browsing is
REST (read-only); every mutation converges here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.errors import (
    NOT_IN_ROOM_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import Choice, InputKind, Number, Record, Target, Text
from actions.inputs.requirements import IsItem
from actions.inputs.shapes import Carried, FaceScope, KnownFace, Shape, best_named, item_of
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, PersonInput, TargetType
from world.items.crafting.constants import CraftingRecipeKind

if TYPE_CHECKING:
    from actions.types import ActionContext

_MSG_NO_PERSONA = "You have no active character."


class OrderedWork(StrEnum):
    """The work a buyer can order at a shop: what ``CraftTarget`` can name a target for."""

    FACET_ATTACH = CraftingRecipeKind.FACET_ATTACH.value
    STYLE_ATTACH = CraftingRecipeKind.STYLE_ATTACH.value


def _active_persona(actor: ObjectDB):
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return None
    return active_persona_for_sheet(sheet)


def _positive_amount(kwargs: dict[str, Any]) -> int | None:
    """Return the ``amount`` kwarg if it's a positive int, else ``None`` (currency.py pattern)."""
    amount = kwargs.get("amount")
    if isinstance(amount, int) and amount > 0:
        return amount
    return None


def _square_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The market square the actor stands in, or None."""
    from world.items.market.models import MarketSquare  # noqa: PLC0415
    from world.justice.services import area_for_room  # noqa: PLC0415

    area = area_for_room(actor.location) if actor.location is not None else None
    return None if area is None else MarketSquare.objects.filter(area=area).first()


def _number_or_names(text: str) -> tuple[int | None, str]:
    typed = text.strip().lstrip("#")
    return (int(typed) if typed.isdigit() else None), typed


@dataclass(frozen=True)
class StockListed(Shape):
    """A stock listing: by its number, or by the item it sells among those in this square."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.items.market.models import StockListing  # noqa: PLC0415

        return isinstance(value, StockListing)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.items.market.models import StockListing  # noqa: PLC0415

        number, typed = _number_or_names(text)
        if number is not None:
            return list(StockListing.objects.filter(pk=number))
        square = _square_of(actor)
        if square is None:
            return []
        rows = StockListing.objects.filter(stall__square=square, is_active=True).select_related(
            "template"
        )
        return best_named(typed, rows, lambda row: [row.template.name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.items.market.models import StockListing  # noqa: PLC0415

        listing_id = id_kwarg(raw_id)
        return None if listing_id is None else StockListing.objects.filter(pk=listing_id).first()


@dataclass(frozen=True)
class WareListed(Shape):
    """An unfinished ware for sale: by its number, or by its name among those in this square."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.items.market.models import WareListing  # noqa: PLC0415

        return isinstance(value, WareListing)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.items.market.models import WareListing  # noqa: PLC0415

        number, typed = _number_or_names(text)
        if number is not None:
            return list(WareListing.objects.filter(pk=number))
        square = _square_of(actor)
        if square is None:
            return []
        rows = WareListing.objects.filter(
            stall__square=square, sold_at__isnull=True
        ).select_related("item_instance")
        return best_named(typed, rows, lambda row: [row.item_instance.display_name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.items.market.models import WareListing  # noqa: PLC0415

        listing_id = id_kwarg(raw_id)
        return None if listing_id is None else WareListing.objects.filter(pk=listing_id).first()


@dataclass(frozen=True)
class StallHere(Shape):
    """A stall: by its number, or by its name among the stalls in this square."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.items.market.models import MarketStall  # noqa: PLC0415

        return isinstance(value, MarketStall)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.items.market.models import MarketStall  # noqa: PLC0415

        number, typed = _number_or_names(text)
        if number is not None:
            return list(MarketStall.objects.filter(pk=number))
        square = _square_of(actor)
        if square is None:
            return []
        return best_named(typed, MarketStall.objects.filter(square=square), lambda s: [s.name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.items.market.models import MarketStall  # noqa: PLC0415

        stall_id = id_kwarg(raw_id)
        return None if stall_id is None else MarketStall.objects.filter(pk=stall_id).first()


@dataclass(frozen=True)
class FinishingRight(Shape):
    """A finishing right you hold after buying a ware, by its number (the buy line gives it).
    Whose it is is the service's own check."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.items.market.models import FinishingPass  # noqa: PLC0415

        return isinstance(value, FinishingPass)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.items.market.models import FinishingPass  # noqa: PLC0415

        number, _ = _number_or_names(text)
        return [] if number is None else list(FinishingPass.objects.filter(pk=number))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.items.market.models import FinishingPass  # noqa: PLC0415

        pass_id = id_kwarg(raw_id)
        return None if pass_id is None else FinishingPass.objects.filter(pk=pass_id).first()


@dataclass(frozen=True)
class ServiceOffered(Shape):
    """A crafter's standing service offer, by its number."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.items.market.models import CraftingServiceOffer  # noqa: PLC0415

        return isinstance(value, CraftingServiceOffer)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.items.market.models import CraftingServiceOffer  # noqa: PLC0415

        number, _ = _number_or_names(text)
        return [] if number is None else list(CraftingServiceOffer.objects.filter(pk=number))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.items.market.models import CraftingServiceOffer  # noqa: PLC0415

        offer_id = id_kwarg(raw_id)
        if offer_id is None:
            return None
        return CraftingServiceOffer.objects.filter(pk=offer_id).first()


@dataclass(frozen=True)
class CraftTargetRef:
    """A facet or style the web named by number, before the offer's kind says which it is."""

    pk: int


@dataclass(frozen=True)
class CraftTarget(Shape):
    """What a service craft attaches: a facet or a style, by name or number, as the offer's
    recipe kind says. The web sends the number, and the action reads it against the kind."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("offer",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        offer = bound.get("offer")
        if offer is None:
            return False
        if isinstance(value, CraftTargetRef):
            return _resolve_craft_target(offer.recipe_kind, value.pk) is not None
        return _kind_rows(offer.recipe_kind, value) is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        offer = bound.get("offer")
        if offer is None:
            return []
        number, typed = _number_or_names(text)
        if number is not None:
            found = _resolve_craft_target(offer.recipe_kind, number)
            return [] if found is None else [found]
        return best_named(typed, _kind_all(offer.recipe_kind), lambda row: [row.name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        target_id = id_kwarg(raw_id)
        return None if target_id is None else CraftTargetRef(target_id)


def _kind_all(recipe_kind: str) -> list[Any]:
    if recipe_kind == CraftingRecipeKind.FACET_ATTACH:
        from world.magic.models import Facet  # noqa: PLC0415

        return list(Facet.objects.all())
    if recipe_kind == CraftingRecipeKind.STYLE_ATTACH:
        from world.items.models import Style  # noqa: PLC0415

        return list(Style.objects.all())
    return []


def _kind_rows(recipe_kind: str, value: object) -> object | None:
    """``value`` when it is a row of the kind ``recipe_kind`` attaches, else None."""
    if recipe_kind == CraftingRecipeKind.FACET_ATTACH:
        from world.magic.models import Facet  # noqa: PLC0415

        return value if isinstance(value, Facet) else None
    if recipe_kind == CraftingRecipeKind.STYLE_ATTACH:
        from world.items.models import Style  # noqa: PLC0415

        return value if isinstance(value, Style) else None
    return None


def _cannot_now(reason: RefusalReason) -> ActionResult:
    """The shared line for an act that cannot be done now, with the reason it cannot."""
    return ActionResult(
        success=False, message=InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason).user_message
    )


@dataclass
class ListMarketAction(Action):
    """List the stalls and listings of the market square you stand in. A listing: it changes
    nothing."""

    key: str = "market_browse"
    name: str = "Browse the Market"
    icon: str = "store"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        square = _square_of(actor)
        if square is None:
            return ActionResult(success=True, message="There is no market square here.")
        lines = [f"|w{square.name}|n"]
        for stall in square.stalls.all():
            lines.append(f"  |c{stall.name}|n (stall #{stall.pk})")
            stock_rows = stall.stock_listings.filter(is_active=True).select_related("template")
            lines.extend(
                f"    [{stock.pk}] {stock.template.name} - {stock.price}c" for stock in stock_rows
            )
            ware_rows = stall.ware_listings.filter(sold_at__isnull=True).select_related(
                "item_instance"
            )
            lines.extend(
                f"    [{ware.pk}] {ware.item_instance.display_name} - {ware.price}c "
                "(unfinished: you name and describe it)"
                for ware in ware_rows
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class _MarketAction(Action):
    """Shared shape for market verbs."""

    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF


@dataclass
class BuyStockAction(_MarketAction):
    """Buy NPC stall stock (materials/reagents/necessities). Kwargs: ``listing_id``."""

    key: str = "market_buy_stock"
    name: str = "Buy Stock"
    icon: str = "shopping-basket"

    inputs: ClassVar[dict[str, InputKind]] = {
        "listing": Record(StockListed(), kwarg_for_web="listing_id"),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.items.market.services import (  # noqa: PLC0415
            MarketServiceError,
            purchase_stock,
        )

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        listing = kwargs["listing"]
        try:
            instance, price = purchase_stock(listing=listing, buyer=persona)
        except MarketServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        return ActionResult(
            success=True,
            message=f"You buy {instance.display_name} for {price} coppers.",
            data={"item_instance_id": instance.pk},
        )


@dataclass
class BuyWareAction(_MarketAction):
    """Buy an unfinished PC ware. Kwargs: ``listing_id``."""

    key: str = "market_buy_ware"
    name: str = "Buy Ware"
    icon: str = "shopping-bag"

    inputs: ClassVar[dict[str, InputKind]] = {
        "listing": Record(WareListed(), kwarg_for_web="listing_id"),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.items.exceptions import ItemError  # noqa: PLC0415
        from world.items.market.services import (  # noqa: PLC0415
            MarketServiceError,
            purchase_ware,
        )

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        listing = kwargs["listing"]
        try:
            finishing_pass = purchase_ware(listing=listing, buyer=persona)
        except (MarketServiceError, ItemError) as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        return ActionResult(
            success=True,
            message=(
                f"You buy {listing.item_instance.display_name} for {listing.price} "
                "coppers. It is yours to name and describe; finish it with "
                f"'market/finish {finishing_pass.pk} name=<name> description=<description>'."
            ),
            data={"finishing_pass_id": finishing_pass.pk},
        )


@dataclass
class ListWareAction(_MarketAction):
    """List your unfinished craftwork on a stall.

    Kwargs: ``stall_id``, ``item_instance_id``, ``price``, optional
    ``open_style_slot``/``open_facet_slot``.
    """

    key: str = "market_list_ware"
    name: str = "List Ware"
    icon: str = "tag"

    inputs: ClassVar[dict[str, InputKind]] = {
        "stall": Record(StallHere(), kwarg_for_web="stall_id"),
        "item": Target(Carried(), kwarg_for_web="item_instance_id", needs=(IsItem(),)),
        "price": Number(minimum=1),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.market.services import (  # noqa: PLC0415
            MarketServiceError,
            list_ware,
        )

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        instance = item_of(kwargs["item"])
        try:
            listing = list_ware(
                stall=kwargs["stall"],
                seller=persona,
                item_instance=instance,
                price=kwargs["price"],
                open_style_slot=bool(kwargs.get("open_style_slot", True)),
                open_facet_slot=bool(kwargs.get("open_facet_slot", False)),
            )
        except MarketServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{instance.display_name} listed at {listing.price} coppers.",
            data={"listing_id": listing.pk},
        )


@dataclass
class FinishWareAction(_MarketAction):
    """Finish a purchased ware: your name, your prose. Inputs: the
    finishing right (``finishing_pass_id`` on the web), ``name``, ``description``."""

    key: str = "market_finish_ware"
    name: str = "Finish Ware"
    icon: str = "feather"

    inputs: ClassVar[dict[str, InputKind]] = {
        "finishing_pass": Record(
            FinishingRight(), kwarg_for_web="finishing_pass_id", label="finish"
        ),
        # ``item_name`` is the key a tab opened before the move to the shared syntax still sends.
        "name": Text(optional=True, text_keys=("item_name",)),
        "description": Text(optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.exceptions import ItemError  # noqa: PLC0415
        from world.items.market.services import (  # noqa: PLC0415
            MarketServiceError,
            dual_provenance_line,
            finish_ware,
        )

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        try:
            instance = finish_ware(
                finishing_pass=kwargs["finishing_pass"],
                actor=persona,
                name=(kwargs.get("name") or "").strip(),
                description=(kwargs.get("description") or "").strip(),
            )
        except (MarketServiceError, ItemError) as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{instance.display_name} is finished. {dual_provenance_line(instance)}.",
        )


@dataclass
class SetServiceOfferAction(_MarketAction):
    """Set your standing craft-as-service offer at your current shop room.

    Kwargs: ``recipe_kind``, ``fee``, optional ``active`` (default true).
    """

    key: str = "market_set_service_offer"
    name: str = "Offer Crafting Service"
    icon: str = "hammer"

    inputs: ClassVar[dict[str, InputKind]] = {
        "recipe_kind": Choice(OrderedWork, label="service"),
        "fee": Number(minimum=0),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.items.market.services import set_service_offer  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        location = actor.location
        profile = RoomProfile.objects.filter(objectdb=location).first() if location else None
        if profile is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        offer = set_service_offer(
            crafter=persona,
            recipe_kind=kwargs["recipe_kind"],
            shop_room=profile,
            fee=kwargs["fee"],
            is_active=bool(kwargs.get("active", True)),
        )
        state = "open" if offer.is_active else "closed"
        return ActionResult(
            success=True,
            message=f"Your {offer.recipe_kind} service here is {state} at {offer.fee} coppers.",
        )


@dataclass
class ServiceCraftAction(_MarketAction):
    """Craft using a crafter's standing offer, at their shop.

    Kwargs: ``offer_id``, ``item_instance_id``, ``target_id`` (facet or style
    pk per the offer's recipe kind); optional ``name``, ``description`` (the
    commissioner's own words) and ``dedicate_to_id`` (a Persona pk, permanent) (#4512).
    """

    key: str = "market_service_craft"
    name: str = "Commission Crafting"
    icon: str = "anvil"

    inputs: ClassVar[dict[str, InputKind]] = {
        "offer": Record(ServiceOffered(), kwarg_for_web="offer_id"),
        "item": Target(Carried(), kwarg_for_web="item_instance_id", needs=(IsItem(),)),
        "target": Record(CraftTarget(), kwarg_for_web="target_id"),
        "name": Text(optional=True),
        "description": Text(optional=True),
        "made_for": Target(
            KnownFace(FaceScope.RECORD),
            optional=True,
            kwarg_for_web="dedicate_to_id",
            label="person",
        ),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.items.exceptions import CraftingNotConfigured, ItemError  # noqa: PLC0415
        from world.items.market.services import (  # noqa: PLC0415
            MarketServiceError,
            run_service_craft,
        )

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        made_for = kwargs.get("made_for")
        dedicate_to = made_for.persona if isinstance(made_for, PersonInput) else None
        offer = kwargs["offer"]
        instance = item_of(kwargs["item"])
        target = kwargs["target"]
        if isinstance(target, CraftTargetRef):
            target = _resolve_craft_target(offer.recipe_kind, target.pk)
        try:
            result, fee = run_service_craft(
                offer=offer,
                buyer=persona,
                buyer_character=actor,
                item_instance=instance,
                target=target,
                name=(kwargs.get("name") or "").strip(),
                description=(kwargs.get("description") or "").strip(),
                dedicate_to=dedicate_to,
            )
        except (MarketServiceError, ItemError, CraftingNotConfigured) as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message="; ".join(exc.messages))
        if not result.attached:
            suffix = f" — {result.consequence_label}." if result.consequence_label else "."
            msg = f"The attempt fails{suffix} You paid {fee} coppers regardless."
            return ActionResult(success=False, message=msg)
        tier = f" ({result.quality_tier})" if result.quality_tier else ""
        return ActionResult(success=True, message=f"The work is done{tier} for {fee} coppers.")


def _resolve_craft_target(recipe_kind: str, target_id: object) -> object | None:
    """Resolve the facet/style target for a service-craft attempt."""
    from world.items.crafting.constants import CraftingRecipeKind  # noqa: PLC0415

    if recipe_kind == CraftingRecipeKind.FACET_ATTACH:
        from world.magic.models import Facet  # noqa: PLC0415

        return Facet.objects.filter(pk=target_id).first()
    if recipe_kind == CraftingRecipeKind.STYLE_ATTACH:
        from world.items.models import Style  # noqa: PLC0415

        return Style.objects.filter(pk=target_id).first()
    return None


@dataclass
class SellToFenceAction(_MarketAction):
    """Sell a held item to the fence of the market square you stand in (#2862).

    ``stall_id`` picks one fence when the square has several. The fence pays a cut rate,
    asks nothing about provenance, and dealing vice through it mints heat weighted by the
    local AreaLaw.
    """

    key: str = "market_sell_fence"
    name: str = "Fence"
    icon: str = "hand-coins"

    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Target(Carried(), needs=(IsItem(),)),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.market.models import MarketStall  # noqa: PLC0415
        from world.items.market.services import (  # noqa: PLC0415
            MarketServiceError,
            sell_to_fence,
        )
        from world.justice.services import area_for_room  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        area = area_for_room(actor.location) if actor.location is not None else None
        if area is None:
            return _cannot_now(RefusalReason.NO_FENCE)
        # By area, since one area may hold several squares.
        fences = MarketStall.objects.filter(
            square__area=area, stall_kind=MarketStall.StallKind.FENCE
        )
        if kwargs.get("stall_id") is not None:
            fences = fences.filter(pk=id_kwarg(kwargs["stall_id"]))
        stall = fences.first()
        if stall is None:
            return _cannot_now(RefusalReason.NO_FENCE)
        instance = item_of(kwargs["item"])
        template_name = instance.template.name
        try:
            price = sell_to_fence(persona, stall, instance)
        except MarketServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"The fence counts out {price} coppers for {template_name}. No names.",
            data={"price": price},
        )


@dataclass
class SellMaterialsAction(_MarketAction):
    """Sell bulk material bucket value to the market for coppers (#2540 slice 2).

    Kwargs: ``material_category_id``, ``amount``. Performable anywhere — Apostate's
    frictionless ruling (#2540 slice 2): unlike the fence (#2862), a bulk material sale
    needs no stall, no NPC, and no location gate. Materials are abstract bucket value, not
    a physical good someone has to haggle over in person.
    """

    key: str = "sell_materials"
    name: str = "Sell Materials"
    icon: str = "coins"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.market.services import MarketServiceError, sell_materials  # noqa: PLC0415
        from world.items.models import MaterialCategory  # noqa: PLC0415

        amount = _positive_amount(kwargs)
        if amount is None:
            return ActionResult(success=False, message="Sell how much?")
        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        category = MaterialCategory.objects.filter(pk=kwargs.get("material_category_id")).first()
        if category is None:
            return ActionResult(success=False, message="Sell what?")
        try:
            coins = sell_materials(
                seller_sheet=persona.character_sheet,
                material_category=category,
                amount=amount,
            )
        except MarketServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You sell {amount} worth of {category.name} for {coins} coppers.",
            data={"coins": coins},
        )
