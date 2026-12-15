from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from world.admin_utils import OneRowPerFormSet, describe_reverse_relations
from world.conditions.constants import BREAK_FREE_WORDS, ControlLossFiresOn
from world.conditions.control_loss_bands import (
    validate_compulsion_bands,
    validate_control_loss_bands,
)
from world.conditions.inspection import (
    condition_template_prefetches,
    inspect_condition_template,
)
from world.conditions.line_filler import persona_line_problem
from world.conditions.models import (
    ApplicationResistAward,
    BreakFreeOutcomeAward,
    BreathHoldConfig,
    BreathHoldDurationAward,
    CapabilityType,
    Compulsion,
    CompulsionForbiddenAction,
    CompulsionResistBand,
    ConditionCapabilityEffect,
    ConditionCategory,
    ConditionCheckModifier,
    ConditionConditionInteraction,
    ConditionDamageDealtModifier,
    ConditionDamageInteraction,
    ConditionDamageOverTime,
    ConditionInstance,
    ConditionInstanceDetection,
    ConditionModifierEffect,
    ConditionResistanceModifier,
    ConditionResonanceEffect,
    ConditionStage,
    ConditionStageOnEntry,
    ConditionStruggleBand,
    ConditionTemplate,
    ControlLossBand,
    ControlLossTrigger,
    DamageType,
    HazardResponseState,
    RallyOutcomeAward,
    SettleConfig,
    TreatmentTemplate,
)
from world.contributors.admin import CREDIT_FIELDSET
from world.mechanics.property_reader import forget_listed_properties

# =============================================================================
# Lookup Table Admins
# =============================================================================


@admin.register(ConditionCategory)
class ConditionCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "is_negative", "self_shakeable", "revealed_by", "display_order"]
    list_editable = ["display_order"]
    search_fields = ["name"]
    # The sight that finds a hidden condition of this category (#5423).
    autocomplete_fields = ["revealed_by"]


@admin.register(CapabilityType)
class CapabilityTypeAdmin(admin.ModelAdmin):
    """Consumed by ``battles``, ``checks``, ``combat``, ``covenants``, ``magic``,
    ``military``, ``missions``, ``mechanics`` and ``conditions`` itself — see
    ``get_connections`` (#3679)."""

    list_display = ["name", "innate_level_tenths"]
    search_fields = ["name"]
    readonly_fields = ["get_connections"]
    exclude = ["innate_baseline"]

    @admin.display(description="Connections")
    def get_connections(self, obj):
        return describe_reverse_relations(obj)


@admin.register(DamageType)
class DamageTypeAdmin(admin.ModelAdmin):
    list_display = ["name", "resonance", "wound_pool", "death_pool", "color_hex"]
    list_filter = ["resonance"]
    search_fields = ["name"]
    autocomplete_fields = ["wound_pool", "death_pool"]
    readonly_fields = ["get_connections"]

    @admin.display(description="Connections")
    def get_connections(self, obj):
        return describe_reverse_relations(obj)


# =============================================================================
# Condition Template Inlines
# =============================================================================


class GripStageFormSet(OneRowPerFormSet):
    def clean(self):
        super().clean()
        if self.instance.is_clash_lock and not any(self.errors):
            from world.conditions.severity_meters import intervals  # noqa: PLC0415

            stages = [
                form.instance
                for form in self.forms
                if form.cleaned_data and not form.cleaned_data.get("DELETE")
            ]
            intervals(self.instance, sorted(stages, key=lambda stage: stage.stage_order))


class ConditionStageInline(admin.TabularInline):
    model = ConditionStage
    formset = GripStageFormSet
    extra = 0
    ordering = ["stage_order"]
    autocomplete_fields = ["resist_check_type", "properties"]


class ConditionCapabilityEffectInline(admin.TabularInline):
    model = ConditionCapabilityEffect
    extra = 0
    autocomplete_fields = ["capability", "stage"]
    fields = ["capability", "stage", "level_tenths", "scales_with_severity"]


