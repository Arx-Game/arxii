"""
Character Creation admin configuration.
"""

from django import forms
from django.contrib import admin
from django.utils.html import format_html

from world.admin_utils import CLOSED, RARELY_CHANGED, FoldedColumnsMixin, OneRowPerFormSet
from world.character_creation.cg_copy import before_text_change
from world.character_creation.constants import OfferArrival, OfferChapter
from world.character_creation.models import (
    AppearanceSection,
    BeginningEnemyOffer,
    Beginnings,
    BeginningTradition,
    CGExplanation,
    CGPointBudget,
    CharacterDraft,
    CharacterOriginSlot,
    DistinctionOffer,
    DraftApplication,
    DraftApplicationComment,
    DraftColoring,
    DraftMarking,
    DraftStageVisit,
    DraftStrikingFeature,
    EnemyReason,
    LifeBeat,
    LifeBeatExclusion,
    OfferFirstLook,
    OriginTemplate,
    OriginTemplateSlot,
    OriginTemplateSlotChoice,
    SchoolingLine,
    StartingArea,
    TraditionStateLine,
)
from world.codex.admin import GrantReachOnSaveMixin
from world.codex.models import BeginningsCodexGrant


@admin.register(StartingArea)
class StartingAreaAdmin(admin.ModelAdmin):
    autocomplete_fields = ["default_starting_room", "crest_art"]
    list_display = [
        "name",
        "realm",
        "is_active",
        "access_level",
        "sort_order",
        "default_starting_room",
    ]
    list_filter = ["is_active", "access_level"]
    search_fields = ["name", "description"]
    ordering = ["sort_order", "name"]
    fieldsets = [
        (None, {"fields": ["realm", "name", "description", "crest_art"]}),
        (
            "Access Control",
            {"fields": ["is_active", "access_level", "sort_order"]},
        ),
        (
            "Game Integration",
            {
                "fields": ["default_starting_room"],
                "description": "Link to Evennia rooms.",
            },
        ),
    ]


class BeginningsCodexGrantInline(admin.TabularInline):
    model = BeginningsCodexGrant
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["entry"]


class BeginningTraditionInline(admin.TabularInline):
    model = BeginningTradition
    formset = OneRowPerFormSet
    extra = 1
    raw_id_fields = ["tradition"]


class BeginningEnemyOfferInline(FoldedColumnsMixin, admin.TabularInline):
    """What the Beginning itself puts in the character's way (#3621)."""

    model = BeginningEnemyOffer
    extra = 0
    raw_id_fields = ["organization"]
    autocomplete_fields = ["reason"]
    fields = [
        "organization",
        "figure_name",
        "power_tier",
        "reach_override",
        "reason",
        "why",
        "sort_order",
    ]
    folded_fields = ["reach_override"]


class BeatExclusionForBeginningInline(admin.TabularInline):
    """The library beats that list this Beginning (#4124, #4978): excluded from a beat
    offered to every beginning except these, offered by a beat offered only to these.
    Which it is shows in the beat's own "Who meets it", read-only here."""

    model = LifeBeatExclusion
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["beat"]
    fields = ["beat", "beat_offered_to", "reason"]
    readonly_fields = ["beat_offered_to"]
    verbose_name = "Life beat listing this Beginning"
    verbose_name_plural = "Life beats listing this Beginning"

    @admin.display(description="Who meets it")
    def beat_offered_to(self, obj: LifeBeatExclusion) -> str:
        """The listed beat's audience, so a staffer reads what this row does to it."""
        if obj.pk is None:
            return ""
        return str(obj.beat.get_offered_to_display())


class SuggestedLifeInline(admin.TabularInline):
    """The beginning's suggested life (#4865, slice 7 of #4813): its first-look pins, each
    with the flag that loads the card when the life first opens for this beginning. One
    starred card per one-of beat; the first by the grid's order stands."""

    model = OfferFirstLook
    formset = OneRowPerFormSet
    extra = 0
    raw_id_fields = ["offer"]
    fields = ["offer", "preselected"]
    verbose_name = "Suggested life pin"
    verbose_name_plural = "Suggested life"


