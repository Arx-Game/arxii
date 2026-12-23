"""
Django admin interface for the traits system.

Provides administrative interfaces for managing trait definitions,
character values, and check resolution configuration.
"""

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models import F, Q, QuerySet, Sum
from django.http import HttpRequest

from world.admin_utils import OneRowPerFormSet, describe_reverse_relations
from world.checks.constants import SUCCESS_TIER_MIN_LEVEL
from world.skills.admin_shared import name_before_save, update_skill_target
from world.skills.models import Skill
from world.traits.models import (
    CharacterTraitValue,
    CheckOutcome,
    CheckRank,
    PointConversionRange,
    ResultChart,
    ResultChartOutcome,
    Trait,
    TraitRankDescription,
    TraitType,
)


class TraitRankDescriptionInline(admin.TabularInline):
    model = TraitRankDescription
    formset = OneRowPerFormSet
    extra = 1
    fields = ["value", "label", "description"]
    ordering = ["value"]


SKILL_IN_USE_RETYPED_MESSAGE = (
    "This skill is still used by {uses}, so it must stay a Skill. Repoint or remove those first."
)


def skill_uses(trait: Trait) -> list[str]:
    """What still points at ``trait`` as a ``Skill`` (any FK to the proxy), by name."""
    return [
        str(rel.related_model._meta.verbose_name_plural)  # noqa: SLF001 - model options
        for rel in Skill._meta.related_objects  # noqa: SLF001 - model options
        if rel.field.remote_field.model is Skill
        and rel.related_model._base_manager.filter(**{rel.field.name: trait.pk}).exists()  # noqa: SLF001
    ]


class TraitAdminForm(forms.ModelForm):
    """Refuses retyping a skill something still points at as a Skill (#5008).

    No ``Meta``: ``TraitAdmin`` builds the form for ``Trait`` with its own fields.
    """

    def clean(self) -> dict:
        cleaned = super().clean()
        if (
            self.initial.get("trait_type") == TraitType.SKILL
            and cleaned.get("trait_type") != TraitType.SKILL
            and (uses := skill_uses(self.instance))
        ):
            raise ValidationError(SKILL_IN_USE_RETYPED_MESSAGE.format(uses=", ".join(uses)))
        return cleaned


@admin.register(Trait)
class TraitAdmin(admin.ModelAdmin):
    """Every trait. Skills are authored on the Skill page, a proxy of this (#5008)."""

    form = TraitAdminForm
    list_display = ["name", "trait_type", "category", "is_public"]
    list_filter = ["trait_type", "category", "is_public"]
    search_fields = ["name", "description"]
    ordering = ["trait_type", "category", "name"]
    inlines = [TraitRankDescriptionInline]
    readonly_fields = ["get_connections"]

    def save_model(self, request, obj, form, change):
        """Save; a skill-type trait gets the modifier target its bonuses land on (#4820)."""
        super().save_model(request, obj, form, change)
        if obj.trait_type == TraitType.SKILL:
            update_skill_target(request, obj, old_name=name_before_save(form))

    @admin.display(description="Connections")
    def get_connections(self, obj):
        return describe_reverse_relations(obj, exclude=frozenset({"rank_descriptions"}))


@admin.register(CharacterTraitValue)
class CharacterTraitValueAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character"]
    list_display = ["character", "trait", "value"]
    list_filter = ["trait__trait_type", "trait__category"]
    search_fields = ["character__db_key", "trait__name"]
    ordering = ["character", "trait"]


@admin.register(PointConversionRange)
class PointConversionRangeAdmin(admin.ModelAdmin):
    list_display = ["trait_type", "min_value", "max_value", "points_per_level"]
    list_filter = ["trait_type"]
    ordering = ["trait_type", "min_value"]


@admin.register(CheckRank)
class CheckRankAdmin(admin.ModelAdmin):
    list_display = ["rank", "name"]
    ordering = ["rank"]


@admin.register(CheckOutcome)
class CheckOutcomeAdmin(admin.ModelAdmin):
    list_display = ["name", "success_level", "description"]
    list_filter = ["success_level"]
    search_fields = ["name", "description"]
    ordering = ["success_level", "name"]


class ResultChartOutcomeInline(admin.TabularInline):
    model = ResultChartOutcome
    formset = OneRowPerFormSet
    extra = 1
    ordering = ["min_roll"]


@admin.register(ResultChart)
class ResultChartAdmin(admin.ModelAdmin):
    """The name of each chart is the difficulty word players read, so it is edited in the list."""

    list_display = ["rank_difference", "name", "success_or_better"]
    list_display_links = ["rank_difference"]
    list_editable = ["name"]
    ordering = ["rank_difference"]
    inlines = [ResultChartOutcomeInline]

    def get_queryset(self, request: HttpRequest) -> QuerySet[ResultChart]:
        """Adds each chart's band weights, so the list reads them in the one query."""
        weight = F("outcomes__max_roll") - F("outcomes__min_roll") + 1
        return (
            super()
            .get_queryset(request)
            .annotate(
                total_weight=Sum(weight),
                success_weight=Sum(
                    weight, filter=Q(outcomes__outcome__success_level__gte=SUCCESS_TIER_MIN_LEVEL)
                ),
            )
        )

    @admin.display(description="Success or better", ordering="success_weight")
    def success_or_better(self, obj: ResultChart) -> str:
        """The share of the chart's weight that falls on Success or a better result."""
        total = obj.total_weight or 0
        success = obj.success_weight or 0
        share = round(100 * success / total) if total else 0
        return f"{share}%"

    def delete_queryset(self, request, queryset):
        """The list action's queryset delete calls no model ``delete()``: drop the cache."""
        super().delete_queryset(request, queryset)
        ResultChart.clear_cache()