class ConditionModifierEffectInline(admin.TabularInline):
    """Stat-modifier channel for a condition (#3682).

    ``ConditionModifierEffect`` is the row every stat reader folds in
    (``get_condition_modifier_total`` / ``get_condition_modifier_sources``,
    ``world/conditions/services.py``), and the DE evaluator prices a condition
    on whether it carries one at all. Until now it was authorable only through
    a fixture or a shell: a condition authored in the admin as "Guarded" or
    "Inspired" got a name, a description and no mechanical effect whatsoever,
    and the technique applying it advertised a change that never arrived.
    """

    model = ConditionModifierEffect
    extra = 0
    autocomplete_fields = ["modifier_target", "stage"]
    verbose_name = "Stat Modifier"
    verbose_name_plural = "Stat Modifiers"


class ConditionCheckModifierInline(admin.TabularInline):
    model = ConditionCheckModifier
    extra = 0
    autocomplete_fields = ["check_type", "check_category", "stage"]


class ConditionResistanceModifierInline(admin.TabularInline):
    model = ConditionResistanceModifier
    extra = 0
    autocomplete_fields = ["damage_type", "stage"]


class ConditionDamageDealtModifierInline(admin.TabularInline):
    """The bearer's outgoing damage of one type, as a percent (#4742)."""

    model = ConditionDamageDealtModifier
    extra = 0
    autocomplete_fields = ["damage_type", "stage"]


class ConditionDamageOverTimeInline(admin.TabularInline):
    model = ConditionDamageOverTime
    extra = 0
    autocomplete_fields = ["damage_type", "stage"]


class ConditionResonanceEffectInline(admin.TabularInline):
    """Resonance a condition (or one stage) pays once, after it has held (#5347)."""

    model = ConditionResonanceEffect
    extra = 0
    verbose_name_plural = "Resonance effects"
    autocomplete_fields = ["resonance", "stage"]


class ConditionDamageInteractionInline(admin.TabularInline):
    model = ConditionDamageInteraction
    formset = OneRowPerFormSet
    fk_name = "condition"
    extra = 0
    autocomplete_fields = ["damage_type", "applies_condition"]


class ConditionConditionInteractionInline(admin.TabularInline):
    model = ConditionConditionInteraction
    formset = OneRowPerFormSet
    fk_name = "condition"
    extra = 0
    autocomplete_fields = ["other_condition", "result_condition"]


class CompulsionInline(admin.StackedInline):
    """The condition's optional compulsion; its forbidden actions and bands are authored
    on the compulsion's own page (Django admin does not nest inlines)."""

    model = Compulsion
    extra = 0
    autocomplete_fields = ["check_type", "resonance"]


class ConditionStruggleBandInline(admin.TabularInline):
    """What each struggle outcome does to this condition (#5347): its Break Free result and
    the share of her reach a failed resist forces into a cast. A place condition's rows are
    authored here; none falls back to the general rows, or for a place condition to its own
    rule."""

    model = ConditionStruggleBand
    formset = OneRowPerFormSet
    extra = 0
    # The names staff read for these rows on a condition's own page. The model's Meta
    # names are built from the same words ("Condition Break Free Band").
    verbose_name = f"{BREAK_FREE_WORDS.capitalize()} outcome"
    verbose_name_plural = f"{BREAK_FREE_WORDS.capitalize()} outcomes"
    autocomplete_fields = ["outcome"]


# =============================================================================
# Condition Template Admin
# =============================================================================


#: The help line under a condition's Properties field (#4857, the #4843 demo's wording).
PROPERTIES_FIELD = "properties"
PROPERTIES_HELP = "What perk situations and filters can read on whoever carries it."
DISCOVERY_ACHIEVEMENT_FIELD = "discovery_achievement"
DISCOVERY_ACHIEVEMENT_HELP = (
    "Set this to hide the condition on check cards and wheels until a player first receives it."
)


class ConditionTemplateAdminForm(forms.ModelForm):
    """A condition, refusing a sight text with something in braces that cannot be filled.

    It has no ``Meta``: the admin builds the model form, and its fieldsets pick the columns.
    """

    def clean_sight_text(self) -> str:
        value = self.cleaned_data["sight_text"]
        problem = persona_line_problem(value)
        if problem:
            raise ValidationError(problem)
        return value


