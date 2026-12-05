"""Django admin configuration for the goals system."""

from django.contrib import admin

from world.goals.models import CharacterGoal, GoalJournal


@admin.register(CharacterGoal)
class CharacterGoalAdmin(admin.ModelAdmin):
    """Admin for CharacterGoal instances."""

    list_display = ["character", "title", "horizon", "ordinal", "points", "status", "updated_at"]
    list_filter = ["status", "horizon"]
    search_fields = ["character__character__db_key", "title", "description"]
    list_select_related = ["character"]
    raw_id_fields = ["character"]
    # Read-only (#5381): ``set_entry_visibility`` is the one writer of these columns,
    # because a rumor's secret has to be made or let go of with them.
    readonly_fields = ["visibility", "is_shareable", "public_reach", "rumor_secret"]


@admin.register(GoalJournal)
class GoalJournalAdmin(admin.ModelAdmin):
    """Admin for GoalJournal entries."""

    list_display = ["character", "title", "goal", "is_public", "xp_awarded", "created_at"]
    list_filter = ["is_public", "created_at"]
    search_fields = ["character__character__db_key", "title", "content"]
    list_select_related = ["character", "goal"]
    raw_id_fields = ["character", "goal"]
    date_hierarchy = "created_at"
