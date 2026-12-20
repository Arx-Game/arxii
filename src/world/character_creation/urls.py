"""
Character Creation URL configuration.
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from world.character_creation.cg_copy_views import CGCopyViewSet
from world.character_creation.views import (
    BeginningsViewSet,
    CanCreateCharacterView,
    CGCombatStyleOptionViewSet,
    CGExplanationsView,
    CGGiftOptionViewSet,
    CGGlimpseTagViewSet,
    CGOriginTemplateViewSet,
    CGPointBudgetViewSet,
    CGTechniqueOptionViewSet,
    CGVacancyViewSet,
    CharacterDraftViewSet,
    ClaimableTitleViewSet,
    DraftApplicationViewSet,
    DraftColoringViewSet,
    DraftMarkingViewSet,
    DraftStrikingFeatureViewSet,
    FormOptionsView,
    GenderViewSet,
    PathViewSet,
    PronounsViewSet,
    SpeciesViewSet,
    StartingAreaViewSet,
    TraditionViewSet,
)
from world.roster.views import FamilyViewSet
from world.tarot.views import NamingRitualConfigView, TarotCardViewSet

app_name = "character_creation"

router = DefaultRouter()
router.register("starting-areas", StartingAreaViewSet, basename="starting-area")
router.register("beginnings", BeginningsViewSet, basename="beginnings")
router.register("species", SpeciesViewSet, basename="species")
router.register("cg-budgets", CGPointBudgetViewSet, basename="cg-budget")
router.register("families", FamilyViewSet, basename="family")
router.register("genders", GenderViewSet, basename="gender")
router.register("pronouns", PronounsViewSet, basename="pronouns")
router.register("paths", PathViewSet, basename="path")
router.register("traditions", TraditionViewSet, basename="tradition")
router.register("drafts", CharacterDraftViewSet, basename="draft")
router.register("draft-markings", DraftMarkingViewSet, basename="draft-marking")
router.register(
    "draft-striking-features", DraftStrikingFeatureViewSet, basename="draft-striking-feature"
)
router.register("draft-colorings", DraftColoringViewSet, basename="draft-coloring")
router.register("applications", DraftApplicationViewSet, basename="application")
router.register("house-titles", ClaimableTitleViewSet, basename="house-title")
router.register("tarot-cards", TarotCardViewSet, basename="tarot-card")
router.register("gifts", CGGiftOptionViewSet, basename="cg-gift-option")
router.register("combat-styles", CGCombatStyleOptionViewSet, basename="cg-combat-style-option")
router.register("technique-options", CGTechniqueOptionViewSet, basename="cg-technique-option")
router.register("glimpse-tags", CGGlimpseTagViewSet, basename="cg-glimpse-tag")
router.register("origin-templates", CGOriginTemplateViewSet, basename="cg-origin-template")
router.register("vacancies", CGVacancyViewSet, basename="cg-vacancy")
router.register("copy", CGCopyViewSet, basename="cg-copy")

urlpatterns = [
    # Router-based URLs
    path("", include(router.urls)),
    # Standalone eligibility check
    path("can-create/", CanCreateCharacterView.as_view(), name="can-create"),
    # CG explanatory text (admin-editable)
    path("explanations/", CGExplanationsView.as_view(), name="explanations"),
    # Form options for a species
    path(
        "form-options/<int:species_id>/",
        FormOptionsView.as_view(),
        name="form-options",
    ),
    # Naming ritual configuration
    path(
        "naming-ritual-config/",
        NamingRitualConfigView.as_view(),
        name="naming-ritual-config",
    ),
]
