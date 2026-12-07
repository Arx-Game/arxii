"""URL configuration for the quirks API (#5381)."""

from django.urls import path

from world.quirks.views import (
    QuirkJournalViewSet,
    QuirkViewSet,
    ReverieViewSet,
    TaggedCheckViewSet,
)

app_name = "quirks"

urlpatterns = [
    path(
        "my-quirks/",
        QuirkViewSet.as_view({"get": "list", "post": "create"}),
        name="my-quirks-list",
    ),
    path(
        "my-quirks/<int:pk>/",
        QuirkViewSet.as_view({"patch": "partial_update", "delete": "destroy"}),
        name="my-quirks-detail",
    ),
    path(
        "reveries/",
        ReverieViewSet.as_view({"get": "list"}),
        name="reveries",
    ),
    path(
        "journals/",
        QuirkJournalViewSet.as_view({"get": "list", "post": "create"}),
        name="journals-list",
    ),
    path(
        "tagged-checks/",
        TaggedCheckViewSet.as_view({"get": "list"}),
        name="tagged-checks-list",
    ),
    path(
        "tagged-checks/<int:pk>/",
        TaggedCheckViewSet.as_view({"get": "retrieve", "patch": "partial_update"}),
        name="tagged-checks-detail",
    ),
]
