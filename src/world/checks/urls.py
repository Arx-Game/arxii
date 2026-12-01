"""URL configuration for checks API."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from world.checks.views import (
    CheckCallPreviewView,
    CheckCallTargetViewSet,
    CheckCardView,
    CheckTypeViewSet,
    ConsequenceOutcomeViewSet,
    GMWordsView,
    PlayerCheckTypeViewSet,
)

router = DefaultRouter()
router.register("check-types", CheckTypeViewSet, basename="check-type")
router.register("player-check-types", PlayerCheckTypeViewSet, basename="player-check-type")
router.register("check-call-targets", CheckCallTargetViewSet, basename="check-call-target")
router.register("consequence-outcomes", ConsequenceOutcomeViewSet, basename="consequence-outcome")

app_name = "checks"
urlpatterns = [
    path("difficulty-words/", GMWordsView.as_view(), name="difficulty-words"),
    path("call-preview/", CheckCallPreviewView.as_view(), name="call-preview"),
    path("card/", CheckCardView.as_view(), name="card"),
    *router.urls,
]
