from django.contrib import admin

from world.admin_utils import FoldedColumnsMixin, FoldedFieldsMixin, OneRowPerFormSet
from world.skills.admin_shared import name_before_save, update_skill_target
from world.skills.models import (
    CharacterSpecializationValue,
    Skill,
    SkillPointBudget,
    Specialization,
    TrainingAllocation,
)


class SpecializationInline(FoldedColumnsMixin, admin.TabularInline):
    """Inline admin for specializations under a skill."""

    model = Specialization
    formset = OneRowPerFormSet
    extra = 1
    fields = ["name", "tooltip", "display_order", "is_active"]
    folded_fields = ["display_order"]
    ordering = ["display_order", "name"]


@admin.register(Skill)
class SkillAdmin(FoldedFieldsMixin, admin.ModelAdmin):
    """The skill authoring page: a skill is a Trait of type Skill (#5008, #5015)."""

    folded_fields = ["is_public", "display_order"]

    list_display = ["name", "category", "is_active", "display_order"]
    list_filter = ["category", "is_active"]
    search_fields = ["name", "description", "tooltip"]
    ordering = ["display_order", "name"]
    exclude = ["trait_type"]  # always Skill; Skill.save sets it
    inlines = [SpecializationInline]

    def save_model(self, request, obj, form, change):
        """Save the skill, and make sure its modifier target exists and has its name (#4820)."""
        super().save_model(request, obj, form, change)
        update_skill_target(request, obj, old_name=name_before_save(form))


@admin.register(Specialization)
class SpecializationAdmin(admin.ModelAdmin):
    """Admin for specializations."""

    list_display = ["name", "parent_skill", "is_active", "display_order"]
    list_filter = ["parent_skill", "is_active"]
    search_fields = ["name", "description", "tooltip", "parent_skill__name"]
    ordering = ["parent_skill__name", "display_order", "name"]


@admin.register(CharacterSpecializationValue)
class CharacterSpecializationValueAdmin(admin.ModelAdmin):
    """Admin for character specialization values."""

    autocomplete_fields = ["character"]

    list_display = [
        "character",
        "specialization",
        "value",
        "development_points",
    ]
    list_filter = ["specialization__parent_skill"]
    search_fields = ["character__db_key", "specialization__name"]
    ordering = ["character__db_key", "specialization__name"]


@admin.register(SkillPointBudget)
class SkillPointBudgetAdmin(admin.ModelAdmin):
    """Admin for skill point budget configuration."""

    list_display = [
        "path_points",
        "free_points",
        "total_points",
        "points_per_tier",
        "specialization_unlock_threshold",
    ]

    @admin.display(description="Total Points")
    def total_points(self, obj):
        return obj.total_points

    def has_add_permission(self, _request):
        # Only allow one budget row
        return not SkillPointBudget.objects.cached_exists()

    def has_delete_permission(self, _request, _obj=None):
        return False


@admin.register(TrainingAllocation)
class TrainingAllocationAdmin(admin.ModelAdmin):
    """Admin for training allocations."""

    list_display = ["character", "skill", "specialization", "mentor", "ap_amount"]
    list_filter = ["skill", "specialization"]
    raw_id_fields = ["character", "mentor"]
