"""Django admin configuration for personality quirks (#5381)."""

from django.contrib import admin

from world.quirks.models import Quirk


@admin.register(Quirk)
class QuirkAdmin(admin.ModelAdmin):
    """Admin for a character's likes and hang-ups.

    The visibility columns are read-only here: ``set_entry_visibility`` is their one
    writer, because a rumor's secret has to be made or let go of with them.
    """

    list_display = [
        "character",
        "kind",
        "name",
        "status",
        "visibility",
        "public_reach",
        "updated_at",
    ]
    list_filter = ["kind", "status", "visibility", "public_reach"]
    search_fields = ["character__character__db_key", "name", "description"]
    list_select_related = ["character"]
    raw_id_fields = ["character"]
    readonly_fields = ["visibility", "is_shareable", "public_reach", "rumor_secret"]
