"""Market services (#2066): purchases, listings, finishing, service crafting.

All coin moves through ``currency.services.transfer`` (NPC sales are pure
sinks; PC-to-PC trades move coin without minting it). The description is the
buyer's — ``finish_ware`` writes player prose and stamps designer credit;
nothing here generates prose.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from world.items.market.models import (
    CraftingServiceOffer,
    FinishingPass,
    MarketSale,
    MarketStall,
    StockListing,
    WareListing,
)
from world.items.services.holding import can_hand_over, hand_item_over, leave_contents
from world.items.services.materialize import create_item_for_character, require_name_fits

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.currency.models import CharacterPurse
    from world.items.crafting.services import CraftRunResult, PreparedCraft
    from world.items.models import ItemInstance, ItemTemplate, MaterialCategory
    from world.scenes.models import Persona


_ALREADY_SOLD_MSG = "That piece has already sold."
_CRAFTER_SPENT_MSG = (
    "The crafter has too little energy left for this work. You have not been charged."
)


class MarketServiceError(Exception):
    """A market refusal, carrying a player-safe message."""

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


def _purse(persona: Persona) -> CharacterPurse:
    from world.currency.services import get_or_create_purse  # noqa: PLC0415

    return get_or_create_purse(persona.character_sheet)


def _pay(buyer: Persona, seller: Persona | None, amount: int, reason: str) -> None:
    """Move coin: to the seller's purse, or a pure sink when seller is None."""
    from world.currency.services import transfer  # noqa: PLC0415

    if seller is not None:
        transfer(amount=amount, reason=reason, from_purse=_purse(buyer), to_purse=_purse(seller))
    else:
        transfer(amount=amount, reason=reason, from_purse=_purse(buyer))


