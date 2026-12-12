"""Draft, compare, publish or roll back without running a game action."""

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.html import format_html_join

from world.admin_utils import OneRowPerFormSet

from .engine import MeterSpec, preview
from .models import (
    MeterDefinition,
    MeterDraftEffect,
    MeterDraftRule,
    MeterPreviewFact,
    MeterRevision,
)
from .publication import copy_draft, publish


def describe(spec: MeterSpec, inputs: dict) -> str:
    try:
        result = preview(spec, **inputs)
    except (ValidationError, TypeError, ValueError) as exc:
        return str(exc)
    if not result.allowed:
        return "No matching rule"
    effects = ", ".join(result.effects) or "none"
    return f"{result.before} → {result.value} · rules {result.matched} · effects {effects}"


def describe_rows(config, inputs: dict) -> str:
    """Preview what a draft or a revision does. Never applies an effect."""
    try:
        spec = config.to_spec()
    except ValidationError as exc:
        return " ".join(exc.messages)
    return describe(spec, inputs)


class DraftRuleInline(admin.TabularInline):
    model = MeterDraftRule
    extra = 0
    show_change_link = True
    fields = ("position", "event", "role", "when", "delta", "threshold", "direction", "close")


class PreviewFactInline(admin.TabularInline):
    model = MeterPreviewFact
    formset = OneRowPerFormSet
    extra = 0


@admin.register(MeterDefinition)
class MeterAdmin(admin.ModelAdmin):
    list_display = ("key", "label", "family", "published")
    search_fields = ("key", "label")
    actions = ("publish_drafts", "copy_drafts")
    readonly_fields = ("published", "comparison")
    inlines = (DraftRuleInline, PreviewFactInline)
    fieldsets = (
        (None, {"fields": ("key", "published", "family", "label")}),
        ("Range", {"fields": ("low", "high", "start", "two_way", "lower_label", "upper_label")}),
        (
            "Timing",
            {"fields": ("duration_seconds", "duration_rounds", "tick_seconds", "tick_rounds")},
        ),
        (
            "Preview",
            {
                "description": (
                    "Choose an event and a starting value. Add the numbers the event supplies "
                    "below. Save and continue editing to compare the draft with the published "
                    "rules. Preview never applies an effect."
                ),
                "fields": (
                    "preview_event",
                    "preview_value",
                    "preview_role",
                    "preview_start",
                    "comparison",
                ),
            },
        ),
    )

    def get_readonly_fields(self, request, obj=None):
        # A published key is permanent: states and revisions are found by it.
        fixed = ("key",) if obj and obj.published_id else ()
        return (*fixed, *super().get_readonly_fields(request, obj))

    @admin.display(description="Preview without applying effects")
    def comparison(self, obj):
        inputs = obj.preview_inputs() if obj else {}
        if not inputs:
            return "Save a draft with preview inputs to compare it with the published rules."
        rows = [("Draft", describe_rows(obj, inputs))]
        if obj.published_id:
            rows.append(("Published", describe_rows(obj.published, inputs)))
        return format_html_join("", "<p><strong>{}</strong> {}</p>", rows)

    @admin.action(description="Publish selected drafts", permissions=["change"])
    def publish_drafts(self, request, queryset):
        try:
            with transaction.atomic():
                for definition in queryset:
                    publish(definition, request.user)
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), messages.ERROR)
            return
        self.message_user(
            request, "Published for new meters. Active meters keep their previous revision."
        )

    @admin.action(description="Copy to a new draft", permissions=["add"])
    def copy_drafts(self, request, queryset):
        for item in queryset:
            if not copy_draft(item, f"{item.key}-copy"):
                self.message_user(request, f"{item.key}-copy already exists.", messages.WARNING)


class DraftEffectInline(admin.TabularInline):
    model = MeterDraftEffect
    extra = 0
    raw_id_fields = ("flow",)


@admin.register(MeterDraftRule)
class DraftRuleAdmin(admin.ModelAdmin):
    """Edit one rule and its effects. Rules are listed on the meter's own page."""

    list_display = ("definition", "position", "event", "role")
    list_filter = ("definition",)
    inlines = (DraftEffectInline,)
    raw_id_fields = ("definition",)

    def has_module_permission(self, request):
        del request
        return False


@admin.register(MeterRevision)
class RevisionAdmin(admin.ModelAdmin):
    raw_id_fields = ("published_by",)
    list_display = ("definition", "id", "created_at", "published_by")
    list_filter = ("definition",)
    readonly_fields = ("summary",)
    actions = ("restore",)

    @admin.display(description="Rules")
    def summary(self, obj):
        rules = obj.spec.rules
        return format_html_join(
            "",
            "<p>{}. {} {} · when {} · delta {} · effects {}</p>",
            (
                (i + 1, r.event, r.role, r.when, r.delta, ", ".join(r.effects) or "none")
                for i, r in enumerate(rules)
            ),
        )

    def has_add_permission(self, request):
        del request
        return False

    def has_delete_permission(self, request, obj=None):
        del request, obj
        return False

    def has_change_permission(self, request, obj=None):
        del request, obj
        return False

    def has_restore_permission(self, request):
        return request.user.has_perm("arxii.change_meterdefinition")

    @admin.action(description="Restore this revision for new starts", permissions=["restore"])
    def restore(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(request, "Select a single revision.", messages.ERROR)
            return
        revision = queryset.get()
        revision.definition.published = revision
        revision.definition.save(update_fields=["published"])
        self.log_change(request, revision.definition, f"Restored revision {revision.pk}")
