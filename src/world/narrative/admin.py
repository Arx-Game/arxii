from django.contrib import admin

from world.admin_utils import OneRowPerFormSet
from world.narrative.models import (
    AmbientEmit,
    AmbientEmoteCondition,
    AmbientEmoteLine,
    AmbientStirLine,
    Gemit,
    NarrativeMessage,
    NarrativeMessageDelivery,
    UserStoryMute,
)


class NarrativeMessageDeliveryInline(admin.TabularInline):
    model = NarrativeMessageDelivery
    formset = OneRowPerFormSet
    extra = 0
    raw_id_fields = ("recipient_character_sheet",)
    readonly_fields = ("delivered_at", "acknowledged_at")


@admin.register(NarrativeMessage)
class NarrativeMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "category", "sender_account", "related_story", "sent_at")
    list_filter = ("category",)
    search_fields = ("body", "ooc_note")
    readonly_fields = ("sent_at",)
    raw_id_fields = (
        "sender_account",
        "related_story",
        "related_beat_completion",
        "related_episode_resolution",
    )
    inlines = [NarrativeMessageDeliveryInline]


@admin.register(NarrativeMessageDelivery)
class NarrativeMessageDeliveryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "message",
        "recipient_character_sheet",
        "delivered_at",
        "acknowledged_at",
    )
    list_filter = ("delivered_at", "acknowledged_at")
    raw_id_fields = ("message", "recipient_character_sheet")
    readonly_fields = ("delivered_at", "acknowledged_at")


@admin.register(Gemit)
class GemitAdmin(admin.ModelAdmin):
    list_display = ("id", "sender_account", "related_era", "related_story", "sent_at")
    search_fields = ("body",)
    readonly_fields = ("sent_at",)
    raw_id_fields = ("sender_account", "related_era", "related_story")


@admin.register(UserStoryMute)
class UserStoryMuteAdmin(admin.ModelAdmin):
    list_display = ("id", "account", "story", "muted_at")
    raw_id_fields = ("account", "story")
    readonly_fields = ("muted_at",)


@admin.register(AmbientStirLine)
class AmbientStirLineAdmin(admin.ModelAdmin):
    """Staff-authored source-ambiguous room-stir pool (#885)."""

    list_display = ("__str__", "weight", "is_active")
    list_filter = ("is_active",)
    search_fields = ("body",)


class AmbientEmoteConditionInline(admin.TabularInline):
    model = AmbientEmoteCondition
    extra = 0


@admin.register(AmbientEmoteLine)
class AmbientEmoteLineAdmin(admin.ModelAdmin):
    """#2471 v2 — authored room/area-entry reactions (plain atmosphere + conditional).

    A line can also belong to a Mage Scar (#5422). Saving or deleting a line rebuilds the
    derived triggers of its room, area or scar.
    """

    # rooms and scars are searched, never scrolled
    autocomplete_fields = ["room_profile", "scar"]

    list_display = ("__str__", "weight", "fire_chance", "cooldown_minutes", "is_active")
    list_filter = ("parent_type", "is_active")
    search_fields = ("bystander_body", "arriver_body", "scar__condition_template__name")
    raw_id_fields = ["area"]
    inlines = [AmbientEmoteConditionInline]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        _resync_parents([form.instance], form.initial)

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        _resync_parents([obj], {})

    def delete_queryset(self, request, queryset):
        lines = list(queryset)
        super().delete_queryset(request, queryset)
        _resync_parents(lines, {})


def _resync_parents(lines: list[AmbientEmoteLine], initial: dict) -> None:
    """Rebuild the derived triggers of every parent these lines had, after a write.

    An entry line delivers only through triggers derived from its parent's lines, so an
    admin edit is invisible until they are rebuilt (#3477; a scar's, #5422). ``initial`` holds
    the parent a changed line had before the edit, which is rebuilt too.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.areas.models import Area  # noqa: PLC0415
    from world.magic.models import MagicalAlterationTemplate  # noqa: PLC0415
    from world.narrative.ambient_triggers import (  # noqa: PLC0415
        resync_area_ambient_triggers,
        resync_room_ambient_triggers,
        resync_scar_line_triggers,
    )

    room_ids = {line.room_profile_id for line in lines} | {initial.get("room_profile")}
    area_ids = {line.area_id for line in lines} | {initial.get("area")}
    scar_ids = {line.scar_id for line in lines} | {initial.get("scar")}
    for profile in RoomProfile.objects.filter(pk__in=room_ids - {None}).select_related(
        "area", "objectdb"
    ):
        resync_room_ambient_triggers(profile)
    for area in Area.objects.filter(pk__in=area_ids - {None}):
        resync_area_ambient_triggers(area)
    for scar in MagicalAlterationTemplate.objects.filter(pk__in=scar_ids - {None}).select_related(
        "condition_template"
    ):
        resync_scar_line_triggers(scar)


@admin.register(AmbientEmit)
class AmbientEmitAdmin(admin.ModelAdmin):
    """#2988 linger lines / risk telegraphs — admin parity for the #3269 builder verbs."""

    autocomplete_fields = ["room_profile"]  # rooms are searched, never scrolled

    list_display = ("key", "gate_stat_key", "gate_min", "gate_max", "weight", "written_by")
    list_filter = ("gate_stat_key",)
    search_fields = ("key", "text")
    raw_id_fields = ["area", "written_by", "reviewed_by"]
