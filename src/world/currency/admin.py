from django.contrib import admin

from world.currency.models import (
    CharacterPurse,
    CurrencyInstrumentDetails,
    CurrencyTransfer,
    DistinctionPurseDrain,
    DistinctionStartingGrant,
    FavorTokenDetails,
    OrganizationTreasury,
    Profession,
    PurseDrainWeek,
)


@admin.register(CharacterPurse)
class CharacterPurseAdmin(admin.ModelAdmin):
    list_display = ("character_sheet", "balance")
    search_fields = ("character_sheet__character__db_key",)
    raw_id_fields = ("character_sheet",)


@admin.register(OrganizationTreasury)
class OrganizationTreasuryAdmin(admin.ModelAdmin):
    list_display = ("organization", "balance", "spend_rank_max")
    search_fields = ("organization__name",)
    raw_id_fields = ("organization",)


@admin.register(CurrencyTransfer)
class CurrencyTransferAdmin(admin.ModelAdmin):
    list_display = (
        "amount",
        "reason",
        "from_holder_name",
        "to_holder_name",
        "created_at",
    )
    list_filter = ("created_at",)
    search_fields = ("reason", "from_holder_name", "to_holder_name")
    raw_id_fields = ("from_purse", "from_treasury", "to_purse", "to_treasury")
    # The snapshot is the ledger's record of who each side was; it is written by save().
    readonly_fields = ("from_holder_kind", "from_holder_name", "to_holder_kind", "to_holder_name")
    date_hierarchy = "created_at"


@admin.register(CurrencyInstrumentDetails)
class CurrencyInstrumentDetailsAdmin(admin.ModelAdmin):
    list_display = ("denomination", "face_value", "item_instance")
    list_filter = ("denomination",)
    raw_id_fields = ("item_instance",)


@admin.register(FavorTokenDetails)
class FavorTokenDetailsAdmin(admin.ModelAdmin):
    list_display = (
        "issuing_organization",
        "provenance_note",
        "minted_at",
        "redeemed_at",
        "item_instance",
    )
    list_filter = ("issuing_organization",)
    search_fields = ("provenance_note", "issuing_organization__name")
    raw_id_fields = ("item_instance", "issuing_organization")
    date_hierarchy = "minted_at"


@admin.register(DistinctionPurseDrain)
class DistinctionPurseDrainAdmin(admin.ModelAdmin):
    list_display = (
        "distinction",
        "drain_percent",
        "is_random",
        "takes_whole_purse",
        "floor_coppers",
    )
    search_fields = ("distinction__name",)
    raw_id_fields = ("distinction",)


@admin.register(DistinctionStartingGrant)
class DistinctionStartingGrantAdmin(admin.ModelAdmin):
    list_display = ("distinction", "coppers")
    search_fields = ("distinction__name",)
    raw_id_fields = ("distinction",)


@admin.register(PurseDrainWeek)
class PurseDrainWeekAdmin(admin.ModelAdmin):
    list_display = (
        "character_sheet",
        "game_week",
        "opening_balance",
        "outflows",
        "amount_drained",
        "drained_at",
    )
    list_filter = ("game_week",)
    search_fields = ("character_sheet__character__db_key",)
    raw_id_fields = ("character_sheet", "game_week")
    date_hierarchy = "snapshot_at"


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


@admin.register(Profession)
class ProfessionAdmin(admin.ModelAdmin):
    """#3831 - the on-grid job catalog: wage rate bought with a locked AP allotment."""

    list_display = ("name", "wage_per_ap", "ap_reservation_weekly", "chore_check_type")
    search_fields = ("name",)
    autocomplete_fields = ("chore_check_type",)