@admin.register(Beginnings)
class BeginningsAdmin(GrantReachOnSaveMixin, admin.ModelAdmin):
    """Admin for Beginnings - worldbuilding paths in character creation."""

    autocomplete_fields = ["starting_room_override", "art", "prelude_mission", "starting_items"]

    list_display = [
        "name",
        "starting_area",
        "is_active",
        "grants_species_languages",
        "species_count",
        "social_rank",
        "cg_point_cost",
        "station",
        "strikes_childhood",
        "strikes_youth",
        "strikes_adulthood",
        "sort_order",
    ]
    list_filter = [
        "starting_area",
        "is_active",
        "grants_species_languages",
        "strikes_childhood",
        "strikes_youth",
        "strikes_adulthood",
    ]
    search_fields = ["name", "description", "frame", "station"]
    ordering = ["starting_area__name", "sort_order", "name"]
    filter_horizontal = ["allowed_species", "allowed_base_species", "starting_languages"]
    inlines = [
        BeginningTraditionInline,
        BeginningsCodexGrantInline,
        BeginningEnemyOfferInline,
        BeatExclusionForBeginningInline,
        SuggestedLifeInline,
    ]

    fieldsets = [
        (
            None,
            {
                "fields": [
                    "name",
                    "description",
                    "frame",
                    "station",
                    "starting_area",
                    "prelude_mission",
                ]
            },
        ),
        (
            "Access Control",
            {"fields": ["is_active"]},
        ),
        (
            "Species Selection",
            {
                # beat_mode is off the form (#5622): it has one value, and the column
                # stays for the next mode a beginning may need.
                "fields": ["allowed_species", "allowed_base_species", "cg_point_cost"],
                "description": "Select species (parent species include all subtypes)",
            },
        ),
        (
            "Title and starting gear",
            {
                "fields": ["title", "title_male", "title_female", "starting_items"],
                "description": (
                    "The title shows at once for everyone who began here, except a holder of "
                    "a landed title, whose own style comes first. Left blank, a member of a "
                    "noble family outside Arx is Lord or Lady. The items go to new characters "
                    "only."
                ),
            },
        ),
        (
            "The life it strikes out",
            {
                "fields": ["strikes_childhood", "strikes_youth", "strikes_adulthood"],
                "description": (
                    "A struck stage is absent from the life grids for this beginning (#4395); "
                    "a single beat is struck with a Life beat exclusion instead."
                ),
            },
        ),
        (
            "The Glimpse",
            {
                "fields": ["no_glimpse_memory"],
                "description": (
                    "Ticked, a character of this beginning has no memory of their Glimpse "
                    "(#5292): the Gift stage asks nothing about it, the character starts "
                    "with the card that marks no memory, and a story settles it in play."
                ),
            },
        ),
        (
            "Languages",
            {
                "fields": ["starting_languages", "grants_species_languages"],
                "description": "Languages granted; uncheck for Misbegotten",
            },
        ),
        (
            "Staff-Only",
            {
                "fields": ["social_rank"],
                "description": "Internal classification",
            },
        ),
        (
            RARELY_CHANGED,
            {"fields": ["art", "sort_order", "starting_room_override"], "classes": [CLOSED]},
        ),
    ]

    @admin.display(description="Species")
    def species_count(self, obj):
        """Show count of allowed species."""
        return obj.allowed_species.count()


class OriginTemplateSlotInline(admin.TabularInline):
    """Inline for slot prompts within an origin template (#2478)."""

    model = OriginTemplateSlot
    formset = OneRowPerFormSet
    extra = 1
    ordering = ["sort_order"]
    show_change_link = True
    # The kind is shown, not edited, here: a pick, group or person question
    # carries answers and anchors that only the Upbringing builder edits (#4037).
    fields = ["name", "kind", "prompt", "applies_to", "allows_text", "is_required", "sort_order"]
    readonly_fields = ["kind"]


@admin.register(OriginTemplate)
class OriginTemplateAdmin(admin.ModelAdmin):
    """Admin for Upbringings (#2478, #3617)."""

    list_display = [
        "name",
        "beginning",
        "cg_point_cost",
        "allows_claim_family",
        "allows_name_family",
        "allows_no_family",
        "parentage",
        "is_active",
        "sort_order",
        "builder_link",
    ]
    list_filter = ["is_active", "parentage", "beginning__starting_area"]
    search_fields = ["name", "frame_narrative", "parentage_note"]
    ordering = ["beginning", "sort_order", "name"]
    filter_horizontal = ["claimable_kinds", "family_templates"]
    inlines = [OriginTemplateSlotInline]

    @admin.display(description="Builder")
    def builder_link(self, obj: OriginTemplate) -> str:
        """Each row's way into the Upbringing builder, where question kinds,
        answers and their distinction offers are edited (#4037)."""
        from web.admin.authoring.links import builder_url  # noqa: PLC0415

        return format_html('<a href="{}">Open in builder</a>', builder_url(obj))