@admin.register(ConditionTemplate)
class ConditionTemplateAdmin(admin.ModelAdmin):
    form = ConditionTemplateAdminForm
    list_display = [
        "name",
        "category",
        "default_duration_type",
        "is_stackable",
        "has_progression",
        "can_be_dispelled",
        "display_priority",
        "barrier_refill_percent",
    ]
    list_filter = [
        "category",
        "is_stackable",
        "has_progression",
        "can_be_dispelled",
        "default_duration_type",
        "draws_aggro",
        "forces_attack_on_source",
        "source_guards_bearer",
        "spares_source",
        "prevents_knockout",
    ]
    search_fields = ["name", "description"]
    filter_horizontal = ["reactive_triggers"]
    autocomplete_fields = [
        "retaliation_damage_type",
        "retaliation_condition",
        "breath_runs_out_condition",
        "allegiance_break_check_type",
        "settle_consequence_pool",
        "cure_check_type",
        "resist_check_type",
        "break_free_check_type",
        "parent_condition",
        "corruption_resonance",
        "properties",
        "discovery_achievement",
    ]
    readonly_fields = ["get_mechanics_diagnostic"]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """The discovery achievement's help line says what hiding a condition does."""
        if db_field.name == DISCOVERY_ACHIEVEMENT_FIELD:
            kwargs["help_text"] = DISCOVERY_ACHIEVEMENT_HELP
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        """The Properties help line reads as the authoring tools mean it (#4857)."""
        if db_field.name == PROPERTIES_FIELD:
            kwargs["help_text"] = PROPERTIES_HELP
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    fieldsets = [
        (
            None,
            {"fields": ["name", "category", "description", "get_mechanics_diagnostic"]},
        ),
        ("Properties", {"fields": ["properties"]}),
        (
            "Player Descriptions",
            {
                "fields": ["player_description", "observer_description", "sight_text"],
                "classes": ["collapse"],
            },
        ),
        (
            "Duration",
            {
                "fields": [
                    "default_duration_type",
                    "default_duration_value",
                    "upkeep_anima_per_round",
                    "passive_decay_per_day",
                    "passive_decay_max_severity",
                    "passive_decay_blocked_in_engagement",
                ],
            },
        ),
        (
            "Resisting",
            {
                "fields": ["resist_check_type", "resist_difficulty_level"],
            },
        ),
        (
            "Held Breath",
            {
                "fields": [
                    "holds_breath",
                    "breath_runs_out_condition",
                    "breathed_with",
                    "breaks_held_breath",
                ],
            },
        ),
        (
            "Stacking",
            {
                "fields": ["is_stackable", "max_stacks", "stack_behavior"],
            },
        ),
        (
            "Progression",
            {
                "fields": ["has_progression"],
                "description": "If enabled, add stages using the inline below.",
            },
        ),
        (
            "Removal",
            {
                "fields": [
                    "can_be_dispelled",
                    "cure_check_type",
                    "cure_difficulty_level",
                ],
            },
        ),
        (
            "Aftermath",
            {
                "fields": ["parent_condition"],
            },
        ),
        ("Discovery", {"fields": ["discovery_achievement"]}),
        (
            "Break Free",
            {
                "fields": [
                    "break_free_mode",
                    "break_free_check_type",
                    "break_free_difficulty_tenths",
                    "break_free_tenths_per_severity",
                ],
                "description": (
                    "'No break-free' means it cannot be shaken off and no nudge is felt. "
                    "The difficulties are authored in tenths of one level's width; the "
                    "second adds that much per point of severity, so a stronger hold is "
                    "harder to break. What each result does to severity is set on the "
                    "Break Free outcome rows, or on the Compulsion's bands."
                ),
            },
        ),
        (
            "Combat",
            {
                "fields": [
                    "affects_turn_order",
                    "turn_order_modifier",
                    "draws_aggro",
                    "aggro_priority",
                    "forces_attack_on_source",
                    "source_guards_bearer",
                    "spares_source",
                    "prevents_knockout",
                    "retaliation_damage",
                    "retaliation_damage_type",
                    "retaliation_condition",
                    "meter_preset",
                    "is_clash_lock",
                    "clash_lock_strength",
                ],
                "classes": ["collapse"],
            },
        ),
        (
            "Barrier",
            {
                "fields": ["barrier_refill_percent"],
                "classes": ["collapse"],
            },
        ),
        (
            "Reactive narration",
            {
                "fields": [
                    "retaliation_narration",
                    "guard_narration",
                    "provoke_narration",
                    "grace_narration",
                    "spent_narration",
                ],
                "description": (
                    "One line for each moment a reactive condition fires, told to the room "
                    "(or only to the bearer and source when the condition is hidden or either "
                    "is concealed). Leave a line blank for a plain system line. Each line "
                    "names the placeholders it can use."
                ),
                "classes": ["collapse"],
            },
        ),
        (
            "Allegiance",
            {
                "fields": [
                    "sets_allegiance",
                    "allegiance_break_check_type",
                    "settle_consequence_pool",
                    "exploitable_tiers",
                ],
                "description": (
                    "Charm, turn and calm. Blank sets_allegiance means this condition "
                    "changes no one's side (#4091)."
                ),
            },
        ),
        (
            "Display",
            {
                "fields": [
                    "icon",
                    "color_hex",
                    "display_priority",
                    "is_visible_to_others",
                    "subtlety_tenths",
                    "thumbnail",
                ],
            },
        ),
        (
            "Reactive Behavior",
            {
                "fields": ["reactive_triggers", "reactive_anima_cost"],
                "description": (
                    "TriggerDefinitions installed as Trigger rows on the bearer "
                    "when this condition is applied."
                ),
                "classes": ["collapse"],
            },
        ),
        (
            "Corruption",
            {
                "fields": ["corruption_resonance"],
                "classes": ["collapse"],
            },
        ),
        CREDIT_FIELDSET,
    ]

    def get_queryset(self, request):
        """Prefetch every channel shown by the mechanics diagnostic."""
        return (
            super()
            .get_queryset(request)
            .select_related("category")
            .prefetch_related(*condition_template_prefetches())
        )

    @admin.display(description="Mechanics diagnostic")
    def get_mechanics_diagnostic(self, obj: ConditionTemplate) -> str:
        """Show recognized wiring, or explicitly request manual verification."""
        if not obj.pk:
            return "Save the condition before inspecting mechanics."
        return inspect_condition_template(obj).as_text()

    inlines = [
        CompulsionInline,
        ConditionStageInline,
        ConditionModifierEffectInline,
        ConditionCapabilityEffectInline,
        ConditionCheckModifierInline,
        ConditionResistanceModifierInline,
        ConditionDamageDealtModifierInline,
        ConditionDamageOverTimeInline,
        ConditionResonanceEffectInline,
        ConditionStruggleBandInline,
        ConditionDamageInteractionInline,
        ConditionConditionInteractionInline,
    ]

    def save_related(self, request, form, formsets, change):
        """Bump the technique catalog revision after a delivery-channel edit (#3712).

        A condition's mechanical effect rows are an input to what every technique
        that applies it is worth, and the tuning panel caches the evaluated
        corpus for 24 hours keyed on that revision. #3683 wired the bump into
        every technique-side authoring write; the condition side was never in its
        scope, so changing a ``ConditionModifierEffect``'s value left staff
        tuning against the pre-edit number with no way to tell.

        This is the whole-catalog revision only. The per-technique ``cached_*``
        payload lists are lists of the technique's own rows and are unaffected by
        editing the condition those rows point at, so there is nothing
        per-instance to drop here.
        """
        super().save_related(request, form, formsets, change)
        # The condition's own properties and each stage's: a many-to-many write calls no
        # ``save()``, so the reader's cached lists are dropped here (#5350).
        forget_listed_properties(
            form.instance,
            *(
                stage_form.instance
                for formset in formsets
                if formset.model is ConditionStage
                for stage_form in formset.forms
                if stage_form.instance.pk
            ),
        )
        from world.magic.services.technique_effects import (  # noqa: PLC0415
            bump_technique_catalog_revision,
        )

        bump_technique_catalog_revision()


