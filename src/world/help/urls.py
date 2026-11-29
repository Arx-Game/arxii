"""URL configuration for the help entries API (#5346)."""

from rest_framework.routers import DefaultRouter

from world.help.views import HelpEntryViewSet

router = DefaultRouter()
router.register("entries", HelpEntryViewSet, basename="help-entry")

urlpatterns = router.urls
