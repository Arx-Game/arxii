"""URL configuration for actions API."""

from django.urls import path

from actions.target_menu_views import TargetMenuView
from actions.views import (
    AvailableActionsView,
    DispatchActionView,
    PeopleHereView,
    PersonaMenuView,
)

app_name = "actions"

urlpatterns = [
    path(
        "characters/<int:character_id>/available/",
        AvailableActionsView.as_view(),
        name="available-actions",
    ),
    path(
        "characters/<int:character_id>/people-here/",
        PeopleHereView.as_view(),
        name="people-here",
    ),
    path(
        "characters/<int:character_id>/dispatch/",
        DispatchActionView.as_view(),
        name="dispatch-action",
    ),
    path(
        "characters/<int:character_id>/personas/<int:persona_id>/menu/",
        PersonaMenuView.as_view(),
        name="persona-menu",
    ),
    path(
        "characters/<int:character_id>/<str:target_kind>/<int:target_id>/menu/",
        TargetMenuView.as_view(),
        name="target-menu",
    ),
]