@admin.register(ConditionStage)
class ConditionStageAdmin(admin.ModelAdmin):
    list_display = [
        "condition",
        "stage_order",
        "name",
        "rounds_to_next",
        "severity_multiplier",
        "intensity_per_round",
        "has_thumbnail",
    ]
    list_filter = ["condition"]
    search_fields = ["name", "condition__name"]
    autocomplete_fields = ["condition", "resist_check_type", "properties"]
    inlines = [ConditionResonanceEffectInline]

    def save_related(self, request, form, formsets, change):
        """Save the stage's properties, then drop its cached list of them (#5350)."""
        super().save_related(request, form, formsets, change)
        forget_listed_properties(form.instance)

    @admin.display(boolean=True, description="Has Thumbnail")
    def has_thumbnail(self, obj):
        return bool(obj.thumbnail)

    def get_search_results(self, request, queryset, search_term):
        """Autocomplete honours the requesting admin's own narrowed field (#4089): the
        Majora threshold's warp-stage picker offers Soulfray stages only."""
        from web.admin.autocomplete import source_field_queryset  # noqa: PLC0415

        queryset, may_have_duplicates = super().get_search_results(request, queryset, search_term)
        limited = source_field_queryset(request, self.admin_site)
        if limited is not None:
            queryset = queryset.filter(pk__in=limited.values("pk"))
        return queryset, may_have_duplicates


