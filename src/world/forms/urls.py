from django.urls import path
from rest_framework.routers import DefaultRouter

from world.forms.editor_views import KitDetailsBoxView, KitWornView, PersonaDetailsBoxView
from world.forms.views import (
    AlternateSelfViewSet,
    BuildViewSet,
    CharacterFormViewSet,
    FormTraitViewSet,
    HeightBandViewSet,
)

router = DefaultRouter()
router.register(r"traits", FormTraitViewSet, basename="formtrait")
router.register(r"character-forms", CharacterFormViewSet, basename="characterform")
router.register(r"height-bands", HeightBandViewSet, basename="heightband")
router.register(r"builds", BuildViewSet, basename="build")
router.register(r"alternate-selves", AlternateSelfViewSet, basename="alternateself")

urlpatterns = [
    path(
        "details-box/persona/<int:persona_id>/",
        PersonaDetailsBoxView.as_view(),
        name="details-box-persona",
    ),
    path("details-box/kit/", KitDetailsBoxView.as_view(), name="details-box-kit"),
    path("details-box/kit/worn/", KitWornView.as_view(), name="details-box-kit-worn"),
    *router.urls,
]