def _host_cut(stall: MarketStall, price: int) -> int:
    """Route the host org's cut into its treasury; returns the cut amount."""
    if stall.host_org_id is None or stall.cut_percent <= 0:
        return 0
    return min(price, price * stall.cut_percent // 100)


# --- Standing-based service gating (#2995) -------------------------------------
# A persona-bearing NPC seller (a stall's ``shopkeeper_persona``, or a
# ``CraftingServiceOffer.crafter_persona``) reads its ``NpcRegard`` (#1717) of
# the buyer at purchase time — this is a functionary SERVICE the NPC extends,
# not a fixed shop window: standing shifts the price, can reserve stock, and
# past a hostile floor refuses service outright. A ``None`` shopkeeper (today's
# anonymous stalls) or a PC crafter (NpcRegard never holds a PC's opinion,
# ADR-0085) both read as regard 0 — unchanged behavior.


def _shopkeeper_regard(shopkeeper_persona: Persona | None, buyer: Persona) -> int:
    """NpcRegard ``shopkeeper_persona`` holds of ``buyer``; 0 with no shopkeeper."""
    if shopkeeper_persona is None:
        return 0
    from world.npc_services.regard import get_regard  # noqa: PLC0415

    return get_regard(shopkeeper_persona, buyer)


def _regard_adjusted_price(base_price: int, regard: int) -> int:
    """Walk ``REGARD_PRICE_BANDS``; the highest floor ``regard`` meets wins."""
    from world.items.market.constants import REGARD_PRICE_BANDS  # noqa: PLC0415

    pct = 100
    for floor, band_pct in REGARD_PRICE_BANDS:
        if regard >= floor:
            pct = band_pct
    return base_price * pct // 100


def _regard_gate_passes(
    shopkeeper_persona: Persona | None, buyer: Persona, min_regard: int | None
) -> bool:
    """Whether ``buyer`` clears the seller's regard gate (#2995).

    True with no persona-bearing shopkeeper (unchanged behavior). Otherwise
    both the global refusal floor and any authored ``min_regard`` must clear —
    THE single predicate: both ``_check_regard_gate`` (purchase-time) and the
    browse-side visibility filters (``MarketStallSerializer.get_stock_listings``,
    ``ServiceOfferViewSet.get_queryset``) call this one function, so a
    hard-refused buyer never sees a listing/offer they'd bounce off at
    purchase — visibility = eligibility, no separate rule.
    """
    if shopkeeper_persona is None:
        return True
    from world.items.market.constants import REGARD_REFUSAL_FLOOR  # noqa: PLC0415

    regard = _shopkeeper_regard(shopkeeper_persona, buyer)
    if regard <= REGARD_REFUSAL_FLOOR:
        return False
    return min_regard is None or regard >= min_regard


def _check_regard_gate(
    shopkeeper_persona: Persona | None, buyer: Persona, min_regard: int | None
) -> None:
    """Raise ``MarketServiceError`` when the buyer's regard fails the gate.

    Wraps ``_regard_gate_passes`` (see its docstring — the single predicate
    shared with browse-side visibility). Distinguishes the refusal-floor
    message from the reserved-stock ``min_regard`` message for the player.
    """
    if _regard_gate_passes(shopkeeper_persona, buyer, min_regard):
        return
    from world.items.market.constants import REGARD_REFUSAL_FLOOR  # noqa: PLC0415

    regard = _shopkeeper_regard(shopkeeper_persona, buyer)
    if regard <= REGARD_REFUSAL_FLOOR:
        msg = f"regard {regard} at/below refusal floor {REGARD_REFUSAL_FLOOR}"
        raise MarketServiceError(
            msg, user_message="They take one look at you and refuse to deal with you at all."
        )
    msg = f"regard {regard} below authored min_regard {min_regard}"
    raise MarketServiceError(
        msg, user_message="That's reserved for those who've earned more trust here."
    )


@transaction.atomic
def purchase_stock(*, listing: StockListing, buyer: Persona) -> tuple[ItemInstance, int]:
    """Buy from an NPC stall: the goods go into the buyer's pack, the coin is sunk.

    Returns ``(instance, charged_price)`` — the price actually charged, after
    the stall's ``shopkeeper_persona`` regard band (#2995), which may differ
    from ``listing.price``. Anonymous stalls (no shopkeeper) are unaffected.
    """
    if not listing.is_active:
        msg = f"stock listing {listing.pk} inactive"
        raise MarketServiceError(msg, user_message="That stock is no longer sold.")
    shopkeeper = listing.stall.shopkeeper_persona
    _check_regard_gate(shopkeeper, buyer, listing.min_regard)
    price = _regard_adjusted_price(listing.price, _shopkeeper_regard(shopkeeper, buyer))
    _pay(buyer, None, price, f"market stock: {listing.template.name}")
    instance = create_item_for_character(listing.template, buyer.character_sheet)
    MarketSale.objects.create(
        kind=MarketSale.SaleKind.STOCK,
        buyer_persona=buyer,
        item_instance=instance,
        price=price,
    )
    return instance, price


@transaction.atomic
def list_ware(  # noqa: PLR0913 — keyword-only listing parameters
    *,
    stall: MarketStall,
    seller: Persona,
    item_instance: ItemInstance,
    price: int,
    open_style_slot: bool = True,
    open_facet_slot: bool = False,
) -> WareListing:
    """List an unfinished crafted instance for sale.

    Rules: the seller must hold the item and be credited as its crafter
    (the stall sells *your* work), and the ware must still be unfinished
    (no custom prose) — the finishing pass is the buyer's. A piece is listed
    once (``WareListing.item_instance`` is one-to-one).
    """
    if item_instance.holder_character_sheet_id != seller.character_sheet_id:
        msg = "seller does not hold the instance"
        raise MarketServiceError(msg, user_message="You are not holding that item.")
    if item_instance.crafter_character_sheet_id != seller.character_sheet_id:
        msg = "seller is not the crafter"
        raise MarketServiceError(msg, user_message="Only your own craftwork can go on your stall.")
    if item_instance.custom_name or item_instance.custom_description:
        msg = "instance already finished"
        raise MarketServiceError(
            msg,
            user_message="That piece is already named and described — "
            "finished work is a gift or a commission, not stall stock.",
        )
    if stall.owner_persona_id is not None and stall.owner_persona_id != seller.pk:
        msg = "not the stall owner"
        raise MarketServiceError(msg, user_message="That stall is not yours.")
    earlier = WareListing.objects.filter(item_instance=item_instance).first()
    if earlier is not None:
        msg = f"instance {item_instance.pk} already on ware listing {earlier.pk}"
        raise MarketServiceError(
            msg,
            user_message=(
                _ALREADY_SOLD_MSG
                if earlier.sold_at is not None
                else "That piece is already listed."
            ),
        )
    return WareListing.objects.create(
        stall=stall,
        item_instance=item_instance,
        seller_persona=seller,
        price=price,
        open_style_slot=open_style_slot,
        open_facet_slot=open_facet_slot,
    )


def _check_seller_can_hand_over(listing: WareListing, buyer: Persona) -> None:
    """Refuse the sale of a piece the seller no longer has (#5757).

    The seller must own it and carry it: one left on the floor or given away is gone from
    the stall too.
    """
    if not can_hand_over(
        listing.item_instance, listing.seller_persona.character_sheet, buyer.character_sheet
    ):
        msg = f"seller of ware listing {listing.pk} no longer has the piece"
        raise MarketServiceError(msg, user_message="The seller no longer has that piece.")


@transaction.atomic
def purchase_ware(*, listing: WareListing, buyer: Persona) -> FinishingPass:
    """Buy an unfinished ware: transfer item + coin, mint the finishing pass.

    Only the piece is sold: what is kept in it stays with the seller, except what already
    belongs to the buyer, which goes along.
    Every refusal comes before the first payment, the buyer's means for the whole price
    included, because a rollback does not restore a purse in memory (ADR-0008, #5757).
    """
    from world.currency.services import (  # noqa: PLC0415
        get_or_create_treasury,
        lock_holders,
        require_funds,
        transfer,
    )
    from world.items.models import ItemInstance  # noqa: PLC0415

    # Two buyers at once: the second waits here and then reads the sale.
    listing = WareListing.objects.select_for_update().get(pk=listing.pk)
    if listing.sold_at is not None:
        msg = f"ware listing {listing.pk} already sold"
        raise MarketServiceError(msg, user_message=_ALREADY_SOLD_MSG)
    if listing.seller_persona_id == buyer.pk:
        msg = "buying own listing"
        raise MarketServiceError(msg, user_message="It is already yours.")
    # A trade of the same piece at once: it locks this row too, so one of the two waits.
    instance = ItemInstance.objects.select_for_update().get(pk=listing.item_instance_id)
    _check_seller_can_hand_over(listing, buyer)
    cut = _host_cut(listing.stall, listing.price)
    treasury = get_or_create_treasury(listing.stall.host_org) if cut else None
    lock_holders(_purse(buyer), _purse(listing.seller_persona), *([treasury] if treasury else []))
    require_funds(_purse(buyer), listing.price)
    hand_item_over(instance, buyer.character_sheet, event=None)
    leave_contents(
        instance,
        listing.seller_persona.character_sheet.character,
        stays=lambda inner: inner.holder_character_sheet_id != buyer.character_sheet_id,
    )

    if listing.price > cut:
        _pay(buyer, listing.seller_persona, listing.price - cut, "market ware sale")
    if treasury is not None:
        transfer(
            amount=cut,
            reason=f"stall cut: {listing.stall.name}",
            from_purse=_purse(buyer),
            to_treasury=treasury,
        )

    listing.sold_at = timezone.now()
    listing.save(update_fields=["sold_at"])
    MarketSale.objects.create(
        kind=MarketSale.SaleKind.WARE,
        buyer_persona=buyer,
        seller_persona=listing.seller_persona,
        item_instance=instance,
        price=listing.price,
        host_cut=cut,
    )
    return FinishingPass.objects.create(listing=listing, buyer_persona=buyer)


@transaction.atomic
def finish_ware(
    *,
    finishing_pass: FinishingPass,
    actor: Persona,
    name: str,
    description: str,
) -> ItemInstance:
    """Consume the pass: the buyer names/describes the piece, taking designer credit.

    The prose is the player's own (design tenet — never generated). Open
    style/facet slots are exercised separately through the normal crafting
    actions; this pass covers identity. The piece may have a new owner by now, so words
    that somebody else wrote on it stay, and a piece somebody else is the designer of is
    refused whole, their words and their credit together (``DesignAlreadyWritten``).
    """
    if finishing_pass.buyer_persona_id != actor.pk:
        msg = "not the pass holder"
        raise MarketServiceError(msg, user_message="That finishing right is not yours.")
    if finishing_pass.consumed_at is not None:
        msg = "pass already consumed"
        raise MarketServiceError(msg, user_message="That piece is already finished.")
    if not name and not description:
        msg = "empty finishing"
        raise MarketServiceError(msg, user_message="Give the piece a name, a description, or both.")
    instance = finishing_pass.listing.item_instance
    if instance.designer_character_sheet_id not in (None, actor.character_sheet_id):
        from world.items.exceptions import DesignAlreadyWritten  # noqa: PLC0415

        raise DesignAlreadyWritten
    _check_commission_words(instance, actor, name=name, description=description)
    if name:
        instance.custom_name = name
    if description:
        instance.custom_description = description
    instance.designer_character_sheet = actor.character_sheet
    instance.designer_persona_display = actor
    instance.save(
        update_fields=[
            "custom_name",
            "custom_description",
            "designer_character_sheet",
            "designer_persona_display",
        ]
    )
    # A new name reaches the game object too, or look keeps the old one (#4338).
    from world.items.services.materialize import sync_item_object_key  # noqa: PLC0415

    sync_item_object_key(instance)
    finishing_pass.consumed_at = timezone.now()
    finishing_pass.save(update_fields=["consumed_at"])
    return instance


def still_nameable(passes: QuerySet[FinishingPass], buyer: Persona) -> QuerySet[FinishingPass]:
    """The ``passes`` whose piece ``finish_ware`` would still let ``buyer`` write on.

    It leaves out a piece somebody else is the designer of, and one with no designer whose
    name and description are both written already.
    """
    another = Q(listing__item_instance__designer_character_sheet__isnull=False) & ~Q(
        listing__item_instance__designer_character_sheet=buyer.character_sheet_id
    )
    no_blank = (
        Q(listing__item_instance__designer_character_sheet__isnull=True)
        & ~Q(listing__item_instance__custom_name="")
        & ~Q(listing__item_instance__custom_description="")
    )
    return passes.exclude(another).exclude(no_blank)


@transaction.atomic
def set_service_offer(
    *,
    crafter: Persona,
    recipe_kind: str,
    shop_room: object,
    fee: int,
    is_active: bool = True,
) -> CraftingServiceOffer:
    """Create/update the crafter's standing offer for a recipe kind at their shop."""
    offer, _created = CraftingServiceOffer.objects.update_or_create(
        crafter_persona=crafter,
        recipe_kind=recipe_kind,
        shop_room=shop_room,
        defaults={"fee": fee, "is_active": is_active},
    )
    return offer


def _may_write(instance: ItemInstance, buyer: Persona, *, current: str) -> bool:
    """Whether ``buyer`` may write a name or description field: it is empty, or they are
    already the item's designer."""
    return not current or instance.designer_character_sheet_id == buyer.character_sheet_id


def _check_commission_words(
    instance: ItemInstance, buyer: Persona, *, name: str, description: str
) -> None:
    """Refuse text that would overwrite someone else's design (#4512)."""
    from world.items.exceptions import DesignAlreadyWritten  # noqa: PLC0415

    require_name_fits(name)
    if name and not _may_write(instance, buyer, current=instance.custom_name):
        raise DesignAlreadyWritten
    if description and not _may_write(instance, buyer, current=instance.custom_description):
        raise DesignAlreadyWritten


def _write_commission_words(
    instance: ItemInstance, buyer: Persona, *, name: str, description: str
) -> None:
    """Write the buyer's own words and credit them as designer (#4512). Without text the
    designer stays as it was; the fee never makes anyone a designer."""
    if not name and not description:
        return
    fields = ["designer_character_sheet", "designer_persona_display"]
    if name:
        instance.custom_name = name
        fields.append("custom_name")
    if description:
        instance.custom_description = description
        fields.append("custom_description")
    instance.designer_character_sheet = buyer.character_sheet
    instance.designer_persona_display = buyer
    instance.save(update_fields=fields)
    if name:
        # A new name reaches the game object too, or look keeps the old one (#4338).
        from world.items.services.materialize import sync_item_object_key  # noqa: PLC0415

        sync_item_object_key(instance)


def _prepare_order(
    offer: CraftingServiceOffer,
    buyer: Persona,
    buyer_character: ObjectDB,
    item_instance: ItemInstance,
    target: object,
) -> PreparedCraft:
    """Check the ordered work, and refuse it in words meant for the buyer (#5775)."""
    from world.items.crafting.constants import CraftingRecipeKind  # noqa: PLC0415
    from world.items.crafting.services import prepare_craft  # noqa: PLC0415
    from world.items.exceptions import CrafterSpent  # noqa: PLC0415

    crafter_sheet = offer.crafter_persona.character_sheet
    try:
        return prepare_craft(
            # The column is a plain string once loaded from the database; the recipe registry
            # is keyed by the enum (found by running a real commission, #4512).
            kind=CraftingRecipeKind(offer.recipe_kind),
            crafter_account=buyer_character.account,
            crafter_character=crafter_sheet.character,
            room=offer.shop_room.objectdb,
            item_instance=item_instance,
            target=target,
        )
    except CrafterSpent as exc:
        if buyer.character_sheet_id == crafter_sheet.pk:
            raise  # a crafter who orders from their own shop reads their own numbers
        msg = f"crafter of offer {offer.pk} is short of action points or anima"
        raise MarketServiceError(msg, user_message=_CRAFTER_SPENT_MSG) from exc


@transaction.atomic
def run_service_craft(  # noqa: PLR0913 - the commissioner's words and dedication ride along (#4512)
    *,
    offer: CraftingServiceOffer,
    buyer: Persona,
    buyer_character: ObjectDB,
    item_instance: ItemInstance,
    target: object,
    name: str = "",
    description: str = "",
    dedicate_to: Persona | None = None,
) -> tuple[CraftRunResult, int]:
    """Run a crafting attempt with the OFFERING crafter's skill (#2066).

    Arx 1's loop made honest: the buyer must stand in the shop (crafting is
    station-anchored there), supplies the item and target, pays the fee up
    front (charged even on a failed roll — the smith worked either way);
    the crafter's character rolls the check and gets the crafter credit.

    Works with the crafter offline or elsewhere (#5757). The work is done at the shop: its
    station is the one required and worn, and what a botch does to a place it does there.
    The roll is still the crafter's, made with their skill, threads and present condition,
    and a recipe's action points and anima come from them. Its materials come from the
    buyer, who holds the item. Work that goes wrong does nothing to a crafter nobody is
    playing: nobody is hurt because their player is away (#5664).

    A refused order costs nothing: every check of the work comes before the fee is paid.
    When the crafter has too few action points or too little anima, the buyer reads that it
    is the crafter who is short, and none of the crafter's numbers (#5775).

    The buyer may also write the piece's ``name`` and ``description`` and
    ``dedicate_to`` one other character (#4512). The buyer is credited as designer
    only when they write text, and may write a field only where the item has none or
    they are already its designer, so an artist's or earlier owner's words are never
    overwritten. A dedication is permanent. Both are the buyer's own act, so they are
    written whatever the roll, like the fee. The fee itself counts for nothing.

    Returns ``(result, charged_fee)`` — the fee actually charged, after the
    crafter's regard band (#2995; a no-op when ``crafter_persona`` is a PC).
    """
    from world.items.crafting.services import perform_craft  # noqa: PLC0415
    from world.roster.services.presence import session_count  # noqa: PLC0415

    if item_instance.destroyed_at is not None:
        msg = "item is no longer in play"
        raise MarketServiceError(msg, user_message="That item is no longer in play.")
    if not offer.is_active:
        msg = f"offer {offer.pk} inactive"
        raise MarketServiceError(msg, user_message="That service is not on offer.")
    location = buyer_character.location
    location_pk = location.pk if location is not None else None
    if location_pk != offer.shop_room.objectdb_id:
        msg = "buyer not at the shop"
        raise MarketServiceError(
            msg, user_message="You must be at the crafter's shop to use their service."
        )
    if item_instance.holder_character_sheet_id != buyer.character_sheet_id:
        msg = "buyer does not hold the instance"
        raise MarketServiceError(msg, user_message="You are not holding that item.")
    _check_regard_gate(offer.crafter_persona, buyer, offer.min_regard)
    _check_commission_words(item_instance, buyer, name=name, description=description)
    if dedicate_to is not None:
        from world.items.services.dedication import validate_dedication  # noqa: PLC0415

        validate_dedication(item_instance, by_sheet=buyer.character_sheet, to=dedicate_to)
    fee = _regard_adjusted_price(offer.fee, _shopkeeper_regard(offer.crafter_persona, buyer))

    prepared = _prepare_order(offer, buyer, buyer_character, item_instance, target)
    if fee:
        _pay(buyer, offer.crafter_persona, fee, f"crafting service: {offer.recipe_kind}")
    crafter = offer.crafter_persona.character_sheet.character
    result = perform_craft(prepared, spare_crafter=session_count(crafter) == 0)
    _write_commission_words(item_instance, buyer, name=name, description=description)
    if dedicate_to is not None:
        from world.items.services.dedication import dedicate_item  # noqa: PLC0415

        dedicate_item(item_instance, by=buyer, to=dedicate_to)
    # The sale is the record that the artist's work landed: examine credits "Facet work by"
    # from it and the made-by-a-tie signal reads it, so a failed attempt (the fee is paid
    # whatever the roll) writes none (#4512).
    if result.attached:
        MarketSale.objects.create(
            kind=MarketSale.SaleKind.SERVICE,
            buyer_persona=buyer,
            seller_persona=offer.crafter_persona,
            item_instance=item_instance,
            price=fee,
        )
        del item_instance.cached_service_sales  # examine's "Facet work by" reads it
    return result, fee


def dual_provenance_line(instance: ItemInstance) -> str:
    """Render 'Crafted by X, Designed by Y' (collapsed when one person did both)."""
    crafter = instance.crafter_persona_display or (
        instance.crafter_character_sheet.primary_persona
        if instance.crafter_character_sheet_id
        else None
    )
    designer = instance.designer_persona_display or (
        instance.designer_character_sheet.primary_persona
        if instance.designer_character_sheet_id
        else None
    )
    if crafter is None and designer is None:
        return ""
    if designer is None or (crafter is not None and designer.pk == crafter.pk):
        return f"Crafted and Designed by {crafter.name}"
    if crafter is None:
        return f"Designed by {designer.name}"
    return f"Crafted by {crafter.name}, Designed by {designer.name}"


# --- The fence (#2862) --------------------------------------------------------
# The first sell-to-NPC path in the game: a FENCE-kind stall pays a cut rate
# for anything with a template value, asks no questions about provenance, and
# minting heat is the price of dealing vice — weighted by the local AreaLaw
# (the seeded-but-dormant `contraband`/`smuggling` CrimeKinds get their first
# live producers here). Fenced goods leave the world (v1: reclamation of
# already-fenced items is deferred; the fence is where hot trails go cold).

FENCE_RATE_PCT = 40  # PLACEHOLDER — the fence's cut of template value.
CONTRABAND_CRIME_SLUG = "contraband"
SMUGGLING_CRIME_SLUG = "smuggling"


@transaction.atomic
def sell_to_fence(seller: Persona, stall: MarketStall, instance: ItemInstance) -> int:
    """Sell *instance* to the fence at *stall*; returns the coppers paid.

    Raises MarketServiceError on a non-fence stall, an unheld item, or a
    worthless template. Vice (an INTOXICATE on-use effect) mints ``contraband`` heat;
    hot-provenance goods mint ``smuggling`` heat; honest goods mint nothing —
    all weighted by the winning AreaLaw at the stall's area, so turf posture
    decides how dangerous the deal is (#2862).
    """
    from world.items.services.provenance import (  # noqa: PLC0415
        has_unresolved_stolen_provenance,
    )

    if stall.stall_kind != MarketStall.StallKind.FENCE:
        msg = "not a fence stall"
        raise MarketServiceError(msg, user_message="That stall does not buy.")
    if instance.destroyed_at is not None:
        # #4099: a soft-deleted item keeps its holder; without this a fenced item with
        # a history could be fenced again for a second payout.
        msg = "item is no longer in play"
        raise MarketServiceError(msg, user_message="You no longer have that to sell.")
    holder = instance.holder_character_sheet
    seller_sheet = seller.character_sheet
    if holder is None or seller_sheet is None or holder.pk != seller_sheet.pk:
        msg = "seller does not hold the item"
        raise MarketServiceError(msg, user_message="You can only fence what you hold.")
    from world.items.exceptions import NaturalWeaponNotRemovable  # noqa: PLC0415
    from world.items.services.natural_weapons import is_natural_weapon  # noqa: PLC0415

    if is_natural_weapon(instance):
        msg = "item is the seller's natural weapon"
        raise MarketServiceError(msg, user_message=NaturalWeaponNotRemovable.user_message)
    value = instance.template.value or 0
    price = value * FENCE_RATE_PCT // 100
    if price <= 0:
        msg = "worthless template"
        raise MarketServiceError(
            msg, user_message="The fence turns it over once and pushes it back."
        )
    from world.currency.services import transfer  # noqa: PLC0415

    transfer(amount=price, reason=f"fence: {instance.template.name}", to_purse=_purse(seller))
    MarketSale.objects.create(
        kind=MarketSale.SaleKind.FENCE,
        buyer_persona=None,
        seller_persona=seller,
        item_instance=None,
        price=price,
    )
    is_vice = _template_is_vice(instance.template)
    is_hot = has_unresolved_stolen_provenance(instance)
    # #4099: the fenced item leaves player hands by the canonical destroy rule. A bare
    # throwaway goes entirely, ledger rows included; an item with a history (stolen,
    # given, lore) is soft-deleted, out of play, with a TRANSFERRED event to no receiver,
    # so its trail survives for the deferred reclamation of fenced goods.
    from world.items.constants import OwnershipEventType  # noqa: PLC0415
    from world.items.services.usage import destroy_consumed_item_instance  # noqa: PLC0415

    destroy_consumed_item_instance(
        instance, note="Sold to a fence.", event_type=OwnershipEventType.TRANSFERRED
    )
    if is_vice:
        _accrue_fence_heat(seller, stall, CONTRABAND_CRIME_SLUG)
    elif is_hot:
        _accrue_fence_heat(seller, stall, SMUGGLING_CRIME_SLUG)
    return price


def _template_is_vice(template: ItemTemplate) -> bool:
    """Whether the template's on-use pool carries an INTOXICATE effect."""
    from world.checks.constants import EffectType  # noqa: PLC0415
    from world.checks.models import ConsequenceEffect  # noqa: PLC0415

    if template.on_use_pool_id is None:
        return False
    return ConsequenceEffect.objects.filter(
        consequence__pool_entries__pool_id=template.on_use_pool_id,
        effect_type=EffectType.INTOXICATE,
    ).exists()


def _accrue_fence_heat(seller: Persona, stall: MarketStall, crime_slug: str) -> None:
    """Best-effort heat mint for a dirty fence deal; never blocks the sale."""
    from world.justice.models import CrimeKind  # noqa: PLC0415
    from world.justice.services import accrue_heat  # noqa: PLC0415

    crime = CrimeKind.objects.filter(slug=crime_slug).first()
    if crime is None:
        return
    accrue_heat(persona=seller, crime_kind=crime, area=stall.square.area)


# --- Material sales (#2540 slice 2) --------------------------------------------
# The personal-sell face of the material buckets Task 1 built: mint-to-purse for bulk
# material value, mirroring the fence's mint-to-purse convention above (no PC buyer —
# these sink into the market itself, not another player's ledger).

MATERIAL_SALE_RATE_PCT = 40  # PLACEHOLDER — the market's rate for bulk material value.


@transaction.atomic
def sell_materials(
    *, seller_sheet: CharacterSheet, material_category: MaterialCategory, amount: int
) -> int:
    """Sell ``amount`` of ``seller_sheet``'s ``material_category`` bucket value; returns coppers.

    Coppers are minted straight to the seller's purse (``coins = amount *
    MATERIAL_SALE_RATE_PCT // 100``) — the same mint-to-purse convention ``sell_to_fence``
    uses. The coin computation happens BEFORE the bucket is touched: a sale that would pay
    nothing (``amount`` too small for the rate to round up to a single copper) is refused
    outright, exactly like the fence refusing a worthless template, so a player never loses
    real material value for zero coppers. Raises ``MarketServiceError`` (wrapping
    ``InsufficientMaterialStock``'s player-safe message) when the bucket falls short of
    ``amount`` — nothing moves in that case.
    """
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415
    from world.items.exceptions import InsufficientMaterialStock  # noqa: PLC0415
    from world.items.gems.buckets import spend_materials  # noqa: PLC0415

    coins = amount * MATERIAL_SALE_RATE_PCT // 100
    if coins <= 0:
        msg = "sale would pay nothing"
        raise MarketServiceError(msg, user_message="That's not worth selling.")
    try:
        spend_materials(seller_sheet, material_category, amount)
    except InsufficientMaterialStock as exc:
        raise MarketServiceError(str(exc), user_message=exc.user_message) from exc
    transfer(
        amount=coins,
        reason=f"material sale: {material_category.name}",
        to_purse=get_or_create_purse(seller_sheet),
    )
    return coins
