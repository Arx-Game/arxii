from django.contrib import admin

from world.contributors.models import ContentContributor


@admin.register(ContentContributor)
class ContentContributorAdmin(admin.ModelAdmin):
    list_display = ["name"]
    search_fields = ["name", "notes"]

    # PlayerData.contributor's reverse accessor. PlayerData is a large table
    # (web_admin.checks.LARGE_TABLE_MODELS), but this reverse O2O is never
    # rendered as a form widget - it isn't listed in fieldsets/list_display -
    # so there is no <select> to blow up. Exempt rather than autocomplete.
    large_table_widget_exempt = ["player_data"]
