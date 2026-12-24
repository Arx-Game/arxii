"""Market read API (#2066): square browse + shop directory.

Read-only viewsets; all mutations dispatch through the market actions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Prefetch
import django_filters
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from web.api.mixins import ActingPersonaMixin
from world.items.market.models import (
    CraftingServiceOffer,
    FinishingPass,
    MarketSquare,
    MarketStall,
    StockListing,
    open_ware_listings,
)
from world.items.market.serializers import (
    FinishingPassSerializer,
    MarketSquareSerializer,
    ServiceOfferSerializer,
)

if TYPE_CHECKING:
    from django.db.models import QuerySet


class MarketSquareFilterSet(django_filters.FilterSet):
    realm = django_filters.NumberFilter(field_name="realm_id")

    class Meta:
        model = MarketSquare
        fields = ["realm"]


class MarketSquareViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """Browse market squares with their stalls and live listings."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    # Each list lives on the shared square or stall until a write to one of its rows drops it
    # (``parent_cached_rows``), so a page loaded again asks for nothing it already has (#5771).
    queryset = MarketSquare.objects.prefetch_related(
        Prefetch(
            "stalls",
            queryset=MarketStall.objects.select_related("owner_persona", "shopkeeper_persona"),
            to_attr="cached_stalls",
        ),
        Prefetch(
            "cached_stalls__stock_listings",
            queryset=StockListing.objects.select_related("template"),
            to_attr="cached_stock_listings",
        ),
        Prefetch(
            "cached_stalls__ware_listings",
            queryset=open_ware_listings(),
            to_attr="cached_open_ware_listings",
        ),
    ).order_by("name")
    serializer_class = MarketSquareSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = MarketSquareFilterSet


class ServiceOfferFilterSet(django_filters.FilterSet):
    recipe_kind = django_filters.CharFilter(field_name="recipe_kind")

    class Meta:
        model = CraftingServiceOffer
        fields = ["recipe_kind"]


class ServiceOfferViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """The shop directory: standing craft-as-service offers (visit to use).

    Regard-gated (#2995): for a resolvable viewer, an offer is invisible when
    it fails ``_regard_gate_passes`` against the crafter — the EXACT same
    predicate (refusal floor + any authored ``min_regard``) the purchase-time
    gate checks, so a hard-refused buyer never sees an offer they'd bounce
    off at purchase. Visibility = eligibility, no separate rule. An
    unresolvable viewer (no roster tenure) can't have their regard evaluated,
    so only ``min_regard``-authored offers are hidden as a conservative
    default.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = (
        CraftingServiceOffer.objects.filter(is_active=True)
        .select_related("crafter_persona", "shop_room")
        .order_by("recipe_kind", "fee")
    )
    serializer_class = ServiceOfferSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ServiceOfferFilterSet

    def get_queryset(self) -> QuerySet[CraftingServiceOffer]:
        from world.items.market.services import _regard_gate_passes  # noqa: PLC0415

        qs = super().get_queryset()
        viewer = self.acting_persona
        if viewer is not None:
            # The refusal floor can bite on ANY offer (crafter_persona is
            # always set), not only min_regard-authored ones — check every
            # offer, not just the gated subset.
            hidden_ids = [
                offer.pk
                for offer in qs
                if not _regard_gate_passes(offer.crafter_persona, viewer, offer.min_regard)
            ]
        else:
            hidden_ids = list(qs.filter(min_regard__isnull=False).values_list("pk", flat=True))
        return qs.exclude(pk__in=hidden_ids) if hidden_ids else qs


class FinishingPassFilterSet(django_filters.FilterSet):
    class Meta:
        model = FinishingPass
        fields = ["listing"]


class FinishingPassViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """The bought pieces that still wait for a name from the face the request acts as (#5757).

    A finishing right belongs to the persona that bought the piece, and ``finish_ware``
    refuses any other, so another face's pieces are not listed.
    """

    queryset = (
        FinishingPass.objects.filter(
            consumed_at__isnull=True, listing__item_instance__destroyed_at__isnull=True
        )
        .select_related("listing__item_instance__template")
        .order_by("pk")
    )
    serializer_class = FinishingPassSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = FinishingPassFilterSet

    def get_queryset(self) -> QuerySet[FinishingPass]:
        viewer = self.acting_persona
        return (
            super().get_queryset().filter(buyer_persona=viewer)
            if viewer
            else (FinishingPass.objects.none())
        )
