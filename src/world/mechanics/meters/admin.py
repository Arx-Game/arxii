"""Draft, compare, publish or roll back without running a game action."""

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.html import format_html_join

from .engine import MeterSpec, preview
from .models import MeterDefinition, MeterRevision
from .publication import publish


def describe(data, inputs):
    try:
        spec = MeterSpec.load(data)
        result = preview(spec, **inputs)
    except (ValidationError, TypeError, ValueError) as exc:
        return str(exc)
    if not result.allowed:
        return "No matching rule"
    effects = ", ".join(result.effects) or "none"
    return f"{result.before} → {result.value} · rules {result.matched} · effects {effects}"


@admin.register(MeterDefinition)
class MeterAdmin(admin.ModelAdmin):
    list_display = ("key", "published")
    search_fields = ("key",)
    actions = ("publish_drafts", "copy_drafts")
    readonly_fields = ("published", "comparison")
    fields = ("key", "published", "draft", "preview_inputs", "comparison")
    save_as = True

    class Media:
        js = ("admin/js/challenge_meter.js",)

    @admin.display(description="Preview without applying effects")
    def comparison(self, obj):
        if not obj or not obj.preview_inputs:
            return "Save a draft with preview inputs to compare it with the published rules."
        rows = [("Draft", describe(obj.draft, obj.preview_inputs))]
        if obj.published_id:
            rows.append(("Published", describe(obj.published.config, obj.preview_inputs)))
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
            key = f"{item.key}-copy"
            _, created = MeterDefinition.objects.get_or_create(
                key=key,
                defaults={
                    "draft": {**item.draft, "key": key},
                    "preview_inputs": item.preview_inputs,
                },
            )
            if not created:
                self.message_user(request, f"{key} already exists.", messages.WARNING)


@admin.register(MeterRevision)
class RevisionAdmin(admin.ModelAdmin):
    raw_id_fields = ("published_by",)
    list_display = ("definition", "id", "created_at", "published_by")
    list_filter = ("definition",)
    actions = ("restore",)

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
