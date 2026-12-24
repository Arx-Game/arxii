"""Market models (#2066): capital squares, stalls, listings, service offers.

The two-tier commerce geography (design tenet): **market squares** carry the
transactional trade — NPC stock (materials, reagents, plain necessities;
pure coin sinks) and PC stalls of **unfinished wares** (real crafted
instances sold generic; the buyer's purchase grants a one-time finishing
pass: name, prose, open style/facet slots). **Crafter shops** carry crafting
itself — standing ``CraftingServiceOffer``s execute only at the crafter's
shop (crafting is station-anchored), keeping shops worth visiting and RP
distributed instead of crowded into one square.

The description is the buyer's: nothing here generates prose, ever. Dual
provenance renders "Crafted by X, Designed by Y" (designer fields live on
``ItemInstance`` beside the crafter pair).
"""

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from world.npc_services.models import regard_validators

_PERSONA_FK = "arxii.Persona"
_TEMPLATE_FK = "arxii.ItemTemplate"
_INSTANCE_FK = "arxii.ItemInstance"


class MarketSquare(SharedMemoryModel):
    """A capital's market hub — one per realm capital (#2066).

    Anchored to the capital's Area; stalls live here. Every capital gets
    one (City Center, Luxen, the Umbral capital...), not just Arx.
    """

    name = models.CharField(max_length=120, unique=True)
    area = models.ForeignKey(
        "arxii.Area",
        on_delete=models.PROTECT,
        related_name="market_squares",
        help_text="The capital-city Area this square trades in.",
    )
    realm = models.ForeignKey(
        "arxii.Realm",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="market_squares",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @PrunedCachedProperty
    def cached_stalls(self) -> list["MarketStall"]:
        """The stalls of this square, in name order (#5771). Any ``MarketStall`` write drops
        it (``PopsParentRowsMixin``)."""
        return list(self.stalls.select_related("owner_persona", "shopkeeper_persona"))


class MarketStall(PopsParentRowsMixin, SharedMemoryModel):
    """A stall in a market square (#2066). Cheap and abstract by design.

    ``owner_persona`` null = an NPC stall (materials/reagents/necessities;
    authored ``StockListing`` rows, pure sinks). Owned shopfronts — the
    prestige retail tier with upkeep and cuts — are buildings, not stalls.

    ``shopkeeper_persona`` (#2995) names a *notable*, persona-bearing NPC
    fronting the stall as a functionary service — distinct from
    ``owner_persona`` (a PC's own stall, no NPC opinion to consult). When set,
    the stall's stock reads that NPC's ``NpcRegard`` (#1717) of the buyer at
    purchase time: standing shifts the price, can gate reserved stock, and —
    past a hostile floor — refuses service outright. Both null (the default)
    is a fully anonymous stall: ungated, behavior unchanged.
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("square", "cached_stalls")]

    class StallKind(models.TextChoices):
        SQUARE = "square", "Market Stall"
        FENCE = "fence", "Fence"

    stall_kind = models.CharField(
        max_length=10,
        choices=StallKind.choices,
        default=StallKind.SQUARE,
        help_text=(
            "FENCE (#2862): an NPC buyer of last resort — pays a cut rate, asks "
            "no questions about provenance, and dealing vice through it mints "
            "heat weighted by the local AreaLaw."
        ),
    )
    square = models.ForeignKey(
        MarketSquare,
        on_delete=models.CASCADE,
        related_name="stalls",
    )
    name = models.CharField(max_length=120)
    owner_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="market_stalls",
        help_text="Null = NPC stall (authored stock, infinite supply).",
    )
    shopkeeper_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="shopkeeper_of_stalls",
        help_text=(
            "The notable NPC whose NpcRegard gates this stall's service (#2995). "
            "Null = anonymous stall, ungated. Mutually exclusive with owner_persona."
        ),
    )
    host_org = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hosted_stalls",
        help_text="Org taking the listing cut, when the stall is org-hosted (#1884 stream).",
    )
    cut_percent = models.PositiveSmallIntegerField(
        default=0,
        help_text="Host's percentage cut of each sale (0 for plain stalls). PLACEHOLDER.",
    )

    class Meta:
        ordering = ["square", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["square", "name"], name="items_market_stall_unique_name_per_square"
            ),
        ]

    def clean(self) -> None:
        """Reject a PC-owned stall from also naming an NPC shopkeeper (#2995).

        A PC's own stall has no NPC opinion to consult — ``owner_persona``
        and ``shopkeeper_persona`` are mutually exclusive.
        """
        if self.owner_persona_id is not None and self.shopkeeper_persona_id is not None:
            msg = "A stall cannot have both a PC owner and an NPC shopkeeper."
            raise ValidationError({"shopkeeper_persona": msg})

    def __str__(self) -> str:
        return f"{self.name} ({self.square.name})"

    @PrunedCachedProperty
    def cached_stock_listings(self) -> list["StockListing"]:
        """Everything this stall stocks, on sale or not; a reader skips the rest (#5771). Any
        ``StockListing`` write drops it (``PopsParentRowsMixin``)."""
        return list(self.stock_listings.select_related("template"))

    @PrunedCachedProperty
    def cached_open_ware_listings(self) -> list["WareListing"]:
        """The wares on this stall that nobody has bought yet, newest first (#5771). Any
        ``WareListing`` write drops it (``PopsParentRowsMixin``); a sale is one."""
        return list(open_ware_listings().filter(stall=self))


class StockListing(PopsParentRowsMixin, SharedMemoryModel):
    """NPC stall stock: a template at an authored price, infinite supply (#2066).

    Materials, magical reagents, and plain-quality necessities — the floor
    that keeps nobody blocked on a crafter being online. Purchases mint an
    instance and sink the coin (deflationary tenet).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("stall", "cached_stock_listings")]

    stall = models.ForeignKey(
        MarketStall,
        on_delete=models.CASCADE,
        related_name="stock_listings",
    )
    template = models.ForeignKey(
        _TEMPLATE_FK,
        on_delete=models.PROTECT,
        related_name="stock_listings",
    )
    price = models.PositiveIntegerField(help_text="Coppers. PLACEHOLDER pricing.")
    is_active = models.BooleanField(default=True)
    min_regard = models.IntegerField(
        null=True,
        blank=True,
        validators=regard_validators,
        help_text=(
            "Reserved-stock access gate (#2995): the stall's shopkeeper_persona's "
            "NpcRegard of the buyer must meet this to see/buy the listing, above and "
            "beyond the global refusal floor. Null (default) = no extra gate."
        ),
    )

    class Meta:
        ordering = ["stall", "template__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["stall", "template"], name="items_market_stock_unique_per_stall"
            ),
        ]

    def clean(self) -> None:
        """Reject an authored ``min_regard`` on a stall with no shopkeeper (#2995).

        Nothing to gate against when the stall is anonymous.
        """
        if self.min_regard is not None and (
            self.stall_id is None or self.stall.shopkeeper_persona_id is None
        ):
            msg = "min_regard requires the stall to have a shopkeeper_persona."
            raise ValidationError({"min_regard": msg})

    def __str__(self) -> str:
        return f"{self.template} @ {self.price}c ({self.stall.name})"


class WareListing(PopsParentRowsMixin, SharedMemoryModel):
    """A PC's unfinished ware for sale: a real crafted instance (#2066).

    Stock is finite because each unit is an actual ``ItemInstance`` the
    crafter produced. Sold generic; the buyer's purchase transfers the item
    plus a ``FinishingPass`` (name, prose, whichever style/facet slots the
    crafter left open).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("stall", "cached_open_ware_listings"),
    ]

    stall = models.ForeignKey(
        MarketStall,
        on_delete=models.CASCADE,
        related_name="ware_listings",
    )
    item_instance = models.OneToOneField(
        _INSTANCE_FK,
        on_delete=models.CASCADE,
        related_name="ware_listing",
    )
    seller_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="ware_listings",
        help_text="The persona listing (and credited as crafter via the instance).",
    )
    price = models.PositiveIntegerField(help_text="Coppers.")
    open_style_slot = models.BooleanField(
        default=True,
        help_text="Whether the finishing pass may attach a style.",
    )
    open_facet_slot = models.BooleanField(
        default=False,
        help_text="Whether the finishing pass may attach a facet.",
    )
    listed_at = models.DateTimeField(auto_now_add=True)
    sold_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-listed_at"]
        indexes = [models.Index(fields=["stall", "sold_at"])]

    def __str__(self) -> str:
        return f"{self.item_instance} @ {self.price}c"


def open_ware_listings() -> "models.QuerySet[WareListing]":
    """The unsold wares, with what a browse names: the one query behind
    ``MarketStall.cached_open_ware_listings`` and the Market page's prefetch of it."""
    return WareListing.objects.filter(sold_at__isnull=True).select_related(
        "item_instance", "seller_persona"
    )


class FinishingPass(SharedMemoryModel):
    """The buyer's one-time right to finish a purchased ware (#2066).

    The description is the buyer's (design tenet — no generated prose,
    ever): consuming the pass sets the instance's custom name/description
    and stamps the **designer** credit. Open slots let the finishing also
    attach a style/facet through the normal crafting seam.
    """

    listing = models.OneToOneField(
        WareListing,
        on_delete=models.CASCADE,
        related_name="finishing_pass",
    )
    buyer_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="finishing_passes",
    )
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        verbose_name_plural = "Finishing passes"

    def __str__(self) -> str:
        state = "consumed" if self.consumed_at else "open"
        return f"FinishingPass<{self.listing_id}> ({state})"


class CraftingServiceOffer(SharedMemoryModel):
    """A crafter's standing offer: their skill, your item, at their shop (#2066).

    Arx 1's real loop made consensual and priced. Executes only in the
    offering crafter's shop room (crafting is station-anchored), whether or
    not the crafter is online; the buyer supplies the item + materials and
    runs the attempt; the crafter's traits roll the check and their purse
    takes the fee.
    """

    crafter_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="crafting_service_offers",
    )
    recipe_kind = models.CharField(
        max_length=40,
        help_text="CraftingRecipeKind this offer covers (attachment crafting).",
    )
    shop_room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        related_name="crafting_service_offers",
        help_text="The crafter's shop — service runs require presence here.",
    )
    fee = models.PositiveIntegerField(help_text="Coppers per attempt. PLACEHOLDER.")
    is_active = models.BooleanField(default=True)
    min_regard = models.IntegerField(
        null=True,
        blank=True,
        validators=regard_validators,
        help_text=(
            "Access gate on top of the global refusal floor (#2995): the crafter's "
            "NpcRegard of the buyer must meet this. No-op when crafter_persona is a "
            "PC (NpcRegard never holds a PC's opinion, ADR-0085). Null = no extra gate."
        ),
    )

    class Meta:
        ordering = ["crafter_persona", "recipe_kind"]
        constraints = [
            models.UniqueConstraint(
                fields=["crafter_persona", "recipe_kind", "shop_room"],
                name="items_market_service_offer_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.crafter_persona} offers {self.recipe_kind} ({self.fee}c)"


class MarketSale(SharedMemoryModel):
    """Provenance ledger row for every market transaction (#2066)."""

    class SaleKind(models.TextChoices):
        STOCK = "stock", "NPC Stock"
        WARE = "ware", "Ware"
        SERVICE = "service", "Crafting Service"
        FENCE = "fence", "Fenced Goods"

    kind = models.CharField(max_length=10, choices=SaleKind.choices)
    buyer_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.PROTECT,
        related_name="market_purchases",
        null=True,
        blank=True,
        help_text="Null for FENCE sales — the buyer is the NPC fence (#2862).",
    )
    seller_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="market_sales",
        help_text="Null for NPC stock sales (pure sink).",
    )
    item_instance = models.ForeignKey(
        _INSTANCE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="market_sales",
    )
    price = models.PositiveIntegerField()
    host_cut = models.PositiveIntegerField(default=0)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-occurred_at"]

    def __str__(self) -> str:
        return f"Sale<{self.kind}>(#{self.pk}, {self.price}c)"
