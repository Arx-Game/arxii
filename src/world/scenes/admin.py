from django.contrib import admin

from world.admin_utils import OneRowPerFormSet
from world.mechanics.property_reader import forget_listed_properties
from world.scenes.exceptions import SceneHoldsLinesError
from world.scenes.models import (
    Block,
    BlockContactFlag,
    DistinctionPersonaGrant,
    FacePlaceholderConfig,
    Interaction,
    InteractionFavorite,
    InteractionReaction,
    Persona,
    PersonaDiscovery,
    ReactionEmoji,
    Scene,
    SceneCheckModifier,
    SceneParticipation,
    SceneRoundDefaultsConfig,
    SceneSummaryRevision,
)
from world.scenes.place_models import InteractionReceiver, Place, PlacePresence


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    """Staff read who blocked whom and why, to spot abuse of the block itself (ADR-6074).

    Read-only: a player makes and lifts their own blocks.
    """

    raw_id_fields = ["owner", "blocked_player", "blocker_persona", "blocked_persona"]
    list_display = [
        "created_at",
        "owner",
        "blocked_player",
        "blocked_persona",
        "reason",
        "account_level",
        "pending_removal_at",
    ]
    list_filter = ["account_level", "created_at"]
    search_fields = [
        "owner__account__username",
        "blocked_player__account__username",
        "blocked_persona__name",
        "reason",
    ]
    list_select_related = ["owner__account", "blocked_player__account", "blocked_persona"]
    ordering = ["-created_at"]

    def has_add_permission(self, request):  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None):  # noqa: ARG002
        return False

    def has_delete_permission(self, request, obj=None):  # noqa: ARG002
        return False


@admin.register(BlockContactFlag)
class BlockContactFlagAdmin(admin.ModelAdmin):
    """Staff review of blocked-player contact attempts (#1278)."""

    autocomplete_fields = [
        "blocked_account",
        "blocker_account",
        "initiator_persona",
        "scene",
        "target_persona",
    ]

    list_display = [
        "created_at",
        "blocked_account",
        "blocker_account",
        "initiator_persona",
        "target_persona",
        "resolved",
    ]
    list_filter = ["resolved", "created_at"]
    search_fields = [
        "blocked_account__username",
        "blocker_account__username",
        "initiator_persona__name",
        "target_persona__name",
    ]
    readonly_fields = ["created_at"]
    list_select_related = [
        "blocked_account",
        "blocker_account",
        "initiator_persona",
        "target_persona",
    ]


class SceneParticipationInline(admin.TabularInline):
    model = SceneParticipation
    formset = OneRowPerFormSet
    extra = 0
    readonly_fields = ["joined_at", "left_at"]


class SceneCheckModifierInline(admin.TabularInline):
    """The scene's surroundings modifiers (#4638): staff author a level and a size here.

    With both set, a surroundings modifier reads the check value table at that level and
    size; blank keeps the flat value. ``SceneCheckModifier.clean`` refuses a size above Major and a
    level or size without the other.
    """

    model = SceneCheckModifier
    formset = OneRowPerFormSet
    extra = 0
    fields = ["check_type", "modifier_value", "modifier_level", "modifier_size"]
    autocomplete_fields = ["check_type"]
    verbose_name = "Surroundings check modifier"
    verbose_name_plural = "Surroundings check modifiers"


@admin.register(Scene)
class SceneAdmin(admin.ModelAdmin):
    autocomplete_fields = ["location", "participants"]
    list_display = [
        "name",
        "location",
        "date_started",
        "is_active",
        "privacy_mode",
        "participant_count",
    ]
    list_filter = ["is_active", "privacy_mode", "date_started"]
    search_fields = ["name", "description"]
    readonly_fields = ["date_started"]
    inlines = [SceneParticipationInline, SceneCheckModifierInline]

    def participant_count(self, obj):
        return obj.participants.count()

    participant_count.short_description = "Participants"

    def get_deleted_objects(self, objs, request):
        """Say why a scene cannot go, on its delete page and for the bulk action alike.

        Both read this list, and neither deletes while ``protected`` holds anything. The rule
        is ``SceneQuerySet.holding_private_lines`` (#5741).
        """
        deleted, counts, perms_needed, protected = super().get_deleted_objects(objs, request)
        kept = Scene.objects.filter(pk__in=[scene.pk for scene in objs]).holding_private_lines()
        reasons = [f"{scene}: {SceneHoldsLinesError.user_message}" for scene in kept]
        return deleted, counts, perms_needed, [*protected, *reasons]


@admin.register(DistinctionPersonaGrant)
class DistinctionPersonaGrantAdmin(admin.ModelAdmin):
    """A card's second face (#4856, slice 6 of #4813): worn is the Officially dead door."""

    list_display = ("distinction", "worn")
    list_filter = ("worn",)
    search_fields = ("distinction__name",)
    raw_id_fields = ("distinction",)


