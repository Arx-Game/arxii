"""
Django admin interface for the distinctions system.

Provides administrative interfaces for managing distinction definitions,
effects, and character distinction grants.
"""

from django.contrib import admin, messages

from world.admin_utils import (
    CLOSED,
    RARELY_CHANGED,
    ClosedWhileEmptyMixin,
    FoldedColumnsMixin,
    OneRowPerFormSet,
)
from world.codex.admin import GrantReachOnSaveMixin
from world.codex.models import DistinctionCodexGrant
from world.distinctions.models import (
    CharacterDistinction,
    CharacterDistinctionOther,
    Distinction,
    DistinctionCategory,
    DistinctionCrashoutCondition,
    DistinctionEffect,
    DistinctionEffectRankSize,
    DistinctionTag,
    SheetUpdateRequest,
    SocialFatiguePresenceRule,
)
from world.distinctions.types import OtherStatus


@admin.register(DistinctionCategory)
class DistinctionCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "display_order", "distinction_count"]
    list_editable = ["display_order"]
    search_fields = ["name", "slug", "description"]
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["display_order", "name"]

    @admin.display(description="Distinctions")
    def distinction_count(self, obj):
        return obj.distinctions.count()


@admin.register(DistinctionTag)
class DistinctionTagAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ("name",)}


class DistinctionEffectInline(FoldedColumnsMixin, admin.TabularInline):
    model = DistinctionEffect
    formset = OneRowPerFormSet
    extra = 1
    fields = [
        "target",
        "value_per_rank",
        "scaling_values",
        "modifier_size",
        "amount_input",
        "amount_per",
        "amount_cap",
        "amount_check_type",
        "amount_thread_trait",
        "amount_thread_facet",
        "description",
    ]
    # The size that grows with level and the worked-out amount: few effects use them, so
    # their columns sit behind the table's "more columns" button (#5622).
    folded_fields = [
        "modifier_size",
        "amount_input",
        "amount_per",
        "amount_cap",
        "amount_check_type",
        "amount_thread_trait",
        "amount_thread_facet",
    ]
    autocomplete_fields = ["target"]


class DistinctionCodexGrantInline(admin.TabularInline):
    model = DistinctionCodexGrant
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["entry"]


class DistinctionCrashoutConditionInline(ClosedWhileEmptyMixin, admin.TabularInline):
    """The conditions this card builds on its holder on a crashout (#5381): a failed roll
    the player said was about a goal, a like or a struggle."""

    model = DistinctionCrashoutCondition
    formset = OneRowPerFormSet
    extra = 0
    fields = ["condition", "amount", "needs_goal_tag"]
    autocomplete_fields = ["condition"]


class SocialFatiguePresenceRuleInline(ClosedWhileEmptyMixin, admin.TabularInline):
    """How this card changes what social fatigue costs its holder, by who else is present
    (#5381). At most one row for a card; every number is a signed percent on the cost."""

    model = SocialFatiguePresenceRule
    extra = 0
    fields = ["percent_alone", "percent_per_other", "least_percent", "most_percent"]


