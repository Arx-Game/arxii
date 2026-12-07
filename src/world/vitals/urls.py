"""Vitals system URL configuration."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from world.vitals.views import CharacterVitalsView, WoundViewSet

app_name = "vitals"
router = DefaultRouter()
router.register("wounds", WoundViewSet, basename="wound")

urlpatterns = [
    *router.urls,
    path("<int:character_id>/", CharacterVitalsView.as_view(), name="character-vitals"),
]