@admin.register(ConditionCheckModifier)
class ConditionCheckModifierAdmin(admin.ModelAdmin):
    """List page for check modifiers, so one check type's modifiers are found together (#4499).

    Without it a modifier could only be reached by opening the condition that owns it.
    """

    list_display = [
        "__str__",
        "condition",
        "stage",
        "check_type",
        "check_category",
        "modifier_value",
    ]
    list_filter = ["check_type", "check_category"]
    search_fields = [
        "condition__name",
        "stage__condition__name",
        "stage__name",
        "check_type__name",
        "check_category__name",
    ]
    list_select_related = ["condition", "stage", "stage__condition", "check_type", "check_category"]
    autocomplete_fields = ["condition", "stage", "check_type", "check_category"]


# =============================================================================
# Interaction Admins (for standalone management)
# =============================================================================


@admin.register(ConditionDamageInteraction)
class ConditionDamageInteractionAdmin(admin.ModelAdmin):
    list_display = [
        "condition",
        "damage_type",
        "damage_modifier_percent",
        "removes_condition",
        "applies_condition",
    ]
    list_filter = ["removes_condition", "damage_type", "condition__category"]
    search_fields = ["condition__name", "damage_type__name"]
    autocomplete_fields = ["condition", "damage_type", "applies_condition"]


@admin.register(ConditionConditionInteraction)
class ConditionConditionInteractionAdmin(admin.ModelAdmin):
    list_display = [
        "condition",
        "other_condition",
        "trigger",
        "outcome",
        "priority",
    ]
    list_filter = ["trigger", "outcome"]
    search_fields = ["condition__name", "other_condition__name"]
    autocomplete_fields = ["condition", "other_condition", "result_condition"]


# =============================================================================
# Condition Instance Admin (Runtime Debugging)
# =============================================================================


class ConditionInstanceDetectionInline(admin.TabularInline):
    """Who has pierced this concealment; each row's save or delete pops the instance's
    cached list (#5403)."""

    model = ConditionInstanceDetection
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["charactersheet"]
    verbose_name = "detected by"
    verbose_name_plural = "detected by"