@admin.register(Distinction)
class DistinctionAdmin(GrantReachOnSaveMixin, admin.ModelAdmin):
    list_display = [
        "name",
        "slug",
        "category",
        "cost_per_rank",
        "max_rank",
        "has_variants",
        "is_active",
    ]
    list_filter = ["category", "is_active"]
    search_fields = ["name", "slug", "description"]
    prepopulated_fields = {"slug": ("name",)}
    autocomplete_fields = ["category", "parent_distinction", "granted_condition"]
    filter_horizontal = ["tags", "mutually_exclusive_with"]
    inlines = [
        DistinctionEffectInline,
        DistinctionCodexGrantInline,
        DistinctionCrashoutConditionInline,
        SocialFatiguePresenceRuleInline,
    ]
    readonly_fields = ["get_resonance_grants"]
    actions = ["offer_in_personality_grid"]

    def save_related(self, request, form, formsets, change) -> None:
        """Save the tags, then drop the row's cached list of them (#5557)."""
        super().save_related(request, form, formsets, change)
        form.instance.drop_cached_tags()

    fieldsets = (
        (None, {"fields": ("name", "description", "category")}),
        (
            "Cost & Ranks",
            {"fields": ("cost_per_rank", "max_rank")},
        ),
        (
            "Variant Configuration",
            {
                "fields": ("parent_distinction", "allow_other"),
                "classes": ("collapse",),
            },
        ),
        ("Tags", {"fields": ("tags",)}),
        (
            "Mutual Exclusions",
            {
                "fields": ("mutually_exclusive_with",),
                "classes": ("collapse",),
            },
        ),
        (
            "Automatic Distinctions",
            {
                "fields": ("is_automatic", "requires_slot_filled"),
                "classes": ("collapse",),
            },
        ),
        ("Status", {"fields": ("is_active",)}),
        (
            "Condition given",
            {
                "fields": ("granted_condition",),
                "description": (
                    "A condition the character has from the moment they gain this card "
                    "(#5381). It is applied once and stays when the card is removed."
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Final Touches",
            {
                "fields": ("final_touches_prompt",),
                "description": (
                    "The optional question this card asks at Final Touches (#4846); the "
                    "lines a card unlocks there are offers on the Distinction Builder."
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Resonance Wiring",
            {
                "fields": ("get_resonance_grants",),
                "description": (
                    "Authored in world.magic (ADR-0010: the general Resonance primitive "
                    "must not import back into distinctions), so this app can't see it "
                    "without an explicit summary."
                ),
                "classes": ("collapse",),
            },
        ),
        # Filled in from the name as it is typed, so nobody types it (#5622).
        (RARELY_CHANGED, {"fields": ("slug",), "classes": (CLOSED,)}),
    )

    @admin.display(boolean=True, description="Has Variants")
    def has_variants(self, obj):
        return obj.is_variant_parent

    def get_actions(self, request):
        """The personality grid action writes offer lines, as the Distinction Builder and
        the paste do, so it is theirs alone: superusers (#5255)."""
        actions = super().get_actions(request)
        if not request.user.is_superuser:
            actions.pop("offer_in_personality_grid", None)
        return actions

    @admin.action(description="Offer in the personality grid")
    def offer_in_personality_grid(self, request, queryset):
        """Place the selected cards in the personality grid of Final Touches (#5381; the
        Identity stage's action of #5255, repointed when the cards moved).

        The personality chapter takes no opener, so there is nothing to ask per card: this
        is the many-at-once form of adding a Personality row on the Distinction Builder.
        A card already placed there is left as it is. The lines are credited to the
        operator, who is linked to a contributor on the spot when they have none, as
        the table paste does.
        """
        # Imported here: web.admin loads this app's models and admins at import.
        from web.admin.authoring.offers import offer_in_personality_grid  # noqa: PLC0415
        from web.admin.paste_common import paste_contributor  # noqa: PLC0415

        if not request.user.is_superuser:
            self.message_user(request, "Only a superuser places cards.", messages.ERROR)
            return
        try:
            contributor = paste_contributor(request.user)
        except ValueError as refusal:
            self.message_user(request, str(refusal), messages.ERROR)
            return
        result = offer_in_personality_grid(queryset.order_by("name"), contributor, request.user.pk)

        def names(cards):
            return ", ".join(card.name for card in cards)

        if result.created:
            placed = names(offer.distinction for offer in result.created)
            self.message_user(
                request, f"Now offered in the personality grid: {placed}.", messages.SUCCESS
            )
        if result.already:
            self.message_user(
                request,
                f"Already offered in the personality grid: {names(result.already)}.",
                messages.WARNING,
            )
        if result.switched_off:
            self.message_user(
                request,
                f"In the personality grid and switched off: {names(result.switched_off)}.",
                messages.WARNING,
            )
        if result.inactive:
            self.message_user(
                request, f"Not active, so not placed: {names(result.inactive)}.", messages.WARNING
            )
        if result.glimpse:
            self.message_user(
                request,
                f"Given by the Glimpse, so not placed: {names(result.glimpse)}.",
                messages.WARNING,
            )

    @admin.display(description="Resonance grants/thresholds")
    def get_resonance_grants(self, obj: Distinction) -> str:
        if not obj.pk:
            return "-"
        grants = ", ".join(
            f"{g.resonance.name} (+{g.flat_amount_per_rank}/rank)"
            for g in obj.resonance_grants.select_related("resonance")
        )
        thresholds = ", ".join(
            f"{t.resonance.name} @rank{t.rank}"
            for t in obj.resonance_rank_thresholds.select_related("resonance")
        )
        parts = []
        if grants:
            parts.append(f"Grants: {grants}")
        if thresholds:
            parts.append(f"Rank thresholds: {thresholds}")
        return "; ".join(parts) or "None"


class DistinctionEffectRankSizeInline(admin.TabularInline):
    """The size a sized effect has from each rank up (#4660).

    Lives on the standalone effect page: the effect is itself an inline on the
    distinction page, and Django admin cannot nest inlines.
    """

    model = DistinctionEffectRankSize
    formset = OneRowPerFormSet
    extra = 1
    fields = ["rank", "size"]


@admin.register(DistinctionEffect)
class DistinctionEffectAdmin(admin.ModelAdmin):
    inlines = [DistinctionEffectRankSizeInline]
    list_display = ["distinction", "target", "category", "value_per_rank", "modifier_size"]
    list_filter = ["target__category"]
    search_fields = ["distinction__name", "target__name", "description"]
    autocomplete_fields = ["distinction", "target"]
    list_select_related = ["distinction", "target", "target__category"]

    @admin.display(description="Category")
    def category(self, obj):
        return obj.target.category.name


@admin.register(CharacterDistinction)
class CharacterDistinctionAdmin(admin.ModelAdmin):
    list_display = [
        "character",
        "distinction",
        "rank",
        "origin",
        "is_temporary",
        "created_at",
    ]
    list_filter = ["origin", "is_temporary", "distinction__category"]
    list_select_related = ["character", "distinction", "distinction__category"]
    search_fields = ["character__character__db_key", "distinction__name"]
    autocomplete_fields = ["character", "distinction"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(CharacterDistinctionOther)
class CharacterDistinctionOtherAdmin(admin.ModelAdmin):
    list_display = [
        "character",
        "parent_distinction",
        "freeform_text",
        "status",
        "created_at",
    ]
    list_filter = ["status", "parent_distinction"]
    search_fields = ["character__character__db_key", "freeform_text"]
    autocomplete_fields = ["character", "parent_distinction", "staff_mapped_distinction"]
    readonly_fields = ["created_at"]
    actions = ["mark_approved"]

    @admin.action(description="Mark selected entries as approved")
    def mark_approved(self, request, queryset):
        updated = queryset.update_with_reason(
            reason="issue #3817: intentional atomic write",
            status=OtherStatus.APPROVED,
        )
        self.message_user(request, f"{updated} entries marked as approved.")


@admin.register(SheetUpdateRequest)
class SheetUpdateRequestAdmin(admin.ModelAdmin):
    list_display = ("character_sheet", "request_type", "status", "xp_cost", "created_at")
    list_filter = ("request_type", "status")
    readonly_fields = ("created_at", "reviewed_at")
    raw_id_fields = (
        "character_sheet",
        "target_distinction",
        "target_character_distinction",
        "reviewed_by",
        "submitted_by",
    )
