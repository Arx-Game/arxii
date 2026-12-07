"""Django admin configuration for achievements system."""

from django.contrib import admin

from world.achievements.models import (
    Achievement,
    AchievementReward,
    AchievementStatRequirement,
    CharacterAchievement,
    ConditionStatRule,
    Discovery,
    RewardDefinition,
    StatDefinition,
    StatTracker,
)
from world.admin_utils import OneRowPerFormSet


class AchievementStatRequirementInline(admin.TabularInline):
    """Inline admin for achievement requirements."""

    model = AchievementStatRequirement
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["stat"]


class AchievementRewardInline(admin.TabularInline):
    """Inline admin for achievement rewards."""

    model = AchievementReward
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["reward"]


@admin.register(RewardDefinition)
class RewardDefinitionAdmin(admin.ModelAdmin):
    """Admin for RewardDefinition model."""

    list_display = ["key", "name", "reward_type"]
    list_filter = ["reward_type"]
    search_fields = ["key", "name"]


@admin.register(StatDefinition)
class StatDefinitionAdmin(admin.ModelAdmin):
    """Admin for StatDefinition model."""

    list_display = ["key", "name", "description"]
    search_fields = ["key", "name"]


@admin.register(Achievement)
class AchievementAdmin(admin.ModelAdmin):
    """Admin for Achievement model."""

    list_display = ["name", "notification_level", "hidden", "is_active", "prerequisite"]
    list_filter = ["notification_level", "hidden", "is_active"]
    search_fields = ["name", "description"]
    prepopulated_fields = {"slug": ("name",)}
    inlines = [AchievementStatRequirementInline, AchievementRewardInline]


@admin.register(StatTracker)
class StatTrackerAdmin(admin.ModelAdmin):
    """Admin for StatTracker model."""

    list_display = ["character_sheet", "stat", "value", "updated_at"]
    list_filter = ["stat"]
    search_fields = ["stat__key", "stat__name"]
    raw_id_fields = ["character_sheet"]


@admin.register(CharacterAchievement)
class CharacterAchievementAdmin(admin.ModelAdmin):
    """Admin for CharacterAchievement model."""

    list_display = [
        "character_sheet",
        "achievement",
        "earned_at",
        "earned_by_tenure",
        "is_discoverer",
    ]
    list_filter = ["achievement"]
    raw_id_fields = ["character_sheet"]
    autocomplete_fields = ["earned_by_tenure"]

    @admin.display(boolean=True)
    def is_discoverer(self, obj: CharacterAchievement) -> bool:
        """Return True if the character's earning tenure was a discoverer (#3055)."""
        return obj.is_discoverer()


@admin.register(Discovery)
class DiscoveryAdmin(admin.ModelAdmin):
    """Admin for Discovery model."""

    list_display = ["achievement", "discovered_by_tenure", "discovered_at", "discoverer_count"]
    autocomplete_fields = ["discovered_by_tenure", "shared_with_tenures", "discoverer_faces"]

    def discoverer_count(self, obj: Discovery) -> int:
        """Return the number of discoverers (primary + shared) for this achievement."""
        return 1 + obj.shared_with_tenures.count()


@admin.register(ConditionStatRule)
class ConditionStatRuleAdmin(admin.ModelAdmin):
    """Admin for ConditionStatRule bridge model."""

    list_display = ["stat", "condition", "event_type", "increment_amount"]
    list_filter = ["event_type"]
    raw_id_fields = ["stat", "condition"]