@admin.register(ConditionInstance)
class ConditionInstanceAdmin(admin.ModelAdmin):
    inlines = [ConditionInstanceDetectionInline]
    list_display = [
        "target",
        "condition",
        "current_stage",
        "stacks",
        "severity",
        "rounds_remaining",
        "applied_at",
        "is_suppressed",
    ]
    list_filter = [
        "condition__category",
        "condition",
        "is_suppressed",
    ]
    search_fields = [
        "target__db_key",
        "condition__name",
        "source_description",
    ]
    autocomplete_fields = [
        "condition",
        "current_stage",
        "source_character",
        "source_technique",
        "target",
    ]
    # source_item is set only by the worn-conditions reconcile (#5074): editing it by hand would
    # make a gear condition unowned or take someone else's. place_room and place_scene are set
    # only by the place service (#3771), which removes a condition a place laid.
    readonly_fields = ["applied_at", "source_item", "place_room", "place_scene"]
    # read-only: no widget is rendered. detected_by has its own through model, so Django
    # renders no widget for it; ConditionInstanceDetectionInline edits it with an autocomplete.
    # source_persona is written by save() (#5403) and is on no fieldset.
    large_table_widget_exempt = [
        "source_item",
        "place_room",
        "place_scene",
        "detected_by",
        "source_persona",
    ]

    fieldsets = [
        (None, {"fields": ["target", "condition"]}),
        (
            "State",
            {
                "fields": [
                    "current_stage",
                    "stacks",
                    "severity",
                    "is_suppressed",
                    "suppressed_until",
                ],
            },
        ),
        (
            "Timing",
            {
                "fields": [
                    "applied_at",
                    "expires_at",
                    "rounds_remaining",
                    "stage_rounds_remaining",
                ],
            },
        ),
        (
            "Source",
            {
                "fields": [
                    "source_character",
                    "source_technique",
                    "source_item",
                    "source_description",
                    "place_room",
                    "place_scene",
                ],
            },
        ),
    ]


@admin.register(HazardResponseState)
class HazardResponseStateAdmin(admin.ModelAdmin):
    """The hazard prompt's per-instance state — why someone was auto-fled (#2846)."""

    list_display = [
        "condition_instance",
        "prompted_at",
        "damage_observations",
        "responded_at",
        "endured_until",
    ]
    raw_id_fields = ["condition_instance"]
    readonly_fields = ["prompted_at"]


# =============================================================================
# #3831
# =============================================================================


@admin.register(TreatmentTemplate)
class TreatmentTemplateAdmin(admin.ModelAdmin):
    """#3831 - an authorable recipe for treating a condition or pending alteration."""

    list_display = [
        "name",
        "key",
        "target_condition",
        "target_kind",
        "check_type",
        "requires_bond",
    ]
    list_filter = ["target_kind", "requires_bond", "scene_required"]
    search_fields = ["name", "key", "target_condition__name"]
    list_select_related = ["target_condition", "check_type", "backlash_target_condition"]
    autocomplete_fields = ["target_condition", "check_type", "backlash_target_condition"]


@admin.register(ConditionStageOnEntry)
class ConditionStageOnEntryAdmin(admin.ModelAdmin):
    """#3831 - a condition applied when a target enters a ConditionStage (Scope 6 par:4.1)."""

    list_display = ["stage", "condition", "severity"]
    search_fields = ["stage__name", "condition__name"]
    list_select_related = ["stage", "condition"]
    autocomplete_fields = ["stage", "condition"]


