"""Django admin configuration for personality quirks and reveries (#5381)."""

from typing import Any

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest

from world.quirks.models import (
    Quirk,
    QuirkConfig,
    QuirkJournalLink,
    ReverieEarning,
    ReveriePool,
    TaggedCheck,
)
from world.quirks.readers import records_staff_may_read
from world.secrets.entry_visibility import sync_rumor_secret


@admin.register(Quirk)
class QuirkAdmin(admin.ModelAdmin):
    """Admin for a character's likes and struggles.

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

    def save_model(self, request: HttpRequest, obj: Quirk, form: Any, change: bool) -> None:
        """Save, then rewrite a rumor's secret so it repeats the words just saved (call 94)."""
        super().save_model(request, obj, form, change)
        sync_rumor_secret(obj)


@admin.register(QuirkJournalLink)
class QuirkJournalLinkAdmin(admin.ModelAdmin):
    """Which like or struggle a journal entry is about (#5381).

    The entry itself is a goal journal entry and is read and edited on its own admin
    page. A link is written by play with the entry, in the service that also pays the
    entry's XP, so none is added or changed here. Deleting one leaves the entry as an
    entry about nothing, and lets its quirk be deleted if it has no other record.
    """

    list_display = ["journal", "quirk", "quirk_kind"]
    list_filter = ["quirk__kind"]
    search_fields = [
        "quirk__character__character__db_key",
        "quirk__name",
        "journal__title",
    ]
    list_select_related = ["journal", "quirk"]
    raw_id_fields = ["journal", "quirk"]

    @admin.display(description="Kind", ordering="quirk__kind")
    def quirk_kind(self, obj: QuirkJournalLink) -> str:
        return obj.quirk.get_kind_display()

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False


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


@admin.register(TaggedCheck)
class TaggedCheckAdmin(admin.ModelAdmin):
    """The record of each roll, or interaction with no roll, a player said was about a
    goal, a like or a struggle (#5381).

    Rows play writes: staff inspect them, and nobody adds, edits or deletes one by hand,
    as with the play rows in the magic admin. A hand-made row would count as a use of an
    entry, draw on the day's goal bonus and be read by the weekly rewards.

    The list holds the records staff may read and no others: a record on a very private
    interaction, or on a pose its writer deleted, is its player's alone (call 89), and
    ``records_staff_may_read`` is the filter the record API applies to staff too. The
    player's note shows on a record's own page, as the API sends it to staff; it is not a
    list column and is not searched.
    """

    list_display = [
        "id",
        "character",
        "goal",
        "quirk",
        "check_type",
        "outcome",
        "goal_bonus",
        "reverie_spent",
        "development_settled",
        "created_at",
    ]
    list_filter = ["reverie_spent", "development_settled", "quirk__kind", "outcome"]
    search_fields = ["character__character__db_key", "goal__title", "quirk__name"]
    list_select_related = ["character", "goal", "quirk", "check_type", "outcome"]
    raw_id_fields = [
        "character",
        "goal",
        "quirk",
        "consequence_outcome",
        "check_type",
        "interaction",
        "recorded_act",
        "game_week",
    ]
    date_hierarchy = "created_at"

    def get_queryset(self, request: HttpRequest) -> QuerySet[TaggedCheck]:
        return super().get_queryset(request).filter(records_staff_may_read())

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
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
        "struggle_reveries_per_week",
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
