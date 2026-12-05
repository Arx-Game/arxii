"""Django admin configuration for personality quirks and reveries (#5381)."""

from django.contrib import admin

from world.quirks.models import Quirk, QuirkConfig, ReverieEarning, ReveriePool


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


@admin.register(ReveriePool)
class ReveriePoolAdmin(admin.ModelAdmin):
    """The reveries each character holds. A character with no row holds none."""

    list_display = ["character", "held"]
    search_fields = ["character__character__db_key"]
    list_select_related = ["character"]
    raw_id_fields = ["character"]


@admin.register(ReverieEarning)
class ReverieEarningAdmin(admin.ModelAdmin):
    """What each source has paid a character in a game week. Read-only: the rows are the
    record ``earn_reverie`` keeps so that no source pays past its weekly count."""

    list_display = ["character", "game_week", "source", "count"]
    list_filter = ["source"]
    search_fields = ["character__character__db_key"]
    list_select_related = ["character", "game_week"]
    raw_id_fields = ["character", "game_week"]
    readonly_fields = ["character", "game_week", "source", "count"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Rows are written by ``earn_reverie`` only."""
        return False


@admin.register(QuirkConfig)
class QuirkConfigAdmin(admin.ModelAdmin):
    """The numbers behind reveries, the crashout, the two XP awards and the weekly cap on
    development from a tagged check (#5381).

    A singleton at pk 1: one row, never added twice or deleted. Until the row is added
    the game reads the field defaults.
    """

    list_display = [
        "reverie_held_limit",
        "like_reveries_per_week",
        "hang_up_reveries_per_week",
        "goal_reveries_per_week",
        "crashout_fatigue",
        "crashout_dismay",
        "goal_completion_xp",
        "tagged_check_first_xp",
        "tagged_development_cap_per_level",
    ]
    autocomplete_fields = ["dismay_condition"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not QuirkConfig.objects.cached_exists()

    def has_delete_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        """The singleton is never deleted."""
        return False
