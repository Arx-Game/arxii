"""URL configuration for items API endpoints."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from world.items.makeover_views import MakeoverConsentRequestViewSet
from world.items.market.views import (
    FinishingPassViewSet,
    MarketSquareViewSet,
    ServiceOfferViewSet,
)
from world.items.review_views import FashionReviewView
from world.items.trade.views import TradeSessionViewSet
from world.items.views import (
    EquippedItemViewSet,
    FashionJudgementViewSet,
    FashionPresentationViewSet,
    GemCutViewSet,
    InteractionTypeViewSet,
    ItemCreateCraftViewSet,
    ItemFacetViewSet,
    ItemInstanceViewSet,
    ItemStyleCraftViewSet,
    ItemTemplateViewSet,
    OutfitSlotViewSet,
    OutfitViewSet,
    QualityTierViewSet,
    ReclamationClaimViewSet,
    StyleViewSet,
    VisibleItemDetailViewSet,
    VisibleMarkingViewSet,
    VisibleWornItemViewSet,
)
from world.items.views_station import LabStationViewSet

router = DefaultRouter()
router.register("quality-tiers", QualityTierViewSet, basename="quality-tier")
router.register("makeover-requests", MakeoverConsentRequestViewSet, basename="makeover-request")
router.register("styles", StyleViewSet, basename="style")
router.register("market-squares", MarketSquareViewSet, basename="market-square")
router.register("service-offers", ServiceOfferViewSet, basename="service-offer")
router.register("finishing-passes", FinishingPassViewSet, basename="finishing-pass")
router.register("interaction-types", InteractionTypeViewSet, basename="interaction-type")
router.register("reclamation-claims", ReclamationClaimViewSet, basename="reclamation-claim")
router.register("templates", ItemTemplateViewSet, basename="item-template")
router.register("item-facets", ItemFacetViewSet, basename="item-facet")
router.register("item-styles", ItemStyleCraftViewSet, basename="item-style")
router.register("gem-cuts", GemCutViewSet, basename="gem-cut")
router.register("crafting/create", ItemCreateCraftViewSet, basename="item-craft-create")
router.register("equipped-items", EquippedItemViewSet, basename="equipped-item")
router.register("inventory", ItemInstanceViewSet, basename="item-instance")
router.register("outfits", OutfitViewSet, basename="outfit")
router.register("outfit-slots", OutfitSlotViewSet, basename="outfit-slot")
router.register("visible-worn", VisibleWornItemViewSet, basename="visible-worn")
router.register("visible-markings", VisibleMarkingViewSet, basename="visible-marking")
router.register(
    "visible-item-detail",
    VisibleItemDetailViewSet,
    basename="visible-item-detail",
)
router.register(
    "fashion-presentations",
    FashionPresentationViewSet,
    basename="fashion-presentation",
)
router.register(
    "fashion-judgements",
    FashionJudgementViewSet,
    basename="fashion-judgement",
)
router.register("lab-stations", LabStationViewSet, basename="lab-station")
router.register("trade-sessions", TradeSessionViewSet, basename="trade-session")

urlpatterns = [
    path("fashion-review/", FashionReviewView.as_view(), name="fashion-review"),
    *router.urls,
]