class OriginTemplateSlotChoiceInline(admin.TabularInline):
    model = OriginTemplateSlotChoice
    formset = OneRowPerFormSet
    extra = 1
    ordering = ["sort_order"]


@admin.register(OriginTemplateSlot)
class OriginTemplateSlotAdmin(admin.ModelAdmin):
    """Prompts get their own page so their choices can be edited inline (#3617)."""

    list_display = ["name", "template", "applies_to", "allows_text", "is_required", "sort_order"]
    list_filter = ["applies_to", "template__beginning__starting_area"]
    search_fields = ["name", "prompt"]
    inlines = [OriginTemplateSlotChoiceInline]


@admin.register(OriginTemplateSlotChoice)
class OriginTemplateSlotChoiceAdmin(admin.ModelAdmin):
    """Standalone registration so autocomplete widgets elsewhere can search it (#3675).

    Otherwise this model is only reachable through
    ``OriginTemplateSlotChoiceInline`` above - the Distinction Builder's
    ``origin_choice`` autocomplete needs a plain ``ModelAdmin`` with its own
    ``search_fields`` (Django's autocomplete view 404s without one).
    """

    list_display = ["name", "slot", "cg_point_cost", "is_active"]
    list_filter = ["is_active", "slot__template"]
    search_fields = ["name", "slot__name", "slot__template__name"]
    autocomplete_fields = ["slot"]


class BeatAnswerForm(forms.ModelForm):
    """An answer row on the beat admin (#4124): the chapter and arrival are not the
    operator's to pick, so the form fixes them before the model's own clean runs."""

    class Meta:
        model = DistinctionOffer
        fields = ["distinction", "name", "player_line", "sort_order", "is_active"]

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.instance.chapter = OfferChapter.BACKGROUNDS
        self.instance.arrives_as = OfferArrival.CHOICE


class BeatAnswerInline(admin.TabularInline):
    """A beat's answers (#4124): one ``DistinctionOffer`` per answer, every one a priced
    choice in the Backgrounds chapter. The chapter and arrival are fixed on save."""

    model = DistinctionOffer
    form = BeatAnswerForm
    fk_name = "beat"
    extra = 1
    autocomplete_fields = ["distinction"]
    fields = ["distinction", "name", "player_line", "sort_order", "is_active"]
    verbose_name = "Answer"
    verbose_name_plural = "Answers"


class BeatExclusionInline(admin.TabularInline):
    """The beat's list of Beginnings (#4124, #4978): the ones that never meet it, or, when
    the beat's "Who meets it" says "Only these", the only ones that do."""

    model = LifeBeatExclusion
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["beginning"]
    fields = ["beginning", "reason"]
    verbose_name = "Listed Beginning"
    verbose_name_plural = "Beginnings listed (read as Who meets it says)"


@admin.register(LifeBeat)
class LifeBeatAdmin(admin.ModelAdmin):
    """The Backgrounds beat library (#4124): one row per beat, authored once for every
    Beginning; its answers and its exclusions sit inline."""

    list_display = [
        "name",
        "life_stage",
        "selection",
        "picks_scale_with_age",
        "sort_order",
        "is_active",
    ]
    list_filter = ["life_stage", "selection", "is_active"]
    search_fields = ["name", "prompt"]
    ordering = ["life_stage", "sort_order", "name"]
    inlines = [BeatAnswerInline, BeatExclusionInline]
    fieldsets = [
        (None, {"fields": ["name", "life_stage", "prompt", "selection", "picks_scale_with_age"]}),
        (
            "Who meets it",
            {
                "fields": ["offered_to"],
                "description": (
                    "The Beginnings listed in the rows below are read the way this says: "
                    "every other Beginning meets the beat, or only the listed ones do."
                ),
            },
        ),
        ("Listing", {"fields": ["sort_order", "is_active"]}),
    ]

    def save_formset(self, request, form, formset, change):
        """An answer is always a Backgrounds choice opened by this beat. Its credit is set
        before this runs, as on every stock admin page (``web.admin.automatic_credit``)."""
        if formset.model is not DistinctionOffer:
            super().save_formset(request, form, formset, change)
            return
        instances = formset.save(commit=False)
        for obj in formset.deleted_objects:
            obj.delete()
        for obj in instances:
            obj.chapter = OfferChapter.BACKGROUNDS
            obj.arrives_as = OfferArrival.CHOICE
            obj.beat = form.instance
            obj.save()
        formset.save_m2m()