@admin.register(BreathHoldConfig)
class BreathHoldConfigAdmin(admin.ModelAdmin):
    """Singleton (pk=1): the check a character rolls to hold her breath (#4741)."""

    list_display = ["pk", "check_type", "target_difficulty_level"]
    autocomplete_fields = ["check_type"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second config; there can be only one."""
        return not BreathHoldConfig.objects.cached_exists()


@admin.register(BreathHoldDurationAward)
class BreathHoldDurationAwardAdmin(admin.ModelAdmin):
    """Rounds of held breath per check outcome tier (#4741)."""

    list_display = ["outcome_tier", "rounds"]
    list_select_related = ["outcome_tier"]


@admin.register(BreakFreeOutcomeAward)
class BreakFreeOutcomeAwardAdmin(admin.ModelAdmin):
    """What each Break Free outcome does to the condition's severity (#5353)."""

    list_display = ["outcome_tier", "result", "severity_amount"]
    list_select_related = ["outcome_tier"]


@admin.register(RallyOutcomeAward)
class RallyOutcomeAwardAdmin(admin.ModelAdmin):
    """What each Rally outcome does, in a scene or a fight (#5353, #5354)."""

    list_display = [
        "outcome_tier",
        "lands",
        "break_free_bonus",
        "breaks_free_now",
        "severity_ease",
        "inspires",
        "grants_free_dig_deeps",
        "restores_summon_morale",
    ]
    list_select_related = ["outcome_tier"]


@admin.register(ApplicationResistAward)
class ApplicationResistAwardAdmin(admin.ModelAdmin):
    """How much of a condition lands at each outcome of its resist roll (#5353)."""

    list_display = ["outcome_tier", "lands_percent"]
    list_select_related = ["outcome_tier"]


@admin.register(SettleConfig)
class SettleConfigAdmin(admin.ModelAdmin):
    """Singleton (pk=1): how out-of-combat time settles round-based effects (#4120)."""

    list_display = ["pk", "settled_seconds_per_round", "lapse_warning_seconds", "sight_seconds"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second config; there can be only one."""
        return not SettleConfig.objects.cached_exists()


# =============================================================================
# Compulsion and control-loss admins (#4802)
# =============================================================================


class _BandForm(forms.ModelForm):
    """Inline row form: the formset owns the cross-row rule, so skip the stored-sibling check."""

    def _post_clean(self) -> None:
        self.instance.validate_against_stored_siblings = False
        try:
            super()._post_clean()
        finally:
            del self.instance.validate_against_stored_siblings


class _MonotonicBandFormSet(OneRowPerFormSet):
    """Checks the in-flight set of bands is monotonic before it is saved."""

    validator = staticmethod(validate_compulsion_bands)

    def clean(self) -> None:
        super().clean()
        if any(self.errors):
            return
        bands = [
            form.instance
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("outcome") is not None
        ]
        problems = self.validator(bands)
        if problems:
            raise ValidationError(problems)


class CompulsionResistBandFormSet(_MonotonicBandFormSet):
    validator = staticmethod(validate_compulsion_bands)


class ControlLossBandFormSet(_MonotonicBandFormSet):
    validator = staticmethod(validate_control_loss_bands)

    def clean(self) -> None:
        """Also refuse a forced form unless the parent trigger fires on the moon.

        On the add page the band's own ``clean()`` has no saved trigger to read, so the
        formset reads ``fires_on`` from the parent instance the admin built from the
        parent form.
        """
        super().clean()
        if any(self.errors) or self.instance.fires_on == ControlLossFiresOn.MOON_PULL:
            return
        for form in self.forms:
            data = form.cleaned_data
            if data and not data.get("DELETE") and data.get("forces_form"):
                form.add_error("forces_form", "Only a moon-pull trigger can force a form.")


class CompulsionForbiddenActionInline(admin.TabularInline):
    model = CompulsionForbiddenAction
    formset = OneRowPerFormSet
    extra = 0


class CompulsionResistBandInline(admin.TabularInline):
    model = CompulsionResistBand
    form = _BandForm
    formset = CompulsionResistBandFormSet
    extra = 0
    autocomplete_fields = ["outcome"]


@admin.register(Compulsion)
class CompulsionAdmin(admin.ModelAdmin):
    list_display = ["condition", "wants", "resonance", "check_type", "base_difficulty_level"]
    list_select_related = ["condition", "resonance", "check_type"]
    autocomplete_fields = ["condition", "check_type", "resonance"]
    inlines = [CompulsionForbiddenActionInline, CompulsionResistBandInline]


class ControlLossBandInline(admin.TabularInline):
    model = ControlLossBand
    form = _BandForm
    formset = ControlLossBandFormSet
    extra = 0
    autocomplete_fields = ["outcome", "applies"]


@admin.register(ControlLossTrigger)
class ControlLossTriggerAdmin(admin.ModelAdmin):
    list_display = ["vulnerability", "fires_on", "check_type", "base_difficulty_level"]
    list_filter = ["fires_on"]
    autocomplete_fields = ["vulnerability", "check_type", "relief_gift"]
    inlines = [ControlLossBandInline]

    def get_form(self, request, obj=None, change=False, **kwargs):
        """On change, offer only the vulnerability's own stages."""
        form = super().get_form(request, obj, change=change, **kwargs)
        stage_field = form.base_fields.get("stage")
        if obj is not None and stage_field is not None:
            stage_field.queryset = ConditionStage.objects.filter(condition_id=obj.vulnerability_id)
        return form
