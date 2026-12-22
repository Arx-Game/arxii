"""
URL configuration for the goals API.
"""

from django.urls import path

from world.goals.views import (
    CharacterGoalViewSet,
    GoalJournalViewSet,
)

app_name = "goals"

urlpatterns = [
    # Character goals
    path(
        "my-goals/",
        CharacterGoalViewSet.as_view({"get": "list"}),
        name="my-goals-list",
    ),
    path(
        "my-goals/update/",
        CharacterGoalViewSet.as_view({"post": "update_all"}),
        name="my-goals-update",
    ),
    path(
        "my-goals/<int:pk>/complete/",
        CharacterGoalViewSet.as_view({"post": "complete"}),
        name="my-goals-complete",
    ),
    # Journals
    path(
        "journals/",
        GoalJournalViewSet.as_view({"get": "list", "post": "create"}),
        name="journals-list",
    ),
    path(
        "journals/public/",
        # Routed by hand, so the action's own permission classes are passed here: the
        # public list names no character.
        GoalJournalViewSet.as_view({"get": "public"}, **GoalJournalViewSet.public.kwargs),
        name="journals-public",
    ),
]