@admin.register(CharacterOriginSlot)
class CharacterOriginSlotAdmin(admin.ModelAdmin):
    """Read-only admin for character origin-slot answers and beat rows (#2478, #4124)."""

    list_display = [
        "sheet",
        "slot",
        "beat",
        "unknown",
        "organization",
        "figure_name",
        "choice",
        "value",
    ]
    list_filter = [
        "slot__template__beginning__starting_area",
        "slot__kind",
        "beat__life_stage",
        "unknown",
        "organization",
    ]
    search_fields = ["value", "figure_name", "organization__name", "beat__name"]
    readonly_fields = ["sheet", "slot", "beat", "value", "choice", "organization", "figure_name"]
    autocomplete_fields = ["sheet"]


class DraftMarkingInline(admin.TabularInline):
    model = DraftMarking
    extra = 0


class DraftColoringInline(admin.TabularInline):
    """The draft's customized colors (#5611): written by the page, read here.

    Read-only apart from removal, as the striking features are: the page works each
    color out from the colors the draft is allowed, and staff do not add one here.
    """

    model = DraftColoring
    formset = OneRowPerFormSet
    extra = 0
    fields = [
        "trait",
        "option",
        "color_hex",
        "shade",
        "description",
        "pattern",
        "second_option",
        "second_color_hex",
        "second_shade",
        "second_description",
    ]
    readonly_fields = fields
    max_num = 0


class DraftStrikingFeatureInline(admin.TabularInline):
    """The draft's striking features (#5283): written by the page, read here.

    Read-only apart from removal. The rows are unique per draft and feature, which an
    inline formset does not check against its parent, so staff do not add one here
    (``max_num = 0`` leaves the existing rows and offers no empty one).
    """

    model = DraftStrikingFeature
    extra = 0
    fields = ["trait", "marking", "quality"]
    readonly_fields = ["trait", "marking", "quality"]

    max_num = 0


class DraftStageVisitInline(admin.TabularInline):
    """The stages the draft has been opened on (#5199); written by the page, read here."""

    model = DraftStageVisit
    extra = 0
    # One row per draft and stage: a doubled row gets the shared formset's plain message.
    formset = OneRowPerFormSet


@admin.register(CharacterDraft)
class CharacterDraftAdmin(admin.ModelAdmin):
    autocomplete_fields = ["account"]
    inlines = [
        DraftMarkingInline,
        DraftStrikingFeatureInline,
        DraftColoringInline,
        DraftStageVisitInline,
    ]
    list_display = [
        "__str__",
        "account",
        "current_stage",
        "selected_area",
        "selected_beginnings",
        "selected_species",
        "created_at",
        "updated_at",
    ]
    list_filter = ["current_stage", "selected_area", "selected_beginnings", "selected_species"]
    search_fields = ["account__username", "draft_data"]
    readonly_fields = ["created_at", "updated_at"]
    ordering = ["-updated_at"]
    fieldsets = [
        (None, {"fields": ["account", "current_stage"]}),
        (
            "Stage 1: Origin",
            {"fields": ["selected_area"]},
        ),
        (
            "Stage 2: Heritage",
            {
                "fields": [
                    "selected_beginnings",
                    "selected_species",
                    "selected_gender",
                    "age",
                ],
            },
        ),
        (
            "Stage 3: Lineage",
            {"fields": ["family"]},
        ),
        (
            "Path & Tradition",
            {"fields": ["selected_path", "selected_tradition"]},
        ),
        (
            "Appearance",
            {"fields": ["height_band", "height_inches", "build"]},
        ),
        (
            "Draft Data (JSON)",
            {
                "fields": ["draft_data"],
                "classes": ["collapse"],
            },
        ),
        (
            "Timestamps",
            {"fields": ["created_at", "updated_at"]},
        ),
    ]


class DraftApplicationCommentInline(admin.TabularInline):
    model = DraftApplicationComment
    extra = 0
    readonly_fields = ["author", "text", "comment_type", "created_at"]


