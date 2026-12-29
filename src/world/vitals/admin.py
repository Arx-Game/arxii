from django.contrib import admin
from django.db.models import Q

from world.vitals.constants import CHARACTER_HEALTH_COLUMN
from world.vitals.health import move_health
from world.vitals.models import CarriedBody, CharacterVitals, LevelHealth, VitalsConsequenceConfig


@admin.register(CharacterVitals)
class CharacterVitalsAdmin(admin.ModelAdmin):
    readonly_fields = ("health",)
    autocomplete_fields = ["character_sheet", "died_in_scene"]
    list_display = [
        "character_sheet",
        "health",
        "max_health",
        "life_state",
        "died_at",
        "death_certain_pending",
    ]
    list_filter = ["life_state", "death_certain_pending"]
    search_fields = ["character_sheet__character__db_key"]


@admin.register(LevelHealth)
class LevelHealthAdmin(admin.ModelAdmin):
    """Every level's health on one page, typed by hand (#6078). A blank cell uses the old sum."""

    list_display = ["level", "character", "mook", "elite", "boss"]
    list_editable = ["character", "mook", "elite", "boss"]
    list_per_page = 50

    def get_readonly_fields(self, request, obj=None) -> tuple[str, ...]:  # noqa: ARG002
        """A row keeps its level: moving it would change two levels' health at once."""
        return () if obj is None else ("level",)

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        """Blanking a cell already brings the older sum back."""
        return False

    def save_model(self, request, obj, form, change) -> None:
        """A changed character cell reaches the characters already at that level.

        One who was unhurt stays unhurt at the new maximum. One who was hurt keeps the health
        she has, as in every other recompute.
        """
        super().save_model(request, obj, form, change)
        if CHARACTER_HEALTH_COLUMN not in form.changed_data:
            return
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.magic.services.threads import (  # noqa: PLC0415
            recompute_max_health_with_threads,
        )

        # A mentor bond can lift or cap the level her health is read at, so bonded sheets count.
        at_level = Q(character_class_levels__is_primary=True) & Q(
            character_class_levels__level=obj.level
        )
        mentored = Q(mentor_bonds_as_sidekick__isnull=False) | Q(
            mentor_bonds_as_mentor__isnull=False
        )
        for sheet in CharacterSheet.objects.filter(at_level | mentored).distinct():
            vitals = CharacterVitals.objects.filter(character_sheet=sheet).first()
            unhurt = vitals is not None and vitals.health >= vitals.max_health
            recompute_max_health_with_threads(sheet)
            if unhurt:
                move_health(vitals, "initialize")


@admin.register(VitalsConsequenceConfig)
class VitalsConsequenceConfigAdmin(admin.ModelAdmin):
    """Singleton (pk=1) — global fallback consequence pools for survivability.

    knockout_pool fires when a character is knocked out (damage-type-agnostic).
    default_wound_pool / default_death_pool are the fallbacks used when a
    DamageType doesn't specify its own wound_pool / death_pool. Leaving a slot
    null makes that branch skip silently. physical_damage_type names the type
    untyped damage is (#4742). The three condition fields name the acute-peril
    conditions (Bleeding Out, Plummeting, Surrounded) so code never matches them
    by name (#4739).
    """

    list_display = [
        "pk",
        "knockout_pool",
        "default_wound_pool",
        "default_death_pool",
        "updated_at",
    ]
    fieldsets = [
        (
            None,
            {
                "fields": [
                    "knockout_pool",
                    "default_wound_pool",
                    "default_death_pool",
                    "physical_damage_type",
                    "bleed_out_condition",
                    "plummeting_condition",
                    "surrounded_condition",
                ]
            },
        ),
        (
            None,
            {
                "fields": [
                    "death_base_difficulty_level",
                    "knockout_base_difficulty_level",
                    "wound_base_difficulty_level",
                    "wake_base_difficulty_level",
                ]
            },
        ),
        (
            None,
            {
                "fields": [
                    "death_scaling_per_percent_tenths",
                    "knockout_scaling_per_percent_tenths",
                    "wound_scaling_per_percent_tenths",
                    "wake_scaling_per_percent_tenths",
                    "wake_ease_per_round_tenths",
                    "wake_guaranteed_rounds",
                    "stamina_to_health_weight",
                    "aging_difficulty_per_year_tenths",
                    "frailty_fail_severity",
                    "frailty_partial_severity",
                    "aging_floor_fraction",
                    "aging_death_window_ic_days",
                    "auto_retire_days",
                    "death_condolence_body",
                ]
            },
        ),
    ]
    autocomplete_fields = [
        "knockout_pool",
        "default_wound_pool",
        "default_death_pool",
        "physical_damage_type",
        "bleed_out_condition",
        "plummeting_condition",
        "surrounded_condition",
    ]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second config — there can be only one."""
        return not VitalsConsequenceConfig.objects.cached_exists()


@admin.register(CarriedBody)
class CarriedBodyAdmin(admin.ModelAdmin):
    """Who is currently carrying whom (#2852) — transient, but worth seeing."""

    list_display = ["carrier", "carried", "created_at"]
    raw_id_fields = ["carrier", "carried"]
    readonly_fields = ["created_at"]
