"""Django admin configuration for the goals system."""

from typing import Any

from django.contrib import admin
from django.http import HttpRequest

from world.goals.models import CharacterGoal, GoalBonusUsage, GoalJournal
from world.secrets.entry_visibility import sync_rumor_secret


@admin.register(CharacterGoal)
class CharacterGoalAdmin(admin.ModelAdmin):
    """Admin for CharacterGoal instances."""

    list_display = ["character", "ordinal", "title", "points", "status", "updated_at"]
    list_filter = ["status"]
    search_fields = ["character__character__db_key", "title", "description"]
    list_select_related = ["character"]
    raw_id_fields = ["character"]
    # Read-only (#5381): ``set_entry_visibility`` is the one writer of these columns,
    # because a rumor's secret has to be made or let go of with them.
    readonly_fields = ["visibility", "is_shareable", "public_reach", "rumor_secret"]

    def save_model(self, request: HttpRequest, obj: CharacterGoal, form: Any, change: bool) -> None:
        """Save, then rewrite a rumor's secret so it repeats the words just saved (call 94)."""
        super().save_model(request, obj, form, change)
        sync_rumor_secret(obj)


@admin.register(GoalJournal)
class GoalJournalAdmin(admin.ModelAdmin):
    """Admin for GoalJournal entries."""

    list_display = ["character", "title", "goal", "is_public", "xp_awarded", "created_at"]
    list_filter = ["is_public", "created_at"]
    search_fields = ["character__character__db_key", "title", "content"]
    list_select_related = ["character", "goal"]
    raw_id_fields = ["character", "goal"]
    date_hierarchy = "created_at"


@admin.register(GoalBonusUsage)
class GoalBonusUsageAdmin(admin.ModelAdmin):
    """The goal bonuses each character has used on the last date they used one. A
    character with no row has used none, and a row for an earlier date counts as none
    used today."""

    list_display = ["character", "day", "used"]
    search_fields = ["character__character__db_key"]
    list_select_related = ["character"]
    raw_id_fields = ["character"]
