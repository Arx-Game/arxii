"""URL configuration for mechanics API."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from world.mechanics.target_words_views import TargetWordsViewSet
from world.mechanics.views import (
    ChallengeInstanceViewSet,
    ChallengeTemplateViewSet,
    CharacterModifierViewSet,
    ModifierCategoryViewSet,
    ModifierTargetViewSet,
    SituationInstanceViewSet,
    SituationTemplateViewSet,
)

app_name = "mechanics"

router = DefaultRouter()
router.register(r"categories", ModifierCategoryViewSet, basename="modifier-category")
router.register(r"modifier-targets", ModifierTargetViewSet, basename="modifier-target")
router.register(r"character-modifiers", CharacterModifierViewSet, basename="character-modifier")
# Staff only (#5654): the words a target reads as, from a card's editor on the web.
router.register(r"target-words", TargetWordsViewSet, basename="target-words")
router.register(r"challenge-templates", ChallengeTemplateViewSet, basename="challenge-template")
router.register(r"challenge-instances", ChallengeInstanceViewSet, basename="challenge-instance")
router.register(r"situation-templates", SituationTemplateViewSet, basename="situation-template")
router.register(r"situation-instances", SituationInstanceViewSet, basename="situation-instance")

urlpatterns = [
    path("", include(router.urls)),
]