@admin.register(DraftApplication)
class DraftApplicationAdmin(admin.ModelAdmin):
    autocomplete_fields = ["player_account", "reviewer"]
    list_display = ["__str__", "status", "submitted_at", "reviewer", "reviewed_at", "expires_at"]
    list_filter = ["status"]
    search_fields = ["draft__account__username", "draft__draft_data"]
    readonly_fields = ["submitted_at"]
    inlines = [DraftApplicationCommentInline]


#: The one prose field of a ``CGExplanation`` row.
_COPY_TEXT_FIELD = "text"


@admin.register(CGExplanation)
class CGExplanationAdmin(admin.ModelAdmin):
    list_display = ["key", "truncated_text", "help_text"]
    list_editable = ["help_text"]
    search_fields = ["key", "text", "help_text"]
    ordering = ["key"]

    def save_model(self, request, obj, form, change):
        """Record that this operator replaced the text (#5346).

        ``CGExplanation.save`` keeps the replaced text and a reworded heading's help entry
        whoever saves; this names the account on the kept version. A rename onto another
        entry's words is refused by the model's ``clean`` before this runs.
        """
        if _COPY_TEXT_FIELD in form.changed_data:
            old = form.initial.get(_COPY_TEXT_FIELD, "") if change else ""
            before_text_change(obj, old, obj.text, request.user)
        super().save_model(request, obj, form, change)

    @admin.display(description="Text")
    def truncated_text(self, obj):
        truncate_at = 80
        if len(obj.text) > truncate_at:
            return obj.text[:truncate_at] + "..."
        return obj.text


@admin.register(EnemyReason)
class EnemyReasonAdmin(admin.ModelAdmin):
    """The shared list of why an enemy wants the character to fail (#3709).

    A plain change list: written once for the whole game, filtered by ``fits`` on the
    leaf, pinned per Beginning enemy offer, and the enemy chapter's opener on the
    Distinction Builder (its ``enemy_reason`` autocomplete needs ``search_fields``).
    """

    list_display = ["name", "player_line", "fits", "offers", "sort_order", "is_active"]
    list_filter = ["fits", "is_active"]
    search_fields = ["name", "player_line"]
    fieldsets = [
        (None, {"fields": ("name", "player_line", "fits", "sort_order", "is_active")}),
    ]

    @admin.display(description="Offers")
    def offers(self, obj: EnemyReason) -> int:
        return obj.distinction_offers.count()


@admin.register(AppearanceSection)
class AppearanceSectionAdmin(admin.ModelAdmin):
    """The headings the Appearance chapter groups its offers under (#3709)."""

    list_display = ["name", "player_line", "sort_order"]
    search_fields = ["name"]
    fieldsets = [
        (None, {"fields": ("name", "player_line", "sort_order")}),
    ]


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


@admin.register(CGPointBudget)
class CGPointBudgetAdmin(admin.ModelAdmin):
    """#3831 - the CG point budget configuration (staff-tunable, no code change)."""

    list_display = ["name", "starting_points", "xp_conversion_rate", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]


@admin.register(OfferFirstLook)
class OfferFirstLookAdmin(admin.ModelAdmin):
    """#3831 - one Beginning pinning one offer line into its chapter's first look."""

    list_display = ["beginning", "offer", "preselected"]
    list_filter = ["preselected"]
    list_select_related = ["beginning"]
    raw_id_fields = ["offer"]
    autocomplete_fields = ["beginning"]
    search_fields = ["beginning__name"]


@admin.register(TraditionStateLine)
class TraditionStateLineAdmin(admin.ModelAdmin):
    """#3831 - the standard words + drawback for one tradition state (#3675).

    Normally authored on the Tradition Slate admin page
    (``web/admin/tradition_slate/``); this standalone page is the fallback
    editor for a one-off correction.
    """

    list_display = ["state", "entry_line", "carries"]
    list_select_related = ["carries"]
    autocomplete_fields = ["carries"]
    search_fields = ["entry_line"]


@admin.register(SchoolingLine)
class SchoolingLineAdmin(admin.ModelAdmin):
    """#3831 - one line of the standard schooling set under a living tradition (#3675).

    Normally authored on the Tradition Slate admin page
    (``web/admin/tradition_slate/``); this standalone page is the fallback
    editor for a one-off correction.
    """

    list_display = ["rank", "name", "player_line", "grants"]
    list_select_related = ["grants"]
    autocomplete_fields = ["grants"]
    search_fields = ["name", "player_line"]