@admin.register(Persona)
class PersonaAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character_sheet", "interactions_targeted"]
    list_display = ["name", "character_sheet", "persona_type", "created_at"]
    list_filter = ["persona_type", "created_at"]
    search_fields = ["name", "character__db_key"]
    readonly_fields = ["created_at"]

    def save_related(self, request: object, form: object, formsets: object, change: bool) -> None:
        """Save the tags, then drop the face's cached list of them (#5350)."""
        super().save_related(request, form, formsets, change)  # ty: ignore[invalid-argument-type]
        forget_listed_properties(form.instance)  # ty: ignore[unresolved-attribute]

    def save_model(self, request: object, obj: Persona, form: object, change: bool) -> None:
        """A staff-set Thumbnail also sets the text copy poses read (#4889).

        Left alone when staff edited the text copy themselves in the same save.
        """
        from evennia_extensions.models import Media  # noqa: PLC0415
        from world.scenes.face_services import delete_unused_face_copies  # noqa: PLC0415

        changed = form.changed_data  # ty: ignore[unresolved-attribute]
        # Form field names, not discriminators.
        thumbnail_changed = "thumbnail" in changed  # noqa: STRING_LITERAL
        if thumbnail_changed and "thumbnail_url" not in changed:  # noqa: STRING_LITERAL
            obj.thumbnail_url = obj.thumbnail.cloudinary_url if obj.thumbnail_id else ""
        super().save_model(request, obj, form, change)  # ty: ignore[invalid-argument-type]
        # A replaced or removed portrait deletes the player's private copy of it.
        previous_id = form.initial.get("thumbnail")  # ty: ignore[unresolved-attribute]
        if thumbnail_changed and previous_id is not None:
            delete_unused_face_copies([Media.objects.filter(pk=previous_id).first()])


class InteractionReceiverInlineForInteraction(admin.TabularInline):
    model = InteractionReceiver
    formset = OneRowPerFormSet
    extra = 0
    fk_name = "interaction"


@admin.register(Interaction)
class InteractionAdmin(admin.ModelAdmin):
    autocomplete_fields = ["persona", "place", "scene", "target_personas", "writer_account"]
    list_display = ["persona", "mode", "visibility", "scene", "place", "timestamp"]
    list_filter = ["mode", "visibility"]
    search_fields = ["content"]
    inlines = [InteractionReceiverInlineForInteraction]

    def get_readonly_fields(self, request, obj=None):
        """A line stays in a scene that is not public: the scene keeps its readers (#5741)."""
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and obj.scene is not None and not obj.scene.is_public:
            return [*fields, "scene"]
        return fields


@admin.register(InteractionFavorite)
class InteractionFavoriteAdmin(admin.ModelAdmin):
    autocomplete_fields = ["interaction", "roster_entry"]
    list_display = ["interaction", "roster_entry", "created_at"]


@admin.register(InteractionReaction)
class InteractionReactionAdmin(admin.ModelAdmin):
    autocomplete_fields = ["account", "interaction"]
    list_display = ["interaction", "account", "emoji", "created_at"]
    list_filter = ["emoji"]


@admin.register(ReactionEmoji)
class ReactionEmojiAdmin(admin.ModelAdmin):
    list_display = ["emoji", "valence", "is_active", "sort_order"]
    list_filter = ["valence", "is_active"]
    list_editable = ["valence", "is_active", "sort_order"]


@admin.register(PersonaDiscovery)
class PersonaDiscoveryAdmin(admin.ModelAdmin):
    autocomplete_fields = ["discovered_by", "linked_to", "persona"]
    list_display = ["persona", "linked_to", "discovered_by", "discovered_at"]
    list_filter = ["discovered_at"]


@admin.register(SceneSummaryRevision)
class SceneSummaryRevisionAdmin(admin.ModelAdmin):
    autocomplete_fields = ["persona", "scene"]
    list_display = ["scene", "persona", "action", "timestamp"]
    list_filter = ["action"]


@admin.register(SceneRoundDefaultsConfig)
class SceneRoundDefaultsConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton staff-tunable defaults for new scene rounds."""

    list_display = [
        "default_mode",
        "advance_quorum_pct",
        "max_actions_per_round",
        "per_target_repeat_lock",
        "anti_spam_seconds",
        "updated_at",
    ]
    list_filter = ["default_mode", "per_target_repeat_lock"]
    readonly_fields = ["updated_at"]
    raw_id_fields = ["updated_by"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not SceneRoundDefaultsConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(FacePlaceholderConfig)
class FacePlaceholderConfigAdmin(admin.ModelAdmin):
    """#4889 - the one picture a face with no portrait shows; a pk=1 singleton."""

    list_display = ["__str__", "placeholder", "updated_at", "updated_by"]
    autocomplete_fields = ["placeholder"]
    readonly_fields = ["updated_at", "updated_by"]
    fieldsets = [("Placeholder portrait", {"fields": ["placeholder", "updated_at", "updated_by"]})]
    # Shown read-only and written by save_model, never picked from a dropdown.
    large_table_widget_exempt = ["updated_by"]

    def get_form(self, request: object, obj: object = None, change: bool = False, **kwargs: object):
        """Pick the picture only: no add, change or delete of a ``Media`` row from this form."""
        form = super().get_form(request, obj, change=change, **kwargs)  # ty: ignore[invalid-argument-type]
        widget = form.base_fields["placeholder"].widget
        widget.can_add_related = False  # ty: ignore[unresolved-attribute]
        widget.can_change_related = False  # ty: ignore[unresolved-attribute]
        widget.can_delete_related = False  # ty: ignore[unresolved-attribute]
        widget.can_view_related = False  # ty: ignore[unresolved-attribute]
        return form

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not FacePlaceholderConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False

    def save_model(self, request: object, obj: FacePlaceholderConfig, form: object, change: bool):
        obj.updated_by = request.user  # ty: ignore[unresolved-attribute]
        super().save_model(request, obj, form, change)  # ty: ignore[invalid-argument-type]


class PlacePresenceInline(admin.TabularInline):
    model = PlacePresence
    formset = OneRowPerFormSet
    extra = 0


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    autocomplete_fields = ["room"]
    list_display = ["name", "room", "status", "created_at"]
    list_filter = ["status"]
    search_fields = ["name"]
    inlines = [PlacePresenceInline]


class InteractionReceiverInline(admin.TabularInline):
    model = InteractionReceiver
    extra = 0
