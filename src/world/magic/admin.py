from functools import partial
from typing import cast

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.admin.checks import InlineModelAdminChecks
from django.contrib.admin.utils import flatten_fieldsets
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import BLANK_CHOICE_DASH, Count, Prefetch, Q
from django.forms.models import BaseInlineFormSet, BaseModelFormSet, modelformset_factory
from django.http import HttpRequest, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html
from django.utils.text import Truncator

from flows.constants import EventName
from flows.models.triggers import TriggerDefinition
from web.admin.authoring.identity_map import keep_for_this_admin_post
from web.admin.authoring.offers import DistinctionOfferFormSetMixin
from web.admin.help_text import LiteralHelpTextMixin
from world.admin_utils import (
    EditOnlyAdmin,
    OneRowPerFormSet,
    describe_reverse_relations,
    fieldsets_with_own_section,
)
from world.character_creation.constants import OfferArrival, OfferChapter
from world.character_creation.models import DistinctionOffer
from world.codex.admin import GrantReachOnSaveMixin
from world.codex.models import TraditionCodexGrant
from world.conditions.constants import (
    BreakFreeMode,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DurationType,
)
from world.conditions.inspection import inspect_condition_template
from world.conditions.models import (
    ConditionConditionInteraction,
    ConditionDamageOverTime,
    ConditionModifierEffect,
    ConditionStage,
    ConditionTemplate,
)
from world.covenants.perks.constants import SITUATION_PARAM_SPECS, Situation
from world.items.models import ItemTemplate
from world.magic.audere import AudereThreshold
from world.magic.audere_majora import (
    AudereMajoraFaithVariant,
    AudereMajoraFaithVariantAppliedCondition,
    AudereMajoraThreshold,
)
from world.magic.constants import (
    PLACE_FIRST_STAGE_SEVERITY,
    PLACE_SECOND_STAGE_SEVERITY,
    GiftKind,
    RitualExecutionKind,
    SubstanceRelationKind,
)
from world.magic.models import (
    Affinity,
    AffinityInteraction,
    AnimaConfig,
    AnimaCostMultiplier,
    AnimaRitualBudgetAward,
    AnimaRitualPerformance,
    AnimaRitualResonanceAward,
    AuraAffinityThreshold,
    AuraPowerConfig,
    BeginningsRitualGrant,
    CapabilityPowerConfig,
    CastOutcomeLevelShift,
    CastPowerLevel,
    CharacterAnima,
    CharacterAura,
    CharacterAuraShare,
    CharacterCrossingText,
    CharacterGift,
    CharacterGiftUnlock,
    CharacterManifestation,
    CharacterResonance,
    CharacterSurgeText,
    CharacterTechnique,
    CharacterThreadWeavingUnlock,
    CharacterTradition,
    CodexEntryRitualGrant,
    CompromiseActType,
    CorruptionConfig,
    CovenantRoleBlendConfig,
    DistinctionResonanceGrant,
    DistinctionResonanceRankThreshold,
    DistinctionRitualGrant,
    DriftConfig,
    DriftConversionCap,
    DriftConversionOffer,
    DriftCorrectionConfig,
    DriftCorrectionOutcomeShare,
    EffectType,
    Facet,
    FacetAlias,
    FacetEffectBonus,
    FuryConfig,
    FuryDegreeShare,
    FuryTier,
    Gift,
    GiftAcquisitionConfig,
    GiftUnlock,
    GlimpseTag,
    HarvestOutcome,
    ImbuingProseTemplate,
    IntensityTier,
    KindledDeedAward,
    KindledStrengthTier,
    Kindling,
    KindlingConfig,
    KindlingSituation,
    KnownUltimate,
    LethalDamageAnimaAward,
    LevelPowerConfig,
    MagicActivitySkill,
    MagicProgressionMilestone,
    MireHolding,
    MishapPoolTier,
    MoodDeclaration,
    Motif,
    MotifResonance,
    MotifResonanceAssociation,
    MotifResonanceStyle,
    PathGiftGrant,
    PathRitualGrant,
    PortalAnchorKind,
    PoseEndorsement,
    PoseResonanceReach,
    PriceComponentRequirement,
    PrimumStep,
    RallyKindlingStrength,
    RecordedAct,
    RecordedActSuggestion,
    Reflection,
    Reincarnation,
    RelationshipBondPullTuning,
    Resonance,
    ResonanceChargeStep,
    ResonanceCheckAward,
    ResonanceEnvironmentConfig,
    ResonanceGainConfig,
    ResonanceGainSourceStat,
    ResonanceGrant,
    ResonanceTier,
    Restriction,
    Ritual,
    RitualAnimaContribution,
    RitualCheckConfig,
    RitualComponentRequirement,
    RitualLiturgy,
    SanctumDissolutionRecoveryAward,
    SanctumHomecomingGainAward,
    SanctumPurgingRetentionAward,
    SceneEntryEndorsement,
    SettlingRite,
    SineatingOutcomeAward,
    SoulfrayConfig,
    SoulTetherConfig,
    StandingCapBand,
    StyleCapabilityRequirement,
    Substance,
    SubstancePowerStep,
    SubstanceRelation,
    Technique,
    TechniqueAppliedCondition,
    TechniqueBudgetConfig,
    TechniqueCapabilityGrant,
    TechniqueCapabilityRequirement,
    TechniqueDamageProfile,
    TechniqueFunctionTag,
    TechniqueGrant,
    TechniqueManifestOption,
    TechniqueMoraleEffect,
    TechniqueOutcomeModifier,
    TechniqueProgress,
    TechniqueRemovedCondition,
    TechniqueStyle,
    TechniqueTeachingOffer,
    TechniqueTierBudget,
    TechniqueTreatment,
    Thread,
    ThreadLevelUnlock,
    ThreadPullCost,
    ThreadPullEffect,
    ThreadResonance,
    ThreadSurvivabilityTuning,
    ThreadWeavingTeachingOffer,
    ThreadWeavingUnlock,
    ThreadXPLockedLevel,
    TouchstoneCastConfig,
    Tradition,
    TraditionGiftGrant,
    TraditionRitualGrant,
    TraditionTeachingConfig,
    TrickleAccrual,
    WeeklyMarkReturn,
    aura_shares_prefetch,
)
from world.magic.models.alterations import CharacterScarLook, MagicalAlterationTemplate
from world.magic.models.appetites import (
    AppetiteUpkeep,
    AppetiteUpkeepReceipt,
    FeedingRecord,
    FeedingRestraintAward,
)
from world.magic.models.dramatic_moment import (
    DramaticMomentTag,
    DramaticMomentType,
)
from world.magic.models.kindling import THREAD_KINDLING_SITUATIONS
from world.magic.models.perks import ThreadPerk, ThreadPerkConfig, ThreadPerkHolding
from world.magic.models.resonance_environment import ResonanceAlignmentBoonTier
from world.magic.perk_admin_shared import (
    PERK_REQUIREMENT_INLINES,
    PerkSituationalBonusInline,
    ThreadPerkAdminBase,
    ThreadPerkAppliedConditionInline,
    ThreadPerkDamageProfileInline,
    ThreadPerkLimitInline,
    check_persona_line,
    points_lane_link,
)
from world.magic.services.alterations import scar_look_problems
from world.magic.services.facets import merge_facets
from world.magic.services.glimpse import refresh_glimpse_state
from world.magic.services.modifier_sizing import applied_condition_size_warnings
from world.magic.services.substance_relations import (
    relation_kinds_for,
    set_substance_relations,
)
from world.magic.services.technique_effects import (
    invalidate_technique_payload_caches,
    technique_effect_authoring_gaps,
    technique_is_not_castable_standalone,
    technique_payload_prefetches,
    technique_relationship_is_ambiguous,
)
from world.magic.specialization.models import (
    TechniqueVariant,
    TechniqueVariantAppliedCondition,
    TechniqueVariantCapabilityGrant,
    TechniqueVariantDamageProfile,
)


class StrengthByNameMixin:
    """An inline whose ``strength`` column is a select naming the strengths (#5124).

    The choices are the ``KindledStrengthTier`` rows (label = name, value = rank), read when
    the formset is built for a request, never at import. ``blank_strength_label`` names the
    leading blank option and makes the strength optional (it stores null); leave it ``None``
    where a strength is required. The blank option is there either way: a browser posts the
    first option of a select that shows no blank, and that would make an empty extra row look
    filled in, so the page refused a save that changed nothing (#5363).
    """

    blank_strength_label: str | None = None

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name != "strength":  # noqa: STRING_LITERAL - a model field name
            return super().formfield_for_dbfield(db_field, request, **kwargs)
        choices: list[tuple[int | str, str]] = [
            (tier.rank, tier.name) for tier in KindledStrengthTier.objects.order_by("rank")
        ]
        choices.insert(0, ("", self.blank_strength_label or BLANK_CHOICE_DASH[0][1]))
        return forms.TypedChoiceField(
            choices=choices,
            coerce=int,
            empty_value=None,
            required=self.blank_strength_label is None,
            label="Strength",
            help_text=kwargs.get("help_text", db_field.help_text),
        )


class KindlingSituationInline(StrengthByNameMixin, admin.TabularInline):
    """What kindles a resonance, or every resonance of an affinity (#5124, Screen 8).

    The page shows the demo's four columns: Situation, Setting, Strength, Delete. Every
    vow perk situation parameter (the same ``SituationCheck`` reads them) and the reason,
    order and active flag are still form fields; the template puts the parameters in the one
    Setting cell and shows only the ones the chosen situation reads. A used row cannot be
    deleted: clear ``is_active`` to retire it.
    """

    model = KindlingSituation
    template = "admin/magic/kindling_situation_inline.html"
    extra = 1
    blank_strength_label = "From the source"
    verbose_name = "kindling situation"
    verbose_name_plural = "What kindles it"
    fields = [
        "situation",
        "threshold_percent",
        "count_threshold",
        "affinity",
        "origin_side",
        "condition_property",
        "mission_theme",
        "enemies_only",
        "strength",
        "is_active",
        "display_order",
        "reason_text",
    ]
    autocomplete_fields = ["affinity", "condition_property", "mission_theme"]

    @property
    def param_map(self) -> dict[str, list[str]]:
        """Situation value -> the parameter fields it reads, for the Setting cell's script."""
        return {
            situation: sorted(SITUATION_PARAM_SPECS[situation].allowed)
            if situation in SITUATION_PARAM_SPECS
            else []
            for situation in Situation.values
        }


class ResonanceKindlingSituationInline(KindlingSituationInline):
    """The situations authored on one resonance, with a note of its affinity's own list."""

    fk_name = "resonance"


class AffinityKindlingSituationInline(KindlingSituationInline):
    """The situations that count for every resonance of one affinity."""

    fk_name = "for_affinity"
    verbose_name_plural = "What kindles every resonance of this affinity"


@admin.register(Affinity)
class AffinityAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "corruption_coefficient",
        "burn_value",
        "unsettled_tolerance_percent",
        "unsettled_step_percent",
        "claim_verb",
        "earn_rate_percent",
        "kindled_boost_percent",
        "learn_rate_percent",
        "ritual_partner_fatigue",
        "gain_fatigue",
        "skill",
        "spend_worth_floor_percent",
        "description_start",
    ]
    search_fields = ["name"]
    inlines = [AffinityKindlingSituationInline]

    def get_fieldsets(self, request, obj=None):
        """The default form, with the crowded-aura floor in its own section (#5347)."""
        return fieldsets_with_own_section(
            self.get_fields(request, obj),
            "Gain in a crowded aura",
            ("other_affinity_gain_floor_percent",),
        )

    @admin.display(description="Description", ordering="description")
    def description_start(self, obj: Affinity) -> str:
        """The start of the description: the full text in a list this wide made a column a
        pixel wide and the first row several screens tall, hiding the others (#5295)."""
        return Truncator(obj.description).chars(80)


class ResonanceAdminForm(forms.ModelForm):
    """The resonance form: the colour is picked with the browser's colour picker (#5231)."""

    class Meta:
        model = Resonance
        fields = "__all__"  # noqa: DJ007 - the admin shows every authored column
        widgets = {"color_hex": forms.TextInput(attrs={"type": "color"})}


@admin.register(Resonance)
class ResonanceAdmin(admin.ModelAdmin):
    """The most cross-referenced model in the app (#3679) — see ``get_connections``."""

    form = ResonanceAdminForm
    list_display = ["name", "color_hex", "affinity", "get_opposite", "get_gift_count"]
    list_filter = ["affinity"]
    search_fields = ["name"]
    list_select_related = ["affinity", "opposite"]
    readonly_fields = ["get_gifts", "get_connections"]
    autocomplete_fields = ["feeling"]
    inlines = [ResonanceKindlingSituationInline]

    def render_change_form(  # noqa: PLR0913 - ModelAdmin.render_change_form's own signature
        self, request, context, add=False, change=False, form_url="", obj=None
    ):
        """Add the note naming the situations this resonance also gets from its affinity."""
        if obj is not None and obj.pk is not None:
            context["affinity_list_note"] = self._affinity_list_note(obj)
        return super().render_change_form(
            request, context, add=add, change=change, form_url=form_url, obj=obj
        )

    @staticmethod
    def _affinity_list_note(resonance: Resonance) -> str:
        rows = [
            row.get_situation_display()
            for row in KindlingSituation.objects.filter(
                for_affinity_id=resonance.affinity_id, is_active=True
            )
        ]
        affinity = resonance.affinity.name
        if not rows:
            return f"The {affinity} affinity's own list has no rows."
        noun = "row" if len(rows) == 1 else "rows"
        return (
            f"Also kindled by the {affinity} affinity's own list "
            f"({len(rows)} {noun}: {'; '.join(rows)})."
        )

    @admin.display(description="Opposite")
    def get_opposite(self, obj: Resonance) -> str:
        return obj.opposite.name if obj.opposite else "-"

    @admin.display(description="Gifts (supported set)")
    def get_gift_count(self, obj):
        # No prefetch here — Resonance/Gift are identity-mapped SharedMemoryModels,
        # and a to_attr/prefetch cache written onto a shared instance goes stale
        # across requests (ADR-0278). This admin list is small (~24 rows); a
        # per-row query is the correct trade, not a cache with a staleness bug.
        return obj.gifts.count()

    @admin.display(description="Gifts in supported set")
    def get_gifts(self, obj):
        return ", ".join(g.name for g in obj.gifts.all()) or "-"

    @admin.display(description="Other connections")
    def get_connections(self, obj):
        return describe_reverse_relations(obj, exclude=frozenset({"gifts"}))


def _join_clauses(clauses: list[str]) -> str:
    """Join clauses as English lists them: two with "and", more with commas and "and"."""
    if len(clauses) < 3:  # noqa: PLR2004 - two clauses take no comma
        return " and ".join(clauses)
    return f"{', '.join(clauses[:-1])}, and {clauses[-1]}"


def _place_condition_faults(template: ConditionTemplate) -> list[str]:
    """Each reason ``template`` cannot be a place condition, worded to follow "it ..."."""
    faults = []
    if template.can_be_dispelled:
        faults.append("it can be dispelled")
    if template.break_free_mode == BreakFreeMode.PERIODIC:
        faults.append("it rolls break free on every tick")
    if template.passive_decay_per_day:
        faults.append("it decays each day")
    stages = list(
        ConditionStage.objects.filter(condition_id=template.pk).values_list(
            "severity_threshold", "rounds_to_next"
        )
    )
    thresholds = {threshold for threshold, _ in stages}
    required = (PLACE_FIRST_STAGE_SEVERITY, PLACE_SECOND_STAGE_SEVERITY)
    missing = [str(severity) for severity in required if severity not in thresholds]
    if not stages:
        faults.append("it has no stages")
    elif len(stages) == 1:
        faults.append("it has one stage")
    elif missing:
        faults.append(f"it has no stage at severity {' or '.join(missing)}")
    if any(rounds is not None for _, rounds in stages):
        faults.append("it has a stage with a round timer")
    if ConditionModifierEffect.objects.filter(
        Q(condition_id=template.pk) | Q(stage__condition_id=template.pk)
    ).exists():
        faults.append("it changes a power value")
    return faults


def _harm_condition_faults(template: ConditionTemplate) -> list[str]:
    """One sentence for each reason ``template`` cannot be a harm condition."""
    name = template.name
    faults = []
    if template.default_duration_type != DurationType.UNTIL_USED:
        faults.append(f"{name} cannot be a harm condition: it must last Until Used.")
    if template.resist_check_type_id is not None:
        faults.append(f"{name} cannot be a harm condition: it has a resist check.")
    if ConditionDamageOverTime.objects.filter(
        Q(condition_id=template.pk) | Q(stage__condition_id=template.pk)
    ).exists():
        faults.append(f"{name} cannot be a harm condition: it has damage-over-time rows.")
    if not TriggerDefinition.objects.filter(
        installing_templates=template, event_name=EventName.CONDITION_APPLIED
    ).exists():
        faults.append(f"{name} cannot be a harm condition: it has no trigger on Condition Applied.")
    return faults


def _fortified_condition_faults(
    fortified: ConditionTemplate, place: ConditionTemplate
) -> list[str]:
    """Each interaction row ``fortified`` lacks against the ``place`` condition."""
    rows = set(
        ConditionConditionInteraction.objects.filter(
            condition_id=fortified.pk, other_condition_id=place.pk
        ).values_list("trigger", "outcome")
    )
    faults = []
    removes = (
        ConditionInteractionTrigger.ON_SELF_APPLIED,
        ConditionInteractionOutcome.REMOVE_OTHER,
    )
    if removes not in rows:
        faults.append(f"it does not remove {place.name} when it is applied")
    prevents = (
        ConditionInteractionTrigger.ON_OTHER_APPLIED,
        ConditionInteractionOutcome.PREVENT_OTHER,
    )
    if prevents not in rows:
        faults.append(f"it does not prevent {place.name} from being applied")
    return faults


class AffinityInteractionAdminForm(forms.ModelForm):
    """The pairing form: a place condition and its Fortified condition come as a checked
    pair, and a harm condition is checked to deal its harm the moment it is applied."""

    class Meta:
        model = AffinityInteraction
        fields = "__all__"  # noqa: DJ007 - the admin shows every authored column
        help_texts = {
            "place_condition": (
                "Laid on a caster of this affinity who arrives. Its check penalties count only "
                "on casts of this affinity. Write the warning for the kind of casting and name "
                "no resonance."
            ),
            "fortified_condition": ("Earned against the place condition. Lasts for the scene."),
        }

    def clean(self) -> dict:
        cleaned = super().clean()
        self._check_conditions(cleaned)
        return cleaned

    def _check_conditions(self, cleaned: dict) -> None:
        """Add an error for each condition the pairing cannot use."""
        harm = cleaned.get("harm_condition")
        if harm is not None:
            for fault in _harm_condition_faults(harm):
                self.add_error("harm_condition", fault)
        place = cleaned.get("place_condition")
        fortified = cleaned.get("fortified_condition")
        if place is None:
            if fortified is not None:
                self.add_error(
                    "place_condition",
                    f"{fortified.name} needs a place condition: choose one, or clear the "
                    "Fortified condition.",
                )
            return
        faults = _place_condition_faults(place)
        if faults:
            self.add_error(
                "place_condition",
                f"{place.name} cannot be a place condition: {_join_clauses(faults)}.",
            )
        other = (
            AffinityInteraction.objects.filter(place_condition_id=place.pk)
            .exclude(pk=self.instance.pk)
            .select_related("source_affinity", "environment_affinity")
            .first()
        )
        if other is not None:
            self.add_error(
                "place_condition",
                f"{place.name} is already the place condition of the pairing for "
                f"{other.source_affinity.name} casters in {other.environment_affinity.name} "
                "places.",
            )
        if fortified is None:
            self.add_error(
                "fortified_condition",
                f"{place.name} needs a Fortified condition: choose one, or clear the place "
                "condition.",
            )
            return
        faults = _fortified_condition_faults(fortified, place)
        if faults:
            self.add_error(
                "fortified_condition",
                f"{fortified.name} cannot be a Fortified condition: {_join_clauses(faults)}.",
            )
        other = (
            AffinityInteraction.objects.filter(fortified_condition_id=fortified.pk)
            .exclude(pk=self.instance.pk)
            .select_related("source_affinity", "environment_affinity")
            .first()
        )
        if other is not None:
            self.add_error(
                "fortified_condition",
                f"{fortified.name} is already the Fortified condition of the pairing for "
                f"{other.source_affinity.name} casters in {other.environment_affinity.name} "
                "places.",
            )


@admin.register(AffinityInteraction)
class AffinityInteractionAdmin(admin.ModelAdmin):
    form = AffinityInteractionAdminForm
    list_display = [
        "source_affinity",
        "environment_affinity",
        "valence",
        "kind",
        "aggressor",
        "severity_multiplier",
        "conversion_type",
        "conversion_multiplier",
    ]
    list_filter = ["valence", "kind", "conversion_type"]
    raw_id_fields = ["source_affinity", "environment_affinity"]
    autocomplete_fields = ["place_condition", "fortified_condition", "harm_condition"]

    _PLACE_FIELDS = ("place_condition", "fortified_condition", "harm_condition")

    def get_fieldsets(self, request, obj=None):
        """The pairing's own settings, then the conditions a place of it uses (#3771)."""
        fields = [f for f in self.get_fields(request, obj) if f not in self._PLACE_FIELDS]
        return [
            (None, {"fields": fields}),
            ("Place condition", {"fields": list(self._PLACE_FIELDS)}),
        ]

    # The pairing table is cached for the life of the process. A row's own save and delete
    # drop it; a bulk delete calls neither, so this does.
    def delete_queryset(self, request, queryset) -> None:
        super().delete_queryset(request, queryset)
        AffinityInteraction.objects.clear_cache()


@admin.register(EffectType)
class EffectTypeAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "base_power",
        "base_anima_cost",
        "has_power_scaling",
        "get_technique_count",
    ]
    list_filter = ["has_power_scaling"]
    search_fields = ["name"]

    @admin.display(description="Techniques")
    def get_technique_count(self, obj):
        # No prefetch — identity-mapped SharedMemoryModel; see
        # ResonanceAdmin.get_gift_count for why.
        return obj.techniques.count()


class StyleCapabilityRequirementInline(admin.TabularInline):
    """Capabilities a caster needs to work magic in this style (#2700)."""

    model = StyleCapabilityRequirement
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["capability"]


@admin.register(TechniqueStyle)
class TechniqueStyleAdmin(admin.ModelAdmin):
    """A casting style: how a caster works magic, and the skill those casts add (#5002)."""

    list_display = ["name", "skill", "get_paths"]
    list_select_related = ["skill"]
    search_fields = ["name", "description"]
    autocomplete_fields = ["skill"]
    inlines = [StyleCapabilityRequirementInline]

    def get_queryset(self, request):
        from world.classes.models import Path  # noqa: PLC0415

        return (
            super()
            .get_queryset(request)
            .prefetch_related(
                Prefetch("paths", queryset=Path.objects.all(), to_attr="cached_paths")
            )
        )

    @admin.display(description="Paths")
    def get_paths(self, obj):
        """Paths that cast in this style — the reverse of ``Path.style`` (#2700)."""
        return ", ".join(p.name for p in obj.cached_paths[:5])


class PriceComponentRequirementInline(admin.TabularInline):
    """Items a PRICE consumes on every cast that pays it (#4099).

    PRICE rows only: ``PriceComponentRequirement.clean`` refuses a row on a DESIGN
    restriction. A caster who lacks the items still casts, without the price.
    """

    model = PriceComponentRequirement
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["item_template"]
    raw_id_fields = ["min_quality_tier"]
    verbose_name = "Consumed component (PRICE only)"
    verbose_name_plural = "Consumed components (PRICE only)"


@admin.register(Restriction)
class RestrictionAdmin(admin.ModelAdmin):
    list_display = ["name", "power_bonus", "kind", "creation_point_cost", "get_effect_types"]
    list_filter = ["kind"]
    search_fields = ["name"]
    filter_horizontal = ["allowed_effect_types"]
    autocomplete_fields = ["inflicted_condition"]
    inlines = [PriceComponentRequirementInline]
    _SURROUNDINGS_FIELDS = ("surroundings_stat", "surroundings_min", "surroundings_max")

    def get_fieldsets(self, request, obj=None):
        """The default form, with the #5018 surroundings columns in their own section."""
        fields = [f for f in self.get_fields(request, obj) if f not in self._SURROUNDINGS_FIELDS]
        return [
            (None, {"fields": fields}),
            (
                "Surroundings (DESIGN only)",
                {
                    "fields": list(self._SURROUNDINGS_FIELDS),
                    "description": (
                        "A room condition this technique needs, such as wet air for a storm "
                        "technique. Unmet, the cast takes a very heavy roll penalty; it is "
                        "never refused. If the technique's own gift already draws on this "
                        "condition, it does nothing and refunds nothing."
                    ),
                },
            ),
        ]

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .prefetch_related(
                Prefetch("allowed_effect_types", to_attr="cached_allowed_effect_types")
            )
        )

    @admin.display(description="Effect Types")
    def get_effect_types(self, obj):
        return ", ".join(et.name for et in obj.cached_allowed_effect_types[:5])


@admin.register(IntensityTier)
class IntensityTierAdmin(admin.ModelAdmin):
    list_display = ["name", "threshold", "control_modifier"]
    ordering = ["threshold"]
    search_fields = ["name", "description"]


class TechniqueCapabilityGrantInline(admin.TabularInline):
    """What one cast of the technique can do (#5503, ADR-5503).

    Knowing the technique gives none of it: an action the grant opens casts the
    technique, and the cast's power sets the value. A capability that should last
    past the use is authored as an applied condition carrying a
    ``ConditionCapabilityEffect``; a species-wide one is the species grant's
    benefit condition.
    """

    model = TechniqueCapabilityGrant
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["capability"]
    verbose_name = "Capability grant (what one cast does)"
    verbose_name_plural = "Capability grants (what one cast does)"


class TechniqueAppliedConditionInline(admin.TabularInline):
    """Applied-condition payload rows on the Technique admin (#3682).

    The technique's primary cast payload and, until now, the one authorable
    only by someone willing to write SQL: ``TechniqueAppliedCondition`` carries
    the ``target_kind`` that ``derive_target_relationship`` reads to decide who
    a technique may be aimed at, plus the success thresholds and severity
    scaling that ``compute_severity`` turns into the condition's magnitude.
    """

    model = TechniqueAppliedCondition
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["condition"]


class TechniqueDamageProfileInline(admin.TabularInline):
    """Damage payload rows on the Technique admin (#3682).

    Deliberately inline-only: ``TechniqueDamageProfile`` carries no standalone
    ``@admin.register``, and the authoring-relations panel's neighbour links
    depend on that (``test_admin_link_omitted_for_unregistered_neighbor_model``).
    A damage row has no meaning apart from its technique, so the technique page
    is the whole of its authoring surface.
    """

    model = TechniqueDamageProfile
    extra = 1
    autocomplete_fields = ["damage_type"]


@admin.register(TechniqueRemovedCondition)
class TechniqueRemovedConditionAdmin(admin.ModelAdmin):
    """Dispel/cleanse payload rows (#1585) — also editable inline on Technique."""

    list_display = [
        "technique",
        "condition",
        "target_kind",
        "minimum_success_level",
        "remove_all_stacks",
    ]
    list_filter = ["target_kind", "remove_all_stacks"]
    search_fields = ["technique__name", "condition__name"]
    autocomplete_fields = ["technique", "condition"]

    def save_model(self, request, obj, form, change):
        """Invalidate the owning technique's caches (#3712).

        The identical edit made through the Technique page's inline invalidates
        correctly (``TechniqueAdmin.save_related``); made here it did not, so the
        same change had two different outcomes depending on which page staff
        used. Techniques are SharedMemoryModels, so the stale ``cached_*``
        payload lists answer every later read in the process, and the tuning
        corpus keys on the catalog revision this also bumps.
        """
        super().save_model(request, obj, form, change)
        invalidate_technique_payload_caches(obj.technique)

    def delete_model(self, request, obj):
        """Removing a dispel row changes the summary as much as adding one."""
        technique = obj.technique
        super().delete_model(request, obj)
        invalidate_technique_payload_caches(technique)

    def delete_queryset(self, request, queryset):
        """The changelist's bulk-delete action bypasses ``delete_model``."""
        techniques = list({row.technique for row in queryset.select_related("technique")})
        super().delete_queryset(request, queryset)
        for technique in techniques:
            invalidate_technique_payload_caches(technique)


class TechniqueRemovedConditionInline(admin.TabularInline):
    """Inline dispel payload rows on the Technique admin (#1585)."""

    model = TechniqueRemovedCondition
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["condition"]


class TechniqueTreatmentInline(admin.TabularInline):
    """Inline treatment payload rows on the Technique admin (#2668)."""

    model = TechniqueTreatment
    formset = OneRowPerFormSet
    extra = 1


class TechniqueMoraleEffectInline(admin.TabularInline):
    """The morale a technique removes from each enemy opponent it hits (#4619).

    Amount removed = base_morale + morale_intensity_multiplier * intensity
    + morale_per_extra_sl * (success levels above the minimum), by
    ``AbstractMoraleEffect.compute_morale``. One row per technique; a row that
    removes no morale is refused by the model's ``clean``.
    """

    model = TechniqueMoraleEffect
    extra = 1
    max_num = 1
    fields = [
        "minimum_success_level",
        "base_morale",
        "morale_intensity_multiplier",
        "morale_per_extra_sl",
    ]
    verbose_name = "Morale effect"
    verbose_name_plural = "Morale effect"


class TechniqueFunctionTagInline(admin.TabularInline):
    """Inline fine-grained function labels on the Technique admin (#2443)."""

    model = TechniqueFunctionTag
    formset = OneRowPerFormSet
    extra = 1


class TechniqueManifestOptionInline(admin.TabularInline):
    """Entities this technique can manifest in a fight (#4118)."""

    model = TechniqueManifestOption
    extra = 0
    autocomplete_fields = ["being", "archetype", "threat_pool"]


#: Query-string values for TechniqueAuthoringGapFilter's three gap kinds. Public because
#: the Required content dashboard links into the filtered changelist (#4545).
GAP_UNDERSPECIFIED = "underspecified"
GAP_AMBIGUOUS = "ambiguous"
GAP_NOT_CASTABLE = "not_castable"


class TechniqueAuthoringGapFilter(admin.SimpleListFilter):
    """Find techniques whose authored effect data can't be read back (#2898).

    The player-facing half of #2898 renders these gaps as "not yet catalogued";
    this is how the people who author the content find them. Membership is
    computed in Python via ``technique_effect_authoring_gaps`` — the ambiguity
    test compares distinct ``target_kind`` values across two relations, which is
    not worth an annotation for an admin filter over a catalog this size.
    """

    title = "authoring gap"
    parameter_name = "authoring_gap"

    #: Which ``TechniqueAuthoringGap`` flag each Python-computed value selects on.
    _GAP_ATTRS = {
        GAP_UNDERSPECIFIED: "is_underspecified",
        GAP_AMBIGUOUS: "relationship_is_ambiguous",
    }

    #: Django passes both hook arguments positionally, so the leading underscores
    #: mark them unused without needing a suppression.
    def lookups(self, _request, _model_admin):
        return [
            (GAP_UNDERSPECIFIED, "No effects authored"),
            (GAP_AMBIGUOUS, "Mixed targeting (relationship is a guess)"),
            (GAP_NOT_CASTABLE, "No cast template (not castable standalone)"),
        ]

    def queryset(self, _request, queryset):
        value = self.value()
        # Cast linkage is a column, so it filters in SQL rather than through the
        # Python sweep (#3682). It is also deliberately not a
        # ``TechniqueAuthoringGap`` member: cast readiness is its own policy
        # gate, while the gap audit covers effect-authoring data.
        if value == GAP_NOT_CASTABLE:
            return queryset.filter(action_template__isnull=True)
        attr = self._GAP_ATTRS.get(value)
        if attr is None:
            return queryset
        gaps = technique_effect_authoring_gaps()
        pks = [gap.technique_id for gap in gaps if getattr(gap, attr)]
        return queryset.filter(pk__in=pks)


@admin.action(description="Wire selected techniques to the shared Technique Cast")
def wire_technique_cast_templates(modeladmin, request, queryset):  # type: ignore[no-untyped-def]
    """Give selected unfinished techniques the shared standalone cast template.

    Staff choose the rows through the ``No cast template`` filter; the action
    only updates rows that are still missing a template and invalidates each
    affected technique's shared-memory payload caches.
    """
    from world.magic.seeds_cast import get_standalone_cast_template  # noqa: PLC0415

    techniques = list(queryset.filter(action_template__isnull=True))
    if not techniques:
        modeladmin.message_user(request, "No selected techniques need a cast template.")
        return

    template = get_standalone_cast_template()
    Technique.objects.filter(pk__in=[technique.pk for technique in techniques]).update_with_reason(
        reason="issue #3817: intentional atomic write",
        action_template_id=template.pk,
    )
    for technique in techniques:
        technique.action_template_id = template.pk
        invalidate_technique_payload_caches(technique)
    # Bulk update bypasses Evennia's identity map; discard any other stale
    # Technique instances that may still carry a null action_template_id.
    Technique.flush_instance_cache()
    modeladmin.message_user(
        request,
        f"Wired {len(techniques)} technique(s) to the shared Technique Cast template.",
    )


@admin.register(Technique)
class TechniqueAdmin(admin.ModelAdmin):
    actions = [wire_technique_cast_templates]
    list_display = [
        "name",
        "gift",
        "effect_type",
        "level",
        "get_tier",
        "intensity",
        "control",
        "anima_cost",
        "archetype_alignment",
        "is_ultimate",
        "get_relationship",
        "get_authoring_gap",
    ]
    # has_perceptible_effect: True for nearly every technique, so filtering is how
    # staff find the handful of imperceptible workings to audit them (#2734).
    list_filter = [
        "effect_type",
        "gift",
        "archetype_alignment",
        "is_ultimate",
        "has_perceptible_effect",
        TechniqueAuthoringGapFilter,
    ]
    filter_horizontal = ["restrictions", "target_prerequisites", "properties"]
    search_fields = ["name", "description"]
    readonly_fields = ["get_tier", "get_effect_summary", "get_carried_property"]
    autocomplete_fields = ["creator", "effect_type", "gift", "skill", "crit_pool"]
    list_select_related = ["gift", "effect_type"]
    inlines = [
        TechniqueAppliedConditionInline,
        TechniqueDamageProfileInline,
        TechniqueCapabilityGrantInline,
        TechniqueRemovedConditionInline,
        TechniqueTreatmentInline,
        TechniqueMoraleEffectInline,
        TechniqueFunctionTagInline,
        TechniqueManifestOptionInline,
    ]

    def get_changeform_initial_data(self, request):
        """A new technique starts with the shared Technique Cast template, so it can be cast
        (#5640). A page load makes no row, so nothing is chosen while the template is missing."""
        from actions.models import ActionTemplate  # noqa: PLC0415
        from world.magic.seeds_cast import TECHNIQUE_CAST_TEMPLATE_NAME  # noqa: PLC0415

        initial = super().get_changeform_initial_data(request)
        template = ActionTemplate.objects.filter(name=TECHNIQUE_CAST_TEMPLATE_NAME).first()
        if template is not None:
            initial.setdefault("action_template", template.pk)
        return initial

    def get_queryset(self, request):
        """Prefetch every payload table the Gap/Targets columns read (#3682).

        ``get_authoring_gap`` and ``get_relationship`` both walk the derived
        effect summary, which reads every payload family (grants, applied and
        removed conditions, damage, treatments, morale). Without this the
        changelist paid one query per family per row; the ``to_attr`` names are the
        ``cached_*`` properties those derivations read, so the prefetched rows
        are what answers them (and cannot go stale against the identity map,
        #2728).
        """
        return (
            super()
            .get_queryset(request)
            .prefetch_related(*technique_payload_prefetches(include_condition_diagnostics=True))
        )

    @admin.display(description="Tier")
    def get_tier(self, obj: Technique) -> int:
        return obj.tier

    @admin.display(description="Property carried from its gift's substance")
    def get_carried_property(self, obj: Technique) -> str:
        """The property every technique of this gift carries, read as the cast reads it (#5125).

        It is not a stored mark, so the Properties widget cannot remove it. Shows "None" for a
        technique whose gift has no substance (or is minor), and for one not yet saved.
        """
        from world.magic.services.technique_marks import (  # noqa: PLC0415
            substance_property_ids_by_technique,
        )
        from world.mechanics.models import Property  # noqa: PLC0415

        property_id = (
            substance_property_ids_by_technique([obj.pk]).get(obj.pk)
            if obj.pk is not None
            else None
        )
        name = Property.objects.get(pk=property_id).name if property_id is not None else "None"
        return format_html(
            '{}<div class="help">{}</div>',
            name,
            "Every technique of this gift carries it. "
            "It is not stored here and cannot be unticked.",
        )

    @admin.display(description="Targets")
    def get_relationship(self, obj: Technique) -> str:
        """The relationship the cast gate derives from this technique's payload rows."""
        return obj.cached_effect_summary["relationship"]

    @admin.display(description="Gap")
    def get_authoring_gap(self, obj: Technique) -> str:
        """Flag the states where the derived effect can't be trusted (#2898, #3682).

        "no cast template" marks an unfinished technique. Every technique must
        be activatable; capability grants are standing possession but do not
        create a standing-only exception to the cast readiness rule.
        """
        gaps = []
        if obj.cached_effect_summary["is_underspecified"]:
            gaps.append("no effects authored")
        if technique_relationship_is_ambiguous(obj):
            gaps.append("mixed targeting")
        if technique_is_not_castable_standalone(obj):
            gaps.append("no cast template")

        # A condition FK proves only that the named template exists. Show each
        # applied/removed condition here so an empty template is never mistaken
        # for a fully specified mechanic, while recognized and custom wiring are
        # kept distinct by the shared inspector (#3715).
        gaps.extend(
            f"applies {inspect_condition_template(row.condition).as_text()}"
            for row in obj.cached_condition_applications
        )
        gaps.extend(
            f"removes {inspect_condition_template(row.condition).as_text()}"
            for row in obj.cached_removed_conditions
        )
        return ", ".join(gaps) or "—"

    @admin.display(description="What this does")
    def get_effect_summary(self, obj: Technique) -> str:
        """The same plain-words line players read on every surface."""
        return obj.cached_effect_summary["summary"]

    def save_related(self, request, form, formsets, change):
        """Rebuild the derived effect caches after an inline payload edit (#2898).

        Techniques are SharedMemoryModels, so the instance that answered a display
        question earlier in the process keeps that answer until told otherwise —
        an admin edit to a capability grant or removal row would otherwise leave
        every surface showing the pre-edit summary.
        """
        super().save_related(request, form, formsets, change)
        invalidate_technique_payload_caches(form.instance)
        # #4594: the size check warns, never refuses, when a buff's authored size does
        # not match how the technique spends its power.
        for warning in applied_condition_size_warnings(form.instance):
            self.message_user(request, warning, messages.WARNING)


class CharacterAuraShareInline(admin.TabularInline):
    """Read-only: shares are written only by set_aura_shares, which keeps the sum at 100."""

    model = CharacterAuraShare
    formset = OneRowPerFormSet
    extra = 0
    max_num = 0
    can_delete = False
    readonly_fields = ["affinity", "percent"]


@admin.register(CharacterAura)
class CharacterAuraAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character"]
    list_display = ["character", "get_dominant"]
    inlines = [CharacterAuraShareInline]
    list_filter = ["updated_at"]
    search_fields = ["character__character__db_key"]
    readonly_fields = ["updated_at", "glimpse_state"]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related(aura_shares_prefetch())

    @admin.display(description="Dominant")
    def get_dominant(self, obj):
        return obj.dominant_affinity.name if obj.cached_shares else ""

    def save_model(self, request, obj, form, change):
        """Keep the glimpse_state cache truthful after an admin prose/tag edit (#2427).

        ``glimpse_state`` is service-maintained (see the model field's help_text);
        editing ``glimpse_story`` here would otherwise desync the cache from the
        prose it's supposed to reflect. A prose edit is versioned like every other prose
        field (#4224): the earlier text comes from ``form.initial``, since the identity map
        has already put the new text on the instance.
        """
        from world.character_sheets.services import (  # noqa: PLC0415
            ensure_true_profile,
            update_profile_text,
        )
        from world.character_sheets.types import ProfileTextField  # noqa: PLC0415

        prose_changed = change and "glimpse_story" in form.changed_data  # noqa: STRING_LITERAL - admin form field name
        previous = (form.initial.get("glimpse_story") or "") if prose_changed else ""
        super().save_model(request, obj, form, change)
        if prose_changed:
            update_profile_text(
                ensure_true_profile(obj.character),
                ProfileTextField.GLIMPSE,
                obj.glimpse_story,
                edited_by=request.user,
                previous_text=previous,
            )
        else:
            refresh_glimpse_state(obj)


class GlimpseTagOfferFormSet(DistinctionOfferFormSetMixin, BaseInlineFormSet):
    """Rejects the same distinction offered twice on one tag (#3675 review Important 2/minor 2).

    The check itself is the shared ``DistinctionOfferFormSetMixin``
    (#3675 Task 10 review, promoted alongside the Upbringing Builder's
    identical ``_OfferBaseFormSet``) - this class only names the owner noun.
    """

    owner_noun = "tag"

    def clean(self):
        """An answer gives one card (#5292), so one active line.

        The model's own ``clean`` looks at the saved rows; two rows added on this page
        in one save are both new to it, so the page counts them itself.
        """
        super().clean()
        active = [
            form
            for form in self.forms
            if hasattr(form, "cleaned_data")
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("is_active")
        ]
        if len(active) > 1:
            one_card = "An answer gives one card."
            raise forms.ValidationError(one_card)


class GlimpseTagOfferForm(forms.ModelForm):
    """One "what it offers" row on a Glimpse tag's own change form (#3675).

    ``chapter`` is forced to GLIMPSE here and never shown as a select - the
    row exists because it hangs off this tag, so which chapter it belongs to
    is not a choice an author makes on this page (mirrors the Distinction
    Builder's own per-chapter opener, just fixed to one value instead of
    picked). ``glimpse_tag`` itself needs no forcing here: Django's own
    ``BaseInlineFormSet._construct_form`` stamps the parent's pk onto a new
    row's fk attribute before validation runs, the same plumbing every
    admin inline relies on.
    """

    class Meta:
        model = DistinctionOffer
        # No ``arrives_as``: a Glimpse card always comes free with its answer (#5292),
        # and the model sets that on save.
        fields = ["distinction", "name", "player_line", "sort_order", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.chapter = OfferChapter.GLIMPSE
        self.instance.arrives_as = OfferArrival.BUNDLED

    def _post_clean(self):
        """Show the model's refusals about the answer on the row itself (#5292).

        ``DistinctionOffer.clean`` keys them to ``glimpse_tag``, which on this page is
        the inline's hidden parent key: a tabular inline draws no error for a hidden
        field, so the page said "Please correct the error below" over nothing.
        """
        super()._post_clean()
        about_the_answer = self._errors.pop("glimpse_tag", None) if self._errors else None  # noqa: STRING_LITERAL - form field name
        if about_the_answer:
            self.add_error(None, list(about_the_answer))


class DistinctionOfferInline(admin.TabularInline):
    """ "The card it gives" on a Glimpse tag's own page (#3675, #5292): the one card
    that comes free with this answer. A stock admin inline, not a new builder - the tag's own
    change form already carries this table, matching how a Distinction's
    Lineage offers are also editable from the Upbringing Builder's own answer
    row (either side can add one).
    """

    model = DistinctionOffer
    fk_name = "glimpse_tag"
    form = GlimpseTagOfferForm
    formset = GlimpseTagOfferFormSet
    fields = [
        "distinction",
        "arrival",
        "name",
        "player_line",
        # No sort order: an answer gives one card, so there is nothing to order (#5292).
        "is_active",
        "builder_link",
    ]
    readonly_fields = ["arrival", "builder_link"]
    autocomplete_fields = ["distinction"]
    extra = 1
    max_num = 1
    # With one row at most the admin heads the table with the singular name.
    verbose_name = "the card it gives"
    verbose_name_plural = "the card it gives"

    @admin.display(description="Arrives")
    def arrival(self, obj: DistinctionOffer) -> str:
        """How a Glimpse card arrives: stated, never chosen (#5292)."""
        # A new row has not been saved yet; the model sets bundled when it is.
        arrival = OfferArrival(obj.arrives_as) if obj.pk else OfferArrival.BUNDLED
        return arrival.label

    @admin.display(description="")
    def builder_link(self, obj: DistinctionOffer) -> str:
        """A saved row's link to its Distinction's own Builder page (#3675 review Important 2).

        ``help_text`` set in ``GlimpseTagOfferForm.__init__`` was tried first and
        does not reach the page: a ``TabularInline`` renders each column's help
        text once, off the formset's own ``empty_form`` - a per-instance value
        set in a bound form's ``__init__`` never shows for a saved row. A
        ``readonly_fields`` callable column is the admin-native way to render
        one link per row instead.
        """
        if not obj.pk or not obj.distinction_id:
            return ""
        from web.admin.authoring.links import builder_url  # noqa: PLC0415

        url = builder_url(obj.distinction)
        if not url:
            return ""
        return format_html('<a href="{}">open</a>', url)


@admin.register(GlimpseTag)
class GlimpseTagAdmin(admin.ModelAdmin):
    """Guided glimpse tag catalog (#2427) — lore-repo content model."""

    list_display = ["name", "axis", "affinity", "sort_order", "stands_alone", "is_active"]
    list_filter = ["axis", "is_active", "stands_alone", "affinity"]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ("name",)}
    filter_horizontal = ["paths"]
    autocomplete_fields = ["affinity"]
    inlines = [DistinctionOfferInline]
    change_form_template = "admin/magic/glimpsetag/change_form.html"

    def render_change_form(  # noqa: PLR0913
        self, request, context, add=False, change=False, form_url="", obj=None
    ):
        """Injects the "how it reads to a player" preview (#3675).

        The six-argument signature matches ``ModelAdmin.render_change_form``'s
        own (PLR0913 noqa'd rather than trimmed) - overriding it means keeping
        every parameter Django itself declares.

        Runs for both add and change so the template's include always has a
        ``preview`` variable - an unsaved tag has no offers yet, so this is
        ``None`` on the add page, and the shared fragment already renders its
        own "add an active offer" line for that case.
        """
        from web.admin.authoring.offers import preview_from_offers  # noqa: PLC0415

        preview = None
        if obj is not None and obj.pk:
            # obj.offers is a PrunedCachedProperty (ADR-0298) - already
            # active-only, select_related("distinction"), ordered.
            preview = preview_from_offers(obj.offers)
        context["offer_preview"] = preview
        return super().render_change_form(
            request, context, add=add, change=change, form_url=form_url, obj=obj
        )


@admin.action(description="Staff grant resonance to this row")
def grant_resonance_action(modeladmin, request, queryset):  # type: ignore[no-untyped-def]  # noqa: ARG001
    """Admin action: grant each selected row 1 resonance via STAFF_GRANT.

    Quick form-less grant. For nuanced grants (custom amount / reason) use
    a proper Django admin intermediate page — future enhancement.
    """
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415

    for cr in queryset:
        grant_resonance(
            cr.character_sheet,
            cr.resonance,
            1,
            source=GainSource.STAFF_GRANT,
            staff_account=request.user,
        )


@admin.register(CharacterResonance)
class CharacterResonanceAdmin(admin.ModelAdmin):
    list_display = [
        "character_sheet",
        "resonance",
        "balance",
        "lifetime_earned",
        "claimed_at",
    ]
    search_fields = ["character_sheet__character__db_key", "resonance__name"]
    autocomplete_fields = ["character_sheet", "resonance"]
    list_select_related = [
        "character_sheet",
        "character_sheet__character",
        "resonance",
        "resonance__affinity",
    ]
    actions = [grant_resonance_action]


class GiftChildInline(admin.TabularInline):
    """Read-only: gifts hanging beneath this one in the lineage (#2891, ADR-0192)."""

    model = Gift
    fk_name = "parent"
    fields = ["name", "kind"]
    readonly_fields = ["name", "kind"]
    extra = 0
    can_delete = False
    verbose_name = "Child gift (lineage)"
    verbose_name_plural = "Child gifts (lineage)"

    def has_add_permission(self, request, obj=None):  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None):  # noqa: ARG002
        return False


class GiftAdminForm(forms.ModelForm):
    """Validates a gift's ultimates (#4118): minor gifts only, and its own techniques."""

    class Meta:
        model = Gift
        fields = [
            "name",
            "description",
            "kind",
            "parent",
            "creator",
            "codex_entry",
            "style",
            "natural_weapon_template",
            "substance",
            "resonances",
            "ultimate_techniques",
        ]
        help_texts = {
            "substance": (
                "The one substance this Gift perceives and controls. Child Gifts inherit it "
                "unless they name their own. Minor Gifts have no substance."
            ),
        }

    def clean(self) -> dict:
        cleaned = super().clean()
        if cleaned.get("substance") is not None and cleaned.get("kind") == GiftKind.MINOR:
            self.add_error("substance", "A minor gift has no substance; clear it.")
        ultimates = list(cleaned.get("ultimate_techniques") or [])
        if not ultimates:
            return cleaned
        if cleaned.get("kind") != GiftKind.MINOR:
            raise ValidationError(
                {"ultimate_techniques": "Only a minor gift carries ultimates here."}
            )
        if any(technique.gift_id != self.instance.pk for technique in ultimates):
            raise ValidationError(
                {"ultimate_techniques": "Every ultimate must belong to this gift."}
            )
        return cleaned


@admin.register(Gift)
class GiftAdmin(admin.ModelAdmin):
    form = GiftAdminForm
    autocomplete_fields = ["creator", "parent", "substance"]
    list_display = ["name", "kind", "parent", "get_technique_count"]
    list_filter = ["kind"]
    search_fields = ["name", "description"]
    filter_horizontal = ["resonances", "ultimate_techniques"]
    readonly_fields = ["get_grant_sources"]
    inlines = [GiftChildInline]

    @admin.display(description="Techniques")
    def get_technique_count(self, obj):
        # No prefetch — identity-mapped SharedMemoryModel; see
        # ResonanceAdmin.get_gift_count for why.
        return obj.techniques.count()

    @admin.display(description="Grant sources (who grants this gift, and how it's learned)")
    def get_grant_sources(self, obj: Gift) -> str:
        if not obj.pk:
            return "-"
        paths = ", ".join(g.path.name for g in obj.path_grants.select_related("path"))
        traditions = ", ".join(
            g.tradition.name for g in obj.tradition_grants.select_related("tradition")
        )
        species = ", ".join(g.species.name for g in obj.species_grants.select_related("species"))
        parts = []
        if paths:
            parts.append(f"Paths: {paths}")
        if traditions:
            parts.append(f"Traditions: {traditions}")
        if species:
            parts.append(f"Species: {species}")
        unlock = obj.gift_unlocks.first()
        if unlock:
            parts.append(f"GiftUnlock: xp_cost={unlock.xp_cost}")
        elif obj.kind == GiftKind.MINOR:
            parts.append(
                "No GiftUnlock authored — not directly player-learnable; "
                "reachable only via a Path/Tradition/Species grant above."
            )
        return "; ".join(parts) or "No authored grant sources found."


class SubstanceRelationRowForm(forms.Form):
    """One relationship row on the substance page: the other substance and the kind (#5125)."""

    other = forms.ModelChoiceField(
        queryset=Substance.objects.order_by("name"), label="Other substance"
    )
    kind = forms.ChoiceField(
        choices=[("", "---------"), *SubstanceRelationKind.choices], label="Kind"
    )

    def __init__(self, *args, substance: Substance | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        if substance is not None and substance.pk:
            self.fields["other"].queryset = Substance.objects.exclude(pk=substance.pk).order_by(
                "name"
            )


class BaseSubstanceRelationFormSet(forms.BaseFormSet):
    """The relationship rows, read from both sides of each stored pair (#5125).

    A relation is stored once, lower substance id first, so a stock model inline would show it
    under one substance only. This formset binds no model instance: its rows are built from
    ``relation_kinds_for`` and ``SubstanceAdmin.save_related`` writes the whole set through
    ``set_substance_relations``, so a refused save touches no shared row.
    """

    def clean(self) -> None:
        if any(self.errors):
            return
        seen: set[int] = set()
        for form in self.forms:
            if self._should_delete_form(form) or not form.cleaned_data:
                continue
            other = form.cleaned_data["other"]
            if other.pk in seen:
                msg = f"{other.name} is listed twice; keep one row for it."
                raise ValidationError(msg)
            seen.add(other.pk)

    def related_and_opposed(self) -> tuple[list[Substance], list[Substance]]:
        """The substances the kept rows name, split by kind."""
        related: list[Substance] = []
        opposed: list[Substance] = []
        for form in self.forms:
            if self._should_delete_form(form) or not form.cleaned_data:
                continue
            is_related = form.cleaned_data["kind"] == SubstanceRelationKind.RELATED
            target = related if is_related else opposed
            target.append(form.cleaned_data["other"])
        return related, opposed


SubstanceRelationFormSet = forms.formset_factory(
    SubstanceRelationRowForm,
    formset=BaseSubstanceRelationFormSet,
    extra=1,
    can_delete=True,
)

#: The relationship rows' formset prefix; the change-form template and tests post it.
SUBSTANCE_RELATIONS_PREFIX = "relations"


class SubstanceAdminForm(forms.ModelForm):
    """One substance, its harvest item and its relationship rows (#5125).

    ``harvest_item`` names the ``ItemTemplate`` whose ``primum_substance`` is this substance; the
    data stays on the item template and ``SubstanceAdmin.save_related`` moves it. The
    relationship rows are a plain formset (``relations``) drawn under the fields, as the
    approved demo lays them out.
    """

    harvest_item = forms.ModelChoiceField(
        queryset=ItemTemplate.objects.order_by("name"),
        required=False,
        label="Item created by harvesting",
        help_text="The item template a harvest of this substance makes.",
    )

    class Meta:
        model = Substance
        fields = [
            "name",
            "stat_key",
            "direction",
            "property",
        ]
        labels = {
            "name": "Name",
            "stat_key": "Which room condition feeds it",
            "direction": "Stronger when it is",
            "property": "Property added to every technique of this gift",
        }
        help_texts = {
            "name": "What the cast card and the roll breakdown call it.",
            "stat_key": "Picked from the room conditions the game already tracks.",
            "property": (
                "Every technique of a major gift that works this substance carries this "
                "property, and anything that affects the property affects the technique. "
                "Minor gifts have no substance, so their techniques carry none."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        initial_rows: list[dict[str, object]] = []
        if self.instance.pk:
            self.initial["harvest_item"] = (
                ItemTemplate.objects.filter(primum_substance=self.instance)
                .values_list("pk", flat=True)
                .first()
            )
            kinds = relation_kinds_for(self.instance)
            others = Substance.objects.filter(pk__in=kinds).order_by("name")
            initial_rows = [{"other": other.pk, "kind": kinds[other.pk]} for other in others]
        self.relations = SubstanceRelationFormSet(
            data=self.data if self.is_bound else None,
            prefix=SUBSTANCE_RELATIONS_PREFIX,
            initial=initial_rows,
            form_kwargs={"substance": self.instance},
        )

    def clean_harvest_item(self) -> ItemTemplate | None:
        template = self.cleaned_data.get("harvest_item")
        if (
            template is not None
            and template.primum_substance_id is not None
            and template.primum_substance_id != self.instance.pk
        ):
            msg = f"{template.name} is already the harvest item of {template.primum_substance}."
            raise ValidationError(msg)
        return template

    def clean(self) -> dict:
        cleaned = super().clean()
        if not self.relations.is_valid():
            self.add_error(None, "Correct the relationships below.")
        return cleaned


@admin.register(Substance)
class SubstanceAdmin(admin.ModelAdmin):
    """The shared list of substances a major gift can work through (#5125)."""

    form = SubstanceAdminForm
    change_form_template = "admin/magic/substance/change_form.html"
    list_display = ["name", "stat_key", "direction", "property"]
    list_filter = ["stat_key"]
    search_fields = ["name"]
    autocomplete_fields = ["property"]
    fields = [
        "name",
        "stat_key",
        "direction",
        "property",
        "harvest_item",
    ]

    class Media:
        # Django's own inline media order: inlines.js needs jQuery and jquery.init.js first.
        extra = "" if settings.DEBUG else ".min"
        js = [
            f"admin/js/vendor/jquery/jquery{extra}.js",
            "admin/js/jquery.init.js",
            "admin/js/inlines.js",
        ]

    def save_related(self, request, form, formsets, change) -> None:
        super().save_related(request, form, formsets, change)
        substance = form.instance
        harvest_item = form.cleaned_data.get("harvest_item")
        stale = [
            template
            for template in ItemTemplate.objects.filter(primum_substance=substance)
            if template != harvest_item
        ]
        relation_rows = list(
            SubstanceRelation.objects.filter(Q(substance_a=substance) | Q(substance_b=substance))
        )
        keep_for_this_admin_post(*stale, *relation_rows, harvest_item)
        for template in stale:
            template.primum_substance = None
            template.save(update_fields=["primum_substance"])
        if harvest_item is not None and harvest_item.primum_substance_id != substance.pk:
            harvest_item.primum_substance = substance
            harvest_item.save(update_fields=["primum_substance"])
        related, opposed = form.relations.related_and_opposed()
        set_substance_relations(substance, related=related, opposed=opposed)


@admin.register(CharacterGift)
class CharacterGiftAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character"]
    list_display = ["character", "gift", "acquired_at"]
    list_filter = ["gift"]
    search_fields = ["character__character__db_key", "gift__name"]
    date_hierarchy = "acquired_at"

    # Removing a gift takes its natural weapon with it (#4898), from either delete button.
    def delete_model(self, request, obj: CharacterGift) -> None:
        from world.items.services.natural_weapons import deprovision_natural_weapon  # noqa: PLC0415

        deprovision_natural_weapon(obj.character, obj.gift)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset) -> None:
        from world.items.services.natural_weapons import deprovision_natural_weapon  # noqa: PLC0415

        for row in queryset.select_related("character", "gift"):
            deprovision_natural_weapon(row.character, row.gift)
        super().delete_queryset(request, queryset)


class TraditionCodexGrantInline(admin.TabularInline):
    model = TraditionCodexGrant
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["entry"]


def refuse_other_gifts_techniques(form: forms.ModelForm, field: str, label: str) -> None:
    """Put an error on ``field`` when a submitted technique is not the submitted gift's.

    The check is on the form, not in the grant model's ``clean()`` (#5958). A model's
    ``clean()`` runs before the form writes its many-to-many picks, so there it can
    only read the techniques of the last save, which belong to the old gift.
    """
    gift = form.cleaned_data.get("gift")
    techniques = form.cleaned_data.get(field)
    if gift is None or not techniques:
        return
    if any(technique.gift_id != gift.pk for technique in techniques):
        form.add_error(field, f"Every {label} must belong to this gift.")


class TraditionGiftGrantAdminForm(forms.ModelForm):
    """Refuses a special technique that is not one of the row's gift (#5958)."""

    class Meta:
        model = TraditionGiftGrant
        fields = "__all__"  # noqa: DJ007 - admin form mirrors the model

    def clean(self) -> dict:
        cleaned = super().clean()
        refuse_other_gifts_techniques(self, "special_techniques", "special technique")
        return cleaned


class TraditionGiftGrantFormSet(OneRowPerFormSet):
    """Names the doubled gift and says where its techniques go (#4380)."""

    duplicate_hint = (
        "A tradition favors each gift on one row; pick every special technique it "
        "keeps from that gift there."
    )


class TraditionGiftGrantInline(admin.StackedInline):
    """Gifts this tradition favors (sibling of TraditionCodexGrantInline above).

    Any tradition may teach any major gift (#4659); a row here marks one its teachers
    are better at, and carries the techniques it keeps for its own members.

    One block per gift, with the gift's special techniques picked on that block.
    Stacked rather than tabular because the technique picker is the two-column
    ``filter_horizontal`` widget the standalone ``TraditionGiftGrantAdmin`` uses:
    the tabular row's bare multi-select needs ctrl-click to pick a second
    technique, which is how a tradition ended up with one row per technique and
    the same gift twice (#4380).
    """

    model = TraditionGiftGrant
    form = TraditionGiftGrantAdminForm
    formset = TraditionGiftGrantFormSet
    verbose_name = "favored gift"
    verbose_name_plural = "favored gifts"
    extra = 1
    autocomplete_fields = ["gift"]
    filter_horizontal = ["special_techniques"]


@admin.register(Tradition)
class TraditionAdmin(GrantReachOnSaveMixin, admin.ModelAdmin):
    list_display = ["name", "is_active", "sort_order", "get_member_count"]
    list_filter = ["is_active"]
    search_fields = ["name", "description"]
    list_editable = ["sort_order", "is_active"]
    filter_horizontal = ["favored_affinities", "taught_skills"]
    inlines = [TraditionCodexGrantInline, TraditionGiftGrantInline]

    @admin.display(description="Current members")
    def get_member_count(self, obj):
        return obj.character_traditions.filter(left_at__isnull=True).count()


@admin.register(TraditionGiftGrant)
class TraditionGiftGrantAdmin(admin.ModelAdmin):
    form = TraditionGiftGrantAdminForm
    list_display = ["tradition", "gift"]
    list_filter = ["tradition", "gift"]
    search_fields = ["tradition__name", "gift__name"]
    filter_horizontal = ["special_techniques"]


class PathGiftGrantAdminForm(forms.ModelForm):
    """Validates the grant's techniques against its gift.

    Starter techniques and ultimates belong to the grant's gift, and only a major
    gift carries ultimates (#4098).
    """

    class Meta:
        model = PathGiftGrant
        fields = "__all__"  # noqa: DJ007 - admin form mirrors the model

    def clean(self) -> dict:
        cleaned = super().clean()
        refuse_other_gifts_techniques(self, "starter_techniques", "starter technique")
        gift = cleaned.get("gift")
        ultimates = list(cleaned.get("ultimate_techniques") or [])
        if gift is None or not ultimates:
            return cleaned
        if gift.kind != GiftKind.MAJOR:
            raise ValidationError({"ultimate_techniques": "Only a major gift carries ultimates."})
        if any(technique.gift_id != gift.pk for technique in ultimates):
            raise ValidationError(
                {"ultimate_techniques": "Every ultimate must belong to this gift."}
            )
        return cleaned


@admin.register(PathGiftGrant)
class PathGiftGrantAdmin(admin.ModelAdmin):
    """The techniques for each Path and Gift (#3712, #4555).

    A technique is offered only on the Paths whose ``starter_techniques`` list
    holds it: at character creation, in Academy training and on a crossing. A
    ``TraditionGiftGrant`` listing restricts it to the listing Traditions; it adds
    nothing to a Path's list (ADR-4555-A). Before #3712 only the tradition lists
    had an authoring surface, and the path lists were fixture-loaded and could
    not be edited. Mirrors ``TraditionGiftGrantAdmin`` above deliberately, so both
    lists are authored the same way.

    ``form`` refuses a starter technique or an ultimate that does not belong to the
    grant's gift (#4098, #5958).
    """

    form = PathGiftGrantAdminForm
    list_display = ["path", "gift", "get_technique_count"]
    list_filter = ["path", "gift"]
    search_fields = ["path__name", "gift__name"]
    autocomplete_fields = ["gift"]
    filter_horizontal = ["starter_techniques", "ultimate_techniques"]
    list_select_related = ["path", "gift"]

    def get_queryset(self, request):
        """Count the pool in SQL rather than fetching it for a display column."""
        return super().get_queryset(request).annotate(technique_count=Count("starter_techniques"))

    @admin.display(description="Starter techniques", ordering="technique_count")
    def get_technique_count(self, obj: PathGiftGrant) -> int:
        """An empty pool is the gap the required-content sentinel reports (#3682)."""
        return obj.technique_count


@admin.register(CharacterTradition)
class CharacterTraditionAdmin(admin.ModelAdmin):
    list_display = ["character", "tradition", "acquired_at", "left_at"]
    list_filter = ["tradition"]
    search_fields = ["character__character__db_key", "tradition__name"]
    raw_id_fields = ["character"]
    date_hierarchy = "acquired_at"


@admin.register(CharacterTechnique)
class CharacterTechniqueAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character", "price", "early_form"]
    list_display = ["character", "technique", "custom_name", "price", "acquired_at"]
    list_filter = ["technique__gift", "technique__effect_type"]
    search_fields = ["character__character__db_key", "technique__name"]
    date_hierarchy = "acquired_at"


@admin.register(KnownUltimate)
class KnownUltimateAdmin(admin.ModelAdmin):
    """Receipts of discovered ultimates (#4098). Immutable provenance, not authored."""

    list_display = ["character", "technique", "readied", "discovered_at"]
    list_filter = ["readied"]
    # character/technique match the sibling admins (CharacterTechniqueAdmin's
    # `character`); both targets' own admins carry search_fields to back the
    # autocomplete. `crossing` (AudereMajoraCrossing) has no registered admin of
    # its own, so it stays raw_id_fields - autocomplete_fields there would fail
    # Django's admin system checks (admin.E039).
    autocomplete_fields = ["character", "technique"]
    raw_id_fields = ["crossing"]


@admin.register(CharacterManifestation)
class CharacterManifestationAdmin(admin.ModelAdmin):
    """A character's chosen manifestation per technique (#4118).

    The model's clean() rejects an option the character is not bonded to.
    """

    list_display = ["character", "technique", "option", "companion", "bond_active"]
    list_select_related = [
        "character__character",
        "technique",
        "option__technique",
        "option__being",
        "option__archetype",
        "companion",
    ]
    search_fields = ["character__character__db_key", "technique__name"]
    autocomplete_fields = ["character", "technique"]
    raw_id_fields = ["option", "companion"]

    @admin.display(boolean=True, description="Bond active")
    def bond_active(self, obj: CharacterManifestation) -> bool:
        """False flags a stale row whose bond has lapsed (patronage released, etc.)."""
        return obj.bond_is_active()


@admin.register(CharacterAnima)
class CharacterAnimaAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character"]
    list_display = ["character", "current", "maximum", "last_recovery"]
    list_filter = ["last_recovery"]
    search_fields = ["character__character__db_key"]
    readonly_fields = ["last_recovery"]


class AnimaRitualPerformanceInline(admin.TabularInline):
    model = AnimaRitualPerformance
    extra = 0
    readonly_fields = ["performed_at"]


@admin.register(AnimaRitualPerformance)
class AnimaRitualPerformanceAdmin(admin.ModelAdmin):
    autocomplete_fields = ["scene", "target_character", "performer_persona", "outward_resonance"]
    list_display = [
        "ritual",
        "target_character",
        "was_successful",
        "anima_recovered",
        "performed_at",
    ]
    list_filter = ["was_successful", "performed_at"]
    date_hierarchy = "performed_at"


class MotifResonanceStyleInline(admin.TabularInline):
    model = MotifResonanceStyle
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["style"]


class MotifFacetFormSet(OneRowPerFormSet):
    """Refuses more facets on one resonance than the model's cap (#5021).

    The model's own ``clean()`` counts saved rows only, so two new rows added in one
    save could each pass it and the second would raise while saving; this counts the
    rows the save would leave.
    """

    def clean(self) -> None:
        super().clean()
        kept = [
            form
            for form in self.forms
            if form.cleaned_data
            and form.cleaned_data.get("facet")
            and not form.cleaned_data.get("DELETE")
        ]
        cap = MotifResonanceAssociation.MAX_PER_RESONANCE
        if len(kept) > cap:
            msg = f"Maximum {cap} facets per resonance."
            raise ValidationError(msg)


class MotifResonanceAssociationInline(admin.TabularInline):
    """Staff set or fix the facets a character ties to this resonance (#5021)."""

    model = MotifResonanceAssociation
    formset = MotifFacetFormSet
    extra = 1
    autocomplete_fields = ["facet"]
    verbose_name = "facet"
    verbose_name_plural = "facets"


class MotifResonanceInline(admin.TabularInline):
    model = MotifResonance
    formset = OneRowPerFormSet
    extra = 0


@admin.register(Motif)
class MotifAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character"]
    list_display = ["__str__", "character"]
    search_fields = ["character__character__db_key", "description"]
    inlines = [MotifResonanceInline]


@admin.register(MotifResonance)
class MotifResonanceAdmin(admin.ModelAdmin):
    list_display = ["__str__", "motif", "resonance", "is_from_gift"]
    list_filter = ["is_from_gift", "resonance__affinity"]
    search_fields = ["motif__character__character__db_key", "resonance__name"]
    list_select_related = ["motif", "resonance", "resonance__affinity"]
    raw_id_fields = ["motif"]
    autocomplete_fields = ["resonance"]
    inlines = [MotifResonanceStyleInline, MotifResonanceAssociationInline]


#: A merge needs a survivor and at least one duplicate.
_MERGE_MINIMUM = 2


class FacetAliasInline(admin.TabularInline):
    """The other spellings that route to this facet (#4197)."""

    model = FacetAlias
    extra = 0
    fields = ["name"]


class FacetEffectBonusInline(admin.TabularInline):
    """The maneuver effects this facet boosts while worn on a threaded facet (#4815)."""

    model = FacetEffectBonus
    formset = OneRowPerFormSet
    extra = 0
    fields = ["target", "amount_tenths"]
    autocomplete_fields = ["target"]


@admin.register(Facet)
class FacetAdmin(admin.ModelAdmin):
    """Admin for the flat Facet vocabulary.

    "Merge into..." is where a drifted vocabulary is swept (#4197): select the
    duplicates, pick the survivor on the confirmation page, and every binding
    follows while the retired names become aliases of the survivor.
    """

    list_display = ["name", "description", "alias_names"]
    search_fields = ["name", "description", "aliases__name"]
    ordering = ["name"]
    readonly_fields = ["get_connections"]
    inlines = [FacetAliasInline, FacetEffectBonusInline]
    actions = ["merge_into"]

    @admin.display(description="Connections")
    def get_connections(self, obj):
        return describe_reverse_relations(obj)

    @admin.display(description="Also spelled")
    def alias_names(self, obj: Facet) -> str:
        return ", ".join(obj.aliases.values_list("name", flat=True))

    @admin.action(description="Merge into...")
    def merge_into(self, request, queryset):  # type: ignore[no-untyped-def]
        """Two steps: the confirmation page lists what moves, then the merge runs."""
        facets = list(queryset.order_by("name"))
        if len(facets) < _MERGE_MINIMUM:
            self.message_user(request, "Select at least two facets to merge.", messages.WARNING)
            return None
        if request.POST.get("apply"):
            try:
                winner = next(f for f in facets if str(f.pk) == request.POST.get("winner"))
            except StopIteration:
                self.message_user(request, "Pick the facet that survives.", messages.ERROR)
                return None
            losers = [f for f in facets if f.pk != winner.pk]
            result = merge_facets(winner, losers)
            self.message_user(
                request,
                f"Merged {', '.join(result.retired_names)} into {winner.name}: "
                f"{result.moved} bindings moved, {result.dropped} already there.",
                messages.SUCCESS,
            )
            return None
        context = {
            **self.admin_site.each_context(request),
            "title": "Merge facets",
            "facets": [(f, describe_reverse_relations(f)) for f in facets],
            "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            "opts": self.model._meta,  # noqa: SLF001 - the admin template takes opts
        }
        return TemplateResponse(request, "admin/magic/facet/merge.html", context)


@admin.register(Reincarnation)
class ReincarnationAdmin(admin.ModelAdmin):
    list_display = ["character", "gift", "past_life_name"]
    list_filter = ["character"]
    search_fields = ["past_life_name", "character__character__db_key"]
    raw_id_fields = ["character", "gift"]


@admin.register(AudereThreshold)
class AudereThresholdAdmin(admin.ModelAdmin):
    list_display = (
        "minimum_intensity_tier",
        "minimum_warp_stage",
        "intensity_bonus",
        "anima_pool_bonus",
        "warp_multiplier",
        "audere_condition",
        "audere_majora_condition",
    )
    autocomplete_fields = ("audere_condition", "audere_majora_condition")
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "minimum_intensity_tier",
                    "minimum_warp_stage",
                    "control_per_stage_earlier",
                    "intensity_bonus",
                    "anima_pool_bonus",
                    "warp_multiplier",
                    "check_level_bonus",
                    "surge_manifestation_text",
                )
            },
        ),
        (
            "The fight's own intensity",
            {
                "fields": (
                    "minimum_fight_intensity",
                    "episode_climax_intensity",
                    "chapter_climax_intensity",
                    "story_climax_intensity",
                    "climax_intensity_per_severity",
                )
            },
        ),
        (
            "Conditions (#4739)",
            {"fields": ("audere_condition", "audere_majora_condition")},
        ),
        (
            "Ultimates reveal copy (#4098)",
            {
                "fields": (
                    "reveal_framing_text",
                    "deferred_death_text",
                    "sword_reveal_label",
                    "shield_reveal_label",
                    "crown_reveal_label",
                )
            },
        ),
        (
            "Offer dialog copy (#4101)",
            {
                "fields": (
                    "offer_title",
                    "offer_strip_label",
                    "offer_body_text",
                )
            },
        ),
    )


@admin.register(MagicActivitySkill)
class MagicActivitySkillAdmin(admin.ModelAdmin):
    """Which skills each kind of magical roll adds (#4450).

    An activity with no row adds nothing; the Required content dashboard lists those.
    """

    list_display = ["activity", "skill", "weight"]
    list_editable = ["weight"]
    list_filter = ["activity"]
    list_select_related = ["skill"]
    autocomplete_fields = ["skill"]


@admin.register(SoulfrayConfig)
class SoulfrayConfigAdmin(admin.ModelAdmin):
    list_display = [
        "condition",
        "deficit_scale",
        "resilience_check_type",
        "base_check_difficulty_level",
        "social_safety_bonus",
    ]
    list_select_related = ["condition", "resilience_check_type"]
    # anima_zero_stage stays a plain select: an autocomplete widget searches every
    # ConditionStage through ConditionStageAdmin and ignores the queryset below.
    autocomplete_fields = ["condition", "death_failure_pool"]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # The anima-0 stage picker offers Soulfray stages only (#4740); clean() also
        # refuses a stage of another condition.
        if db_field.name == "anima_zero_stage":  # noqa: STRING_LITERAL
            from world.magic.services.soulfray import soulfray_stages  # noqa: PLC0415

            kwargs["queryset"] = soulfray_stages()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(AnimaRitualBudgetAward)
class AnimaRitualBudgetAwardAdmin(admin.ModelAdmin):
    """#1207 — anima/severity budget per outcome tier (staff-tunable)."""

    list_display = ("outcome_tier", "budget")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(LethalDamageAnimaAward)
class LethalDamageAnimaAwardAdmin(admin.ModelAdmin):
    """#5664 - lethal damage blocked, and its anima price, per outcome tier."""

    list_display = ("outcome_tier", "percent_blocked", "anima_per_ten_blocked")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(SanctumHomecomingGainAward)
class SanctumHomecomingGainAwardAdmin(admin.ModelAdmin):
    """#1207 — Homecoming ritual gain multiplier per outcome tier (staff-tunable)."""

    list_display = ("outcome_tier", "gain_multiplier")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(SanctumPurgingRetentionAward)
class SanctumPurgingRetentionAwardAdmin(admin.ModelAdmin):
    """#1207 — Purging ritual retention adjustment per outcome tier (staff-tunable)."""

    list_display = ("outcome_tier", "retention_modifier")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(SanctumDissolutionRecoveryAward)
class SanctumDissolutionRecoveryAwardAdmin(admin.ModelAdmin):
    """#1207 — Dissolution ritual recovery fraction per outcome tier (staff-tunable)."""

    list_display = ("outcome_tier", "recovery_fraction")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(LevelPowerConfig)
class LevelPowerConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for level→power bonuses."""

    list_display = ("pk", "character_level_bonus", "technique_level_bonus")

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not LevelPowerConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(AuraPowerConfig)
class AuraPowerConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for the aura power term (#768, registered #3712).

    Unregistered until now, while the required-content dashboard reported the
    missing row: staff were told to create a row through a page that did not
    exist. Both axes default to 0, which disables them, so the row existing is
    not the same as the term being on.
    """

    list_display = (
        "pk",
        "affinity_alignment_bonus",
        "resonance_standing_bonus",
        "affinity_edge_percent",
        "edge_mitigation_percent_per_skill_point",
    )

    def get_fieldsets(self, request, obj=None):
        """The default form, with the two edge numbers in their own section (#5347)."""
        return fieldsets_with_own_section(
            self.get_fields(request, obj),
            "Edges",
            ("affinity_edge_percent", "edge_mitigation_percent_per_skill_point"),
        )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not AuraPowerConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(CapabilityPowerConfig)
class CapabilityPowerConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for the capability power curve (#2708, registered #3712).

    No row means the curve is disabled and every capability consumer falls back
    to its pre-#2708 additive arithmetic, so the feature is turned on by tuning
    rather than by deploying. That is the state production is in today.
    """

    list_display = ("pk", "power_per_level")
    exclude = ("power_per_doubling",)

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not CapabilityPowerConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(CovenantRoleBlendConfig)
class CovenantRoleBlendConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for the covenant-role blend power term (#2529)."""

    list_display = ("pk", "multiplier_tenths")

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not CovenantRoleBlendConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(StandingCapBand)
class StandingCapBandAdmin(admin.ModelAdmin):
    """Staff authoring surface for per-level resonance-standing cap bands (#853)."""

    list_display = ("min_level", "cap", "mode", "diminish_pct")
    ordering = ("min_level",)


@admin.register(WeeklyMarkReturn)
class WeeklyMarkReturnAdmin(admin.ModelAdmin):
    """Staff-set diminishing returns on marks within one game week (#5327).

    The table is one page: every step is a row of two fields edited in place and saved
    together, and the changelist template adds the heading and help line the approved demo
    draws. A row has no link of its own, because there is nothing on it to open.
    """

    change_list_template = "admin/magic/weeklymarkreturn/change_list.html"
    list_display = ("gained_at_least", "percent_paid")
    list_display_links = None
    list_editable = ("gained_at_least", "percent_paid")
    ordering = ("gained_at_least",)


@admin.register(ResonanceGainConfig)
class ResonanceGainConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config — one row per environment."""

    autocomplete_fields = ["updated_by"]

    list_display = (
        "pk",
        "weekly_pot_per_character",
        "scene_entry_grant",
        "residence_daily_trickle_per_resonance",
        "outfit_daily_trickle_per_item_resonance",
        "same_pair_daily_cap",
        "settlement_day_of_week",
        "bonus_check_type",
        "bonus_difficulty_level",
        "updated_at",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not ResonanceGainConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(MishapPoolTier)
class MishapPoolTierAdmin(admin.ModelAdmin):
    list_display = ["min_deficit", "max_deficit", "consequence_pool"]
    fieldsets = (
        (
            None,
            {
                "fields": ("min_deficit", "max_deficit", "consequence_pool"),
                "description": (
                    "Where a surplus spreads is authored on the consequences of this tier's "
                    "pool, not here: open the pool and add 'Infection from surplus' effects "
                    "to its consequences. Each effect moves floor(surplus x percent / 100) "
                    "points, at least 1. A consequence that carries none spreads nothing when "
                    "it is drawn. Soulfray stage pools carry their own infection effects."
                ),
            },
        ),
    )


@admin.register(TechniqueOutcomeModifier)
class TechniqueOutcomeModifierAdmin(admin.ModelAdmin):
    list_display = ["outcome", "modifier_value"]


@admin.register(ThreadPullCost)
class ThreadPullCostAdmin(admin.ModelAdmin):
    list_display = [
        "tier",
        "target_kind",
        "label",
        "resonance_cost",
        "anima_per_thread",
        "imbue_cost_multiplier",
    ]
    list_filter = ["target_kind", "tier"]
    ordering = ["tier", "target_kind"]


@admin.register(ThreadXPLockedLevel)
class ThreadXPLockedLevelAdmin(admin.ModelAdmin):
    list_display = ["level", "xp_cost"]
    ordering = ["level"]


@admin.register(DistinctionResonanceRankThreshold)
class DistinctionResonanceRankThresholdAdmin(admin.ModelAdmin):
    """Reverse sidecar of the distinction currency-knob grant (#2037 Decision 8)."""

    list_display = ["distinction", "resonance", "rank", "lifetime_earned_threshold"]
    list_filter = ["resonance"]
    search_fields = ["distinction__name", "resonance__name"]
    autocomplete_fields = ["distinction", "resonance"]
    list_select_related = ["distinction", "resonance"]
    ordering = ["distinction_id", "resonance_id", "rank"]


@admin.register(ThreadPullEffect)
class ThreadPullEffectAdmin(admin.ModelAdmin):
    list_display = [
        "target_kind",
        "resonance",
        "tier",
        "min_thread_level",
        "effect_kind",
        "size",
    ]
    list_filter = ["target_kind", "tier", "effect_kind"]
    search_fields = ["resonance__name", "narrative_snippet"]
    autocomplete_fields = ["resonance", "capability_grant"]
    list_select_related = ["resonance", "capability_grant"]


@admin.register(ThreadSurvivabilityTuning)
class ThreadSurvivabilityTuningAdmin(admin.ModelAdmin):
    """Per-target tuning for the universal thread survivability baseline (#1175)."""

    list_display = ("vital_target", "coefficient", "cap", "half_saturation")
    list_editable = ("coefficient", "cap", "half_saturation")


@admin.register(ImbuingProseTemplate)
class ImbuingProseTemplateAdmin(admin.ModelAdmin):
    list_display = ["resonance", "target_kind"]
    list_filter = ["target_kind"]
    search_fields = ["resonance__name", "prose"]
    autocomplete_fields = ["resonance"]
    list_select_related = ["resonance"]


class RitualComponentRequirementInline(admin.TabularInline):
    model = RitualComponentRequirement
    extra = 0
    autocomplete_fields = ["item_template"]
    raw_id_fields = ["min_quality_tier"]


class RitualCheckConfigInline(admin.StackedInline):
    model = RitualCheckConfig
    extra = 0
    can_delete = True
    autocomplete_fields = [
        "stat",
        "skill",
        "specialization",
        "primal_resonance",
        "outward_resonance",
        "check_type",
    ]


UNREGISTERED_SERVICE_MESSAGE = "That is not a service a ritual may run."
NAME_THE_SERVICE_MESSAGE = "Choose the service this ritual runs."


class RitualAdminForm(forms.ModelForm):
    """The Ritual admin form: a SERVICE ritual's service is picked from the registry.

    ``service_function_path`` decides which code a perform runs, so it is a select over
    ``world.magic.service_rituals.SERVICE_RITUAL_FUNCTIONS``, never free text, and
    ``clean`` refuses any path not listed there. A row already holding an unlisted path
    shows it (marked) and may keep it unchanged, so an older rite stays editable. A new
    ritual made here is a SERVICE ritual: choosing its service sets ``execution_kind``,
    which stays read-only, as does ``flow``.
    """

    service_function_path = forms.ChoiceField(required=False, label="Service function path")

    class Meta:
        model = Ritual
        # Every editable column; execution_kind and flow are read-only on RitualAdmin.
        fields = [
            "name",
            "description",
            "hedge_accessible",
            "anima_requirement",
            "glimpse_eligible",
            "narrative_prose",
            "input_schema",
            "service_function_path",
            "draft_validator_path",
            "author_account",
            "site_property",
            "client_hosted",
            "participation_rule",
            "min_participants",
            "max_participants",
        ]

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        from world.magic.service_rituals import SERVICE_RITUAL_FUNCTIONS  # noqa: PLC0415

        choices = [("", "---------"), *SERVICE_RITUAL_FUNCTIONS.items()]
        stored = self.instance.service_function_path
        if stored and stored not in SERVICE_RITUAL_FUNCTIONS:
            choices.append((stored, f"{stored} (not registered)"))
        self.fields["service_function_path"].choices = choices

    def clean_service_function_path(self) -> str:
        from world.magic.service_rituals import is_registered_service  # noqa: PLC0415

        path = self.cleaned_data.get("service_function_path") or ""
        unchanged = path == self.instance.service_function_path
        if path and not is_registered_service(path) and not unchanged:
            raise ValidationError(UNREGISTERED_SERVICE_MESSAGE)
        if not path and self.instance.pk is None:
            raise ValidationError(NAME_THE_SERVICE_MESSAGE)
        return path

    def clean(self) -> dict:
        cleaned = super().clean()
        if self.instance.pk is None and cleaned.get("service_function_path"):
            # execution_kind is read-only; a ritual made here is a SERVICE ritual.
            self.instance.execution_kind = RitualExecutionKind.SERVICE
        return cleaned


@admin.register(Ritual)
class RitualAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "execution_kind",
        "hedge_accessible",
        "anima_requirement",
        "glimpse_eligible",
    ]
    list_filter = ["execution_kind", "hedge_accessible", "glimpse_eligible"]
    search_fields = ["name", "description"]
    autocomplete_fields = ["author_account", "flow", "site_property"]
    inlines = [RitualComponentRequirementInline, RitualCheckConfigInline]
    form = RitualAdminForm
    # execution_kind and flow decide which code a perform runs and stay read-only. The
    # service path is a select over the registered service functions (RitualAdminForm),
    # never free text, so a staff login cannot point a rite at an arbitrary function.
    readonly_fields = ["execution_kind", "flow"]


@admin.register(RitualAnimaContribution)
class RitualAnimaContributionAdmin(admin.ModelAdmin):
    """Read-only audit of anima pool contributions (#3001)."""

    list_display = ["ritual", "contributor", "kind", "amount", "victim", "was_lethal", "created_at"]
    list_filter = ["kind", "was_lethal"]
    raw_id_fields = ["session", "ritual", "contributor", "victim"]
    list_select_related = ["ritual", "contributor", "victim"]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(RitualComponentRequirement)
class RitualComponentRequirementAdmin(admin.ModelAdmin):
    list_display = [
        "ritual",
        "item_template",
        "matches_target_resonance",
        "min_item_meaning",
        "quantity",
        "min_quality_tier",
    ]
    list_filter = ["ritual"]
    autocomplete_fields = ["ritual", "item_template"]
    raw_id_fields = ["min_quality_tier"]
    list_select_related = ["ritual", "item_template", "min_quality_tier"]


class ThreadLevelUnlockInline(admin.TabularInline):
    model = ThreadLevelUnlock
    formset = OneRowPerFormSet
    extra = 0
    readonly_fields = ["acquired_at"]


class ThreadResonanceInline(admin.TabularInline):
    """The resonances a thread holds, written only by services (#5123)."""

    model = ThreadResonance
    formset = OneRowPerFormSet
    extra = 0
    can_delete = False
    fields = ["resonance", "amount", "created_at"]
    readonly_fields = ["resonance", "amount", "created_at"]

    def has_add_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(Thread)
class ThreadAdmin(admin.ModelAdmin):
    list_display = ["id", "owner", "resonance", "target_kind", "level", "developed_points"]
    list_filter = ["target_kind", "resonance"]
    search_fields = ["owner__character__db_key", "resonance__name", "name"]
    raw_id_fields = [
        "owner",
        "target_trait",
        "target_technique",
        "target_relationship",
        "target_capstone",
    ]
    list_select_related = ["owner", "resonance"]
    # ``resonance`` is the denormalized leading resonance, written only by
    # refresh_leading_resonance from the ThreadResonance rows (#5123).
    readonly_fields = ["resonance", "created_at", "updated_at"]
    inlines = [ThreadResonanceInline, ThreadLevelUnlockInline]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        # Threads are created by the weave and creation services, which write their rows.
        return False

    def save_related(self, request, form, formsets, change) -> None:
        """After the thread and its resonance rows are saved, bring its perks in line (#4458).

        A staff edit can retire the thread, lower its level or change its resonance rows, and
        each of those can make a held perk inactive. The sync is the only writer of the
        condition a perk puts on its holder.
        """
        from world.magic.services.perks import sync_thread_perks  # noqa: PLC0415

        super().save_related(request, form, formsets, change)
        thread = form.instance
        thread.owner.character.threads.invalidate()
        sync_thread_perks(thread.owner)

    def delete_model(self, request, obj) -> None:
        """Delete the thread and the conditions its perks gave (#4458)."""
        self._drop_perk_conditions([obj])
        super().delete_model(request, obj)
        self._sync_owners([obj])

    def delete_queryset(self, request, queryset) -> None:
        """Delete the threads and the conditions their perks gave (#4458)."""
        threads = list(queryset.select_related("owner"))
        self._drop_perk_conditions(threads)
        super().delete_queryset(request, queryset)
        self._sync_owners(threads)

    @staticmethod
    def _drop_perk_conditions(threads: list[Thread]) -> None:
        """Remove the conditions the threads' perks gave, before the threads are deleted.

        The holdings go with their thread, so afterwards nothing names the conditions.
        """
        from world.magic.services.perks import drop_perk_conditions  # noqa: PLC0415

        drop_perk_conditions(threads)

    @staticmethod
    def _sync_owners(threads: list[Thread]) -> None:
        """Refresh each owner's thread list, and restore a condition another thread still gives."""
        from world.magic.services.perks import sync_thread_perks  # noqa: PLC0415

        for owner in {thread.owner_id: thread.owner for thread in threads}.values():
            owner.character.threads.invalidate()
            sync_thread_perks(owner)


@admin.register(ThreadLevelUnlock)
class ThreadLevelUnlockAdmin(admin.ModelAdmin):
    list_display = ["thread", "unlocked_level", "xp_spent", "acquired_at"]
    list_filter = ["unlocked_level"]
    search_fields = ["thread__owner__character__db_key"]
    readonly_fields = ["acquired_at"]
    raw_id_fields = ["thread"]


@admin.register(ThreadWeavingUnlock)
class ThreadWeavingUnlockAdmin(admin.ModelAdmin):
    list_display = ["id", "target_kind", "display_name", "xp_cost", "out_of_path_multiplier"]
    list_filter = ["target_kind"]
    search_fields = [
        "unlock_trait__name",
        "unlock_gift__name",
        "unlock_type__name",
    ]
    raw_id_fields = [
        "unlock_trait",
        "unlock_gift",
        "unlock_type",
    ]
    filter_horizontal = ["paths"]


@admin.register(CharacterThreadWeavingUnlock)
class CharacterThreadWeavingUnlockAdmin(admin.ModelAdmin):
    list_display = ["id", "character", "unlock", "xp_spent", "teacher", "acquired_at"]
    list_filter = ["unlock__target_kind"]
    search_fields = [
        "character__character__db_key",
        "unlock__unlock_trait__name",
        "unlock__unlock_gift__name",
    ]
    raw_id_fields = ["character", "unlock", "teacher"]
    readonly_fields = ["acquired_at"]


@admin.register(ThreadWeavingTeachingOffer)
class ThreadWeavingTeachingOfferAdmin(admin.ModelAdmin):
    list_display = ["id", "teacher", "unlock", "gold_cost", "banked_ap", "created_at"]
    list_filter = ["unlock__target_kind"]
    search_fields = [
        "teacher__roster_entry__character__db_key",
        "unlock__unlock_trait__name",
        "unlock__unlock_gift__name",
        "pitch",
    ]
    raw_id_fields = ["teacher", "unlock"]
    readonly_fields = ["created_at"]


@admin.register(ResonanceGrant)
class ResonanceGrantAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character_sheet", "source_staff_account", "nullified_by"]
    list_display = (
        "id",
        "character_sheet",
        "resonance",
        "amount",
        "bonus_percent",
        "source",
        "granted_at",
        "nullified_at",
    )
    list_filter = ("source", "resonance")
    search_fields = ("character_sheet__id",)
    readonly_fields = (
        "character_sheet",
        "resonance",
        "amount",
        "bonus_percent",
        "bonus_outcome",
        "source",
        "granted_at",
        "nullified_at",
        "nullified_by",
        "source_room_profile",
        "source_staff_account",
        "source_pose_endorsement",
        "source_scene_entry_endorsement",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(PoseEndorsement)
class PoseEndorsementAdmin(admin.ModelAdmin):
    autocomplete_fields = [
        "endorsee_sheet",
        "endorser_sheet",
        "endorser_persona",
        "interaction",
        "persona_snapshot",
    ]
    list_display = (
        "id",
        "endorser_sheet",
        "endorsee_sheet",
        "resonance",
        "awaiting_acceptance",
        "created_at",
        "settled_at",
    )
    list_filter = ("awaiting_acceptance", "settled_at")
    readonly_fields = tuple(f.name for f in PoseEndorsement._meta.fields)  # noqa: SLF001

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(PoseResonanceReach)
class PoseResonanceReachAdmin(admin.ModelAdmin):
    """A pose's reached resonance (#5308): written with the pose, never edited by hand."""

    autocomplete_fields = ["interaction"]
    list_display = ("id", "interaction", "resonance")
    readonly_fields = tuple(f.name for f in PoseResonanceReach._meta.fields)  # noqa: SLF001

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(SceneEntryEndorsement)
class SceneEntryEndorsementAdmin(admin.ModelAdmin):
    autocomplete_fields = [
        "endorsee_sheet",
        "endorser_sheet",
        "endorser_persona",
        "entry_interaction",
        "persona_snapshot",
        "scene",
    ]
    list_display = (
        "id",
        "endorser_sheet",
        "endorsee_sheet",
        "scene",
        "resonance",
        "created_at",
        "granted_amount",
    )
    readonly_fields = tuple(f.name for f in SceneEntryEndorsement._meta.fields)  # noqa: SLF001

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(MagicProgressionMilestone)
class MagicProgressionMilestoneAdmin(admin.ModelAdmin):
    list_display = ("stage", "kind", "codex_entry", "sort_order")
    list_filter = ("stage", "kind")
    autocomplete_fields = ("codex_entry",)


@admin.register(RelationshipBondPullTuning)
class RelationshipBondPullTuningAdmin(admin.ModelAdmin):
    """Singleton tuning config for relationship-bond thread-pull modulation (#1849)
    plus the fraught/devotion differential terms (#2034)."""

    list_display = (
        "pk",
        "coefficient",
        "cap",
        "half_saturation",
        "fraught_coefficient",
        "fraught_cap",
        "fraught_half_saturation",
        "devotion_threshold",
        "devotion_coefficient",
        "devotion_cap",
        "devotion_half_saturation",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not RelationshipBondPullTuning.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(SoulTetherConfig)
class SoulTetherConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for the Soul Tether bond mechanic — one row per environment."""

    autocomplete_fields = ["updated_by", "sineating_check_type"]

    list_display = (
        "pk",
        "sineating_check_type",
        "sineating_difficulty_level",
        "corruption_per_unit",
        "resonance_per_unit",
        "per_scene_cap_hard_max",
        "resistance_full_at",
        "rescue_strain_stage3",
        "rescue_strain_stage4",
        "rescue_strain_stage5",
        "updated_at",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not SoulTetherConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(SineatingOutcomeAward)
class SineatingOutcomeAwardAdmin(admin.ModelAdmin):
    """Share of full resonance a Sineating earns each party, per outcome tier (#5177)."""

    list_display = ("outcome_tier", "earned_share")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(MireHolding)
class MireHoldingAdmin(admin.ModelAdmin):
    """What each Sineater carries for each Sinner. Written only by the Sineating services."""

    list_display = ("relationship", "resonance", "amount")
    list_select_related = ("relationship__source", "relationship__target", "resonance")
    list_filter = ("resonance",)
    search_fields = (
        "relationship__source__character__db_key",
        "relationship__target__character__db_key",
    )
    readonly_fields = (
        "relationship",
        "resonance",
        "amount",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False


@admin.register(TouchstoneCastConfig)
class TouchstoneCastConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for touchstone combat resonance (#2023)."""

    list_display = ("pk", "config_scale")

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not TouchstoneCastConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(DramaticMomentType)
class DramaticMomentTypeAdmin(admin.ModelAdmin):
    list_display = ("label", "resonance", "resonance_amount", "per_scene_cap", "magnitude", "risk")
    search_fields = ("label", "description")
    list_filter = ("magnitude", "risk")
    filter_horizontal = ("archetypes",)


@admin.register(DramaticMomentTag)
class DramaticMomentTagAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character_sheet", "interaction", "scene", "tagged_by"]
    list_display = ("id", "character_sheet", "moment_type", "scene", "tagged_by", "tagged_at")
    list_filter = ("moment_type",)
    readonly_fields = tuple(f.name for f in DramaticMomentTag._meta.fields)  # noqa: SLF001

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


class CharacterCrossingTextAdminForm(forms.ModelForm):
    """Approved admin-form labels for three player-facing fields (#4101, F8/F8b).

    The approved demo labels are "Character" / "Vision (private)" /
    "Manifestation (room)" -- set as ADMIN FORM labels, never ``verbose_name``
    on the model field, so no migration is generated for a cosmetic
    admin-only rename.
    """

    class Meta:
        model = CharacterCrossingText
        fields = "__all__"  # noqa: DJ007 - admin form mirrors the model
        labels = {
            "character_sheet": "Character",
            "vision_text": "Vision (private)",
            "manifestation_text": "Manifestation (room)",
        }


@admin.register(CharacterCrossingText)
class CharacterCrossingTextAdmin(admin.ModelAdmin):
    """A character's own prepared Audere Majora crossing text (#4101).

    Staff may author directly here; a table GM authors the same row through the
    REST surface instead (``PreparedCrossingTextViewSet``). ``save_model`` stamps
    ``prepared_by`` to the editing staff account when it isn't already set, so a
    row authored in admin still carries provenance without a visible field a
    staffer could spoof on someone else's behalf.
    """

    form = CharacterCrossingTextAdminForm
    autocomplete_fields = ("character_sheet", "prepared_by")
    list_display = ("character_sheet", "prepared_by", "crossing", "updated_at")
    # Names the character in __str__ with no extra query per row (F8) -- the
    # same chain CharacterSheet.__str__ itself reads (`self.character.key`).
    list_select_related = ("character_sheet__character",)
    readonly_fields = ("crossing", "prepared_by", "created_at", "updated_at")
    fields = (
        "character_sheet",
        "vision_text",
        "manifestation_text",
        "deed_title",
        "prepared_by",
        "crossing",
        "created_at",
        "updated_at",
    )

    def save_model(self, request, obj, form, change) -> None:
        if obj.prepared_by_id is None:
            obj.prepared_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(CharacterSurgeText)
class CharacterSurgeTextAdmin(admin.ModelAdmin):
    """A character's own prepared Audere surge line (#4101). No patron layer, no crossing link."""

    autocomplete_fields = ("character_sheet", "prepared_by")
    list_display = ("character_sheet", "prepared_by", "updated_at")
    # Names the character in __str__ with no extra query per row (F8).
    list_select_related = ("character_sheet__character",)
    readonly_fields = ("prepared_by", "updated_at")
    fields = ("character_sheet", "surge_text", "prepared_by", "updated_at")

    def save_model(self, request, obj, form, change) -> None:
        if obj.prepared_by_id is None:
            obj.prepared_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(GiftUnlock)
class GiftUnlockAdmin(admin.ModelAdmin):
    list_display = ["gift", "xp_cost", "out_of_path_multiplier"]
    list_filter = ["paths"]
    search_fields = ["gift__name"]
    filter_horizontal = ["paths"]


@admin.register(CharacterGiftUnlock)
class CharacterGiftUnlockAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character", "teacher"]
    list_display = ["character", "unlock", "xp_spent", "teacher", "acquired_at"]
    search_fields = ["character__name"]
    readonly_fields = ["acquired_at"]


@admin.register(TechniqueTeachingOffer)
class TechniqueTeachingOfferAdmin(admin.ModelAdmin):
    autocomplete_fields = ["teacher"]
    list_display = [
        "teacher",
        "technique",
        "learn_ap_cost",
        "gold_cost",
        "banked_ap",
    ]
    search_fields = ["teacher__character__name", "technique__name"]


@admin.register(GiftAcquisitionConfig)
class GiftAcquisitionConfigAdmin(admin.ModelAdmin):
    list_display = [
        "first_technique_ap_multiplier",
        "major_gift_ap_multiplier",
        "imbue_ap_cost",
        "cross_path_cost_multiplier",
        "weekly_training_cap",
        "cross_path_cap_divisor",
    ]


@admin.register(TraditionTeachingConfig)
class TraditionTeachingConfigAdmin(admin.ModelAdmin):
    list_display = [
        "gift_fit_training_bonus",
        "affinity_fit_training_bonus",
        "course_ease_gift_fit",
        "course_ease_affinity_fit",
        "other_tradition_course_difficulty",
    ]

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return all(row.pk != 1 for row in TraditionTeachingConfig.objects.cached_all())

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(TechniqueGrant)
class TechniqueGrantAdmin(admin.ModelAdmin):
    list_display = ["technique", "item_template", "ritual", "verb", "acquisition_ap_cost"]
    list_filter = ["verb"]
    autocomplete_fields = ["technique", "item_template", "ritual"]


# ---------------------------------------------------------------------------
# #1583 — Fall / Redemption
# ---------------------------------------------------------------------------


@admin.register(CompromiseActType)
class CompromiseActTypeAdmin(admin.ModelAdmin):
    """Admin for authored compromise act types."""

    list_display = ("name", "target_resonance", "amount", "is_cruelty")
    list_filter = ("is_cruelty",)
    search_fields = ("name", "description")


from world.magic.models import (  # noqa: E402
    FallRedemptionConfig,
    FallRedemptionRecord,
    GhostTutelage,
    LessonOutcomeAward,
    ResonanceConversion,
    TrainingOutcomeAward,
)


@admin.register(ResonanceConversion)
class ResonanceConversionAdmin(admin.ModelAdmin):
    """Admin for resonance conversion mappings."""

    list_display = ("source_resonance", "target_affinity", "target_resonance")
    search_fields = (
        "source_resonance__name",
        "target_resonance__name",
    )


@admin.register(FallRedemptionConfig)
class FallRedemptionConfigAdmin(admin.ModelAdmin):
    """Admin for the Fall/Redemption tuning singleton."""

    list_display = ("id", "fall_threshold_percent")


@admin.register(FallRedemptionRecord)
class FallRedemptionRecordAdmin(admin.ModelAdmin):
    """Read-only admin for Fall/Redemption conversion audit records."""

    autocomplete_fields = ["character_sheet", "scene"]

    list_display = (
        "character_sheet",
        "conversion_type",
        "from_affinity",
        "to_affinity",
        "performed_at",
    )
    list_filter = ("conversion_type", "from_affinity", "to_affinity")
    readonly_fields = (
        "character_sheet",
        "conversion_type",
        "from_affinity",
        "to_affinity",
        "multiplier",
        "performed_at",
        "scene",
    )

    def has_add_permission(self, request):  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None):  # noqa: ARG002
        return False


@admin.register(GhostTutelage)
class GhostTutelageAdmin(admin.ModelAdmin):
    """Admin for ghost-tutelage records (#2460)."""

    list_display = ("character_sheet", "tradition", "created_at")
    list_filter = ("tradition",)
    search_fields = ("character_sheet__roster_entry__character__db_key",)
    readonly_fields = ("created_at",)
    autocomplete_fields = ("character_sheet",)


# --- Audere Majora Faith Variant (#2360) ---


class FaithVariantAppliedConditionInline(admin.TabularInline):
    model = AudereMajoraFaithVariantAppliedCondition
    formset = OneRowPerFormSet
    extra = 0


@admin.register(AudereMajoraFaithVariant)
class AudereMajoraFaithVariantAdmin(admin.ModelAdmin):
    list_display = ("threshold", "being", "resonance_pool_cost", "favor_threshold", "is_active")
    list_filter = ("is_active",)
    inlines = [FaithVariantAppliedConditionInline]


@admin.register(TechniqueProgress)
class TechniqueProgressAdmin(admin.ModelAdmin):
    """Read-only admin for technique progress meters (#2711).

    Meters are created by the service layer, not hand-edited.
    """

    list_display = [
        "character_sheet",
        "technique",
        "points_accumulated",
        "total_required",
        "is_cross_path",
        "source",
        "teacher_tenure",
    ]
    list_filter = ["is_cross_path", "source"]
    autocomplete_fields = ["character_sheet", "technique", "teacher_tenure"]
    readonly_fields = [
        "character_sheet",
        "technique",
        "points_accumulated",
        "total_required",
        "teacher_tenure",
        "source",
        "is_cross_path",
        "created_at",
        "updated_at",
    ]

    def has_add_permission(self, request):  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None):  # noqa: ARG002
        return False


@admin.register(TrainingOutcomeAward)
class TrainingOutcomeAwardAdmin(admin.ModelAdmin):
    """Staff-tunable dev-point multiplier per outcome tier (#2727)."""

    list_display = ["outcome_tier", "dev_point_multiplier"]
    ordering = ["outcome_tier__success_level"]


@admin.register(LessonOutcomeAward)
class LessonOutcomeAwardAdmin(admin.ModelAdmin):
    """Bonus development points a lesson's roll awards per outcome tier (#4456).

    A result with no row awards none. The XP price of a lesson is never changed by the roll.
    """

    list_display = ["outcome_tier", "bonus_development_points"]
    ordering = ["outcome_tier__success_level"]


@admin.register(ResonanceCheckAward)
class ResonanceCheckAwardAdmin(admin.ModelAdmin):
    """What the bonus resonance check is worth per roll result (#5308).

    A result with no row adds nothing to a gain and leaves a pull worth 100 percent.
    """

    list_display = ["outcome_tier", "gain_bonus_percent", "spend_worth_percent"]
    ordering = ["outcome_tier__success_level"]


@admin.register(ResonanceGainSourceStat)
class ResonanceGainSourceStatAdmin(admin.ModelAdmin):
    """The stat a kind of gain rolls when the act did not roll one of its own (#5308)."""

    list_display = ["source", "stat"]
    list_filter = ["source"]


@admin.register(TrickleAccrual)
class TrickleAccrualAdmin(admin.ModelAdmin):
    """Waiting resonance trickles (#5308): written by the daily ticks, harvested by rituals."""

    autocomplete_fields = ["character_sheet"]
    list_display = ("id", "character_sheet", "resonance", "amount", "source", "harvested_at")
    list_filter = ("source", "harvested_at")
    readonly_fields = tuple(f.name for f in TrickleAccrual._meta.fields)  # noqa: SLF001

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


# --- Appetites (#2853) --------------------------------------------------------
# AppetiteUpkeep is authored CONFIG (drain period, amount, floor) — staff had no
# way to see or tune it before (#2862 review finding).


@admin.register(AppetiteUpkeep)
class AppetiteUpkeepAdmin(admin.ModelAdmin):
    """The per-appetite drain config: how much, how often, down to what floor."""

    list_display = ["distinction", "period", "amount", "floor_percent"]
    list_filter = ["period"]
    raw_id_fields = ["distinction"]


@admin.register(AppetiteUpkeepReceipt)
class AppetiteUpkeepReceiptAdmin(admin.ModelAdmin):
    """Read-only audit of drains actually applied."""

    list_display = ["character_sheet", "upkeep", "period_start", "drained", "drained_at"]
    raw_id_fields = ["character_sheet", "upkeep"]
    readonly_fields = [
        "character_sheet",
        "upkeep",
        "period_start",
        "drained",
        "drained_at",
    ]

    def has_add_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(FeedingRestraintAward)
class FeedingRestraintAwardAdmin(admin.ModelAdmin):
    """How far a ravenous feeder's restraint slips at each outcome (#5353)."""

    list_display = ["outcome_tier", "overrun_percent"]
    list_select_related = ["outcome_tier"]


@admin.register(FeedingRecord)
class FeedingRecordAdmin(admin.ModelAdmin):
    """Read-only audit of feedings — who fed on whom, how deeply, and who died."""

    list_display = [
        "feeder_sheet",
        "victim_sheet",
        "amount_mode",
        "anima_taken",
        "lost_control",
        "was_lethal",
    ]
    list_filter = ["amount_mode", "lost_control", "was_lethal"]
    raw_id_fields = ["feeder_sheet", "victim_sheet", "scene"]
    readonly_fields = [
        "feeder_sheet",
        "victim_sheet",
        "scene",
        "amount_mode",
        "lost_control",
        "anima_taken",
        "glut_gained",
        "victim_fatigue",
        "was_lethal",
    ]

    def has_add_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


@admin.register(FuryTier)
class FuryTierAdmin(admin.ModelAdmin):
    """#3831, #4738 - authored Fury tiers: how much control each surrenders; Berserk tiers."""

    list_display = [
        "name",
        "depth",
        "control_surrendered",
        "base_check_difficulty_level",
        "berserk_severity",
    ]
    search_fields = ["name"]


@admin.register(FuryDegreeShare)
class FuryDegreeShareAdmin(admin.ModelAdmin):
    """#4738 - the percent of the Fury trade the control roll buys, per outcome tier."""

    list_display = ("outcome_tier", "intensity_percent")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(FuryConfig)
class FuryConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton tuning surface for the Fury lever (mirrors StrainConfig)."""

    list_display = [
        "check_trait",
        "default_berserk_duration_rounds",
        "berserk_condition",
    ]
    list_filter = ["check_trait"]
    list_select_related = ["berserk_condition"]
    autocomplete_fields = ["berserk_condition"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not FuryConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(AuraAffinityThreshold)
class AuraAffinityThresholdAdmin(admin.ModelAdmin):
    """#3831 - authored affinity-percentage threshold granting an achievement on crossing."""

    list_display = ["affinity", "threshold_percent", "discovery_achievement"]
    list_filter = ["affinity"]
    list_select_related = ["discovery_achievement"]
    autocomplete_fields = ["discovery_achievement"]


@admin.register(TechniqueBudgetConfig)
class TechniqueBudgetConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton power-cost-per-unit knobs for the technique budget builder."""

    list_display = [
        "intensity_unit_cost",
        "control_unit_cost",
        "capability_value_unit_cost",
        "damage_unit_cost",
        "condition_severity_unit_cost",
        "condition_duration_unit_cost",
        "payload_base_cost",
        "restriction_refund_multiplier",
    ]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not TechniqueBudgetConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(TechniqueTierBudget)
class TechniqueTierBudgetAdmin(admin.ModelAdmin):
    """#3831 - per-tier reference power budget + the level techniques at that tier stamp."""

    list_display = ["tier", "power_budget", "representative_level", "label"]


class AudereMajoraThresholdForm(forms.ModelForm):
    """A threshold's minimum warp stage must be a Soulfray stage (#4089): the Crossing
    gate compares the caster's Soulfray stage order against it (``audere_majora.py:359``)."""

    class Meta:
        model = AudereMajoraThreshold
        fields = "__all__"  # noqa: DJ007 - admin form mirrors the model

    def clean_minimum_warp_stage(self):
        from world.magic.services.soulfray import is_soulfray_stage  # noqa: PLC0415

        stage = self.cleaned_data.get("minimum_warp_stage")
        if stage is not None and not is_soulfray_stage(stage):
            msg = (
                "Pick a Soulfray stage: the Crossing gate compares the caster's Soulfray stage "
                "against this one."
            )
            raise ValidationError(msg)
        return stage


@admin.register(AudereMajoraThreshold)
class AudereMajoraThresholdAdmin(admin.ModelAdmin):
    """#3831 - one authored Crossing-the-Threshold boundary level (5/10/15/20)."""

    form = AudereMajoraThresholdForm
    list_display = [
        "boundary_level",
        "target_stage",
        "minimum_intensity_tier",
        "requires_active_audere",
        "deed_title",
        "magnitude",
        "risk",
    ]
    list_filter = ["target_stage", "requires_active_audere", "magnitude", "risk"]
    list_select_related = ["minimum_intensity_tier", "minimum_warp_stage"]
    autocomplete_fields = ["minimum_intensity_tier", "minimum_warp_stage"]
    filter_horizontal = ["archetypes"]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "boundary_level",
                    "target_stage",
                    "minimum_intensity_tier",
                    "minimum_warp_stage",
                    "requires_active_audere",
                    "check_level_bonus",
                )
            },
        ),
        (
            "Ceremony text (spoiler-private)",
            {"fields": ("vision_text", "manifestation_text", "deed_title")},
        ),
        (
            "Offer dialog copy (#4101)",
            {"fields": ("offer_title", "offer_strip_label")},
        ),
        (
            "Renown award",
            {"fields": ("magnitude", "risk", "reach", "archetypes")},
        ),
    )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "minimum_warp_stage":  # noqa: STRING_LITERAL
            from world.magic.services.soulfray import soulfray_stages  # noqa: PLC0415

            kwargs["queryset"] = soulfray_stages()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(AnimaCostMultiplier)
class AnimaCostMultiplierAdmin(admin.ModelAdmin):
    """What a technique's base anima cost is multiplied by at each intensity-over-control gap
    (#5424)."""

    list_display = ["gap", "multiplier"]
    list_editable = ["multiplier"]


@admin.register(AnimaConfig)
class AnimaConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton anima regen/cap tuning surface (#3001)."""

    list_display = [
        "daily_regen_percent",
        "level_zero_maximum",
        "death_harvest_multiplier",
        "failed_endorsement_percent",
        "attunement_anima_cost",
        "attunement_resonance_cost",
        "attunement_ap_cost",
        "attunement_check_type",
        "attunement_difficulty_level",
    ]
    autocomplete_fields = ["attunement_check_type"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not AnimaConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(CorruptionConfig)
class CorruptionConfigAdmin(LiteralHelpTextMixin, admin.ModelAdmin):
    """#3831 - the singleton Corruption-foundation coefficient tuning surface."""

    literal_help_fields = ("intrusive_thoughts_stage", "compulsion_stage")
    list_display = [
        "tier_1_coefficient",
        "tier_2_coefficient",
        "tier_3_coefficient",
        "tier_4_coefficient",
        "tier_5_coefficient",
        "hasty_fall_multiplier",
        "intrusive_thoughts_stage",
        "compulsion_stage",
        "sineater_max_stage",
        "light_corruption_percent",
        "full_corruption_from_share",
        "light_corruption_ratio_percent",
        "compulsion_condition",
        "updated_at",
    ]
    list_select_related = ["compulsion_condition"]
    readonly_fields = ["updated_at"]
    raw_id_fields = ["updated_by"]
    autocomplete_fields = ["compulsion_condition"]

    def get_fieldsets(self, request, obj=None):
        """The default form, with the light share's ratio beside its floor (#5347)."""
        return fieldsets_with_own_section(
            self.get_fields(request, obj),
            "Abyssal corruption and safe amount",
            (
                "light_corruption_percent",
                "full_corruption_from_share",
                "light_corruption_ratio_percent",
            ),
        )

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not CorruptionConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(ResonanceTier)
class ResonanceTierAdmin(admin.ModelAdmin):
    """#3831 - ordered potency tier for resonance-tied items and touchstones."""

    list_display = ["name", "tier_level"]
    search_fields = ["name"]


@admin.register(ResonanceAlignmentBoonTier)
class ResonanceAlignmentBoonTierAdmin(admin.ModelAdmin):
    """#3831 - which named buff an ALIGNED affinity pairing grants at a magnitude threshold."""

    list_display = ["affinity_interaction", "min_magnitude", "condition_template"]
    list_select_related = ["affinity_interaction", "condition_template"]
    autocomplete_fields = ["condition_template"]
    raw_id_fields = ["affinity_interaction"]


@admin.register(BeginningsRitualGrant)
class BeginningsRitualGrantAdmin(admin.ModelAdmin):
    """#3831 - rituals granted by a Beginnings choice."""

    list_display = ["beginnings", "ritual"]
    list_select_related = ["beginnings", "ritual"]
    autocomplete_fields = ["beginnings", "ritual"]
    search_fields = ["beginnings__name", "ritual__name"]


@admin.register(PathRitualGrant)
class PathRitualGrantAdmin(admin.ModelAdmin):
    """#3831 - rituals granted by a Path choice."""

    list_display = ["path", "ritual"]
    list_select_related = ["path", "ritual"]
    autocomplete_fields = ["path", "ritual"]
    search_fields = ["path__name", "ritual__name"]


@admin.register(DistinctionRitualGrant)
class DistinctionRitualGrantAdmin(admin.ModelAdmin):
    """#3831 - rituals granted by a Distinction."""

    list_display = ["distinction", "ritual"]
    list_select_related = ["distinction", "ritual"]
    autocomplete_fields = ["distinction", "ritual"]
    search_fields = ["distinction__name", "ritual__name"]


@admin.register(TraditionRitualGrant)
class TraditionRitualGrantAdmin(admin.ModelAdmin):
    """#3831 - rituals granted by a Tradition."""

    list_display = ["tradition", "ritual"]
    list_select_related = ["tradition", "ritual"]
    autocomplete_fields = ["tradition", "ritual"]
    search_fields = ["tradition__name", "ritual__name"]


@admin.register(CodexEntryRitualGrant)
class CodexEntryRitualGrantAdmin(admin.ModelAdmin):
    """#3831 - rituals granted by learning a Codex entry."""

    list_display = ["codex_entry", "ritual"]
    list_select_related = ["codex_entry", "ritual"]
    autocomplete_fields = ["codex_entry", "ritual"]
    search_fields = ["codex_entry__name", "ritual__name"]


@admin.register(DistinctionResonanceGrant)
class DistinctionResonanceGrantAdmin(admin.ModelAdmin):
    """#3831 - currency knobs (flat seed + earn-rate bonus) a Distinction grants in a Resonance."""

    list_display = [
        "distinction",
        "resonance",
        "flat_amount_per_rank",
        "earn_rate_bonus_per_rank",
    ]
    list_select_related = ["distinction", "resonance"]
    autocomplete_fields = ["distinction", "resonance"]
    search_fields = ["distinction__name", "resonance__name"]


@admin.register(RitualLiturgy)
class RitualLiturgyAdmin(admin.ModelAdmin):
    """#3831 - the public, non-spoiler officiant's spoken invocation for a Ritual."""

    list_display = ["ritual"]
    autocomplete_fields = ["ritual"]
    search_fields = ["ritual__name", "opening_call"]


@admin.register(PortalAnchorKind)
class PortalAnchorKindAdmin(admin.ModelAdmin):
    """#3831 - staff-authored medium of portal travel (e.g. Mirror, Doorway)."""

    list_display = ["name", "arrival_verb", "departure_verb"]
    search_fields = ["name", "description"]


@admin.register(TechniqueCapabilityRequirement)
class TechniqueCapabilityRequirementAdmin(admin.ModelAdmin):
    """#3831 - a capability a character must possess to perform a Technique."""

    list_display = ["technique", "capability", "minimum_value"]
    list_select_related = ["technique", "capability"]
    autocomplete_fields = ["technique", "capability"]
    search_fields = ["technique__name", "capability__name"]


class TechniqueVariantCapabilityGrantInline(admin.TabularInline):
    """#3831 - capability granted by this variant (mirrors TechniqueCapabilityGrantInline)."""

    model = TechniqueVariantCapabilityGrant
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["capability", "prerequisite"]


class TechniqueVariantAppliedConditionInline(admin.TabularInline):
    """#3831 - applied-condition payload rows on the TechniqueVariant admin."""

    model = TechniqueVariantAppliedCondition
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["condition"]


class TechniqueVariantDamageProfileInline(admin.TabularInline):
    """#3831 - damage payload rows on the TechniqueVariant admin."""

    model = TechniqueVariantDamageProfile
    extra = 1
    autocomplete_fields = ["damage_type"]


@admin.register(TechniqueVariant)
class TechniqueVariantAdmin(admin.ModelAdmin):
    """#3831 - a resonance-specialized form of a parent Technique (ADR-0055)."""

    list_display = [
        "parent_technique",
        "name_override",
        "resonance",
        "unlock_thread_level",
        "intensity_delta",
        "control_delta",
        "creation_point_cost",
    ]
    list_filter = ["resonance", "unlock_thread_level"]
    search_fields = ["name_override", "parent_technique__name"]
    list_select_related = ["parent_technique", "resonance"]
    autocomplete_fields = [
        "parent_technique",
        "resonance",
        "discovery_achievement",
        "codex_entry",
    ]
    inlines = [
        TechniqueVariantAppliedConditionInline,
        TechniqueVariantDamageProfileInline,
        TechniqueVariantCapabilityGrantInline,
    ]


@admin.register(TechniqueVariantCapabilityGrant)
class TechniqueVariantCapabilityGrantAdmin(admin.ModelAdmin):
    """#3831 - capability granted by a TechniqueVariant (mirrors TechniqueCapabilityGrant)."""

    list_display = ["variant", "capability", "base_value", "intensity_multiplier"]
    list_filter = ["capability"]
    list_select_related = ["variant", "capability"]
    autocomplete_fields = ["variant", "capability", "prerequisite"]
    search_fields = [
        "variant__name_override",
        "variant__parent_technique__name",
        "capability__name",
    ]


@admin.register(TechniqueVariantDamageProfile)
class TechniqueVariantDamageProfileAdmin(admin.ModelAdmin):
    """#3831 - damage profile for a TechniqueVariant (mirrors TechniqueDamageProfile)."""

    list_display = ["variant", "damage_type", "damage_size"]
    list_filter = ["damage_type"]
    list_select_related = ["variant", "damage_type"]
    autocomplete_fields = ["variant", "damage_type"]
    search_fields = ["variant__name_override", "variant__parent_technique__name"]


@admin.register(TechniqueVariantAppliedCondition)
class TechniqueVariantAppliedConditionAdmin(admin.ModelAdmin):
    """#3831 - applied condition for a TechniqueVariant (mirrors TechniqueAppliedCondition)."""

    list_display = ["variant", "condition", "target_kind", "minimum_success_level"]
    list_filter = ["target_kind", "condition"]
    list_select_related = ["variant", "condition"]
    autocomplete_fields = ["variant", "condition"]
    search_fields = ["variant__name_override", "variant__parent_technique__name"]


@admin.register(CastPowerLevel)
class CastPowerLevelAdmin(admin.ModelAdmin):
    """Cast power to modifier level (#4594): the level a technique's buff applies at."""

    list_display = ["min_power", "level"]
    list_editable = ["level"]
    ordering = ["min_power"]


@admin.register(CastOutcomeLevelShift)
class CastOutcomeLevelShiftAdmin(admin.ModelAdmin):
    """How a cast's outcome shifts its applied modifier's level (#4594)."""

    list_display = ["success_level", "level_shift"]
    list_editable = ["level_shift"]
    ordering = ["success_level"]


@admin.register(DriftConfig)
class DriftConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for being unsettled and the focus contest (#4732)."""

    autocomplete_fields = ["focus_check_type", "conflict_condition", "updated_by"]

    list_display = (
        "pk",
        "unsettled_tolerance_percent",
        "unsettled_step_percent",
        "own_side_tolerance_percent",
        "creation_points",
        "focus_check_type",
        "conflict_condition",
        "updated_at",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not DriftConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(DriftCorrectionConfig)
class DriftCorrectionConfigAdmin(admin.ModelAdmin):
    """The drift correction tuning singleton (#4733)."""

    list_display = (
        "id",
        "rite",
        "check_type",
        "check_difficulty_level",
        "cap_percent",
        "disown_deed_percent",
    )
    list_select_related = ("rite", "check_type")
    autocomplete_fields = ("rite", "check_type")

    def has_add_permission(self, request) -> bool:
        return not DriftCorrectionConfig.objects.cached_exists() and super().has_add_permission(
            request
        )


@admin.register(DriftCorrectionOutcomeShare)
class DriftCorrectionOutcomeShareAdmin(admin.ModelAdmin):
    """Share of the cap the rite converts per outcome tier (#4733, staff-tunable)."""

    list_display = ("outcome_tier", "converted_share")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


class DriftConversionCapInline(admin.TabularInline):
    model = DriftConversionCap
    formset = OneRowPerFormSet
    extra = 0
    can_delete = False
    raw_id_fields = ("target_resonance", "grants")
    readonly_fields = ("target_resonance", "cap", "grants")

    def has_add_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(DriftConversionOffer)
class DriftConversionOfferAdmin(admin.ModelAdmin):
    """Read-only provenance of drift correction offers (#4733)."""

    list_display = ("character_sheet", "scene", "created_at")
    list_select_related = ("character_sheet", "scene")
    raw_id_fields = ("character_sheet", "scene")
    inlines = [DriftConversionCapInline]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


# ---------------------------------------------------------------------------
# Kindled resonances (#5124): the Kindling config page and the rows play writes
# ---------------------------------------------------------------------------


class KindledStrengthTierForm(forms.ModelForm):
    """The strength row's form: the demo's column names and the rename note (#5124)."""

    class Meta:
        model = KindledStrengthTier
        fields = [
            "rank",
            "name",
            "min_bond_tier",
            "min_severity",
            "pull_levels",
            "give_in_max_depth",
            "give_in_bonus_percent",
            "give_in_ease_tenths",
            "dig_deep_scale_percent",
            "earn_percent",
            "cast_power",
            "size",
        ]
        labels = {
            "name": "Strength",
            "min_bond_tier": "Reached by bond tier",
            "min_severity": "Reached by severity",
            "pull_levels": "Pull reads higher by",
            "give_in_max_depth": "Deepest give-in step",
            "give_in_bonus_percent": "Give-in bonus",
            "give_in_ease_tenths": "Control roll eased by",
            "dig_deep_scale_percent": "Dig deep and Rally surge",
            "earn_percent": "Earned",
            "cast_power": "Cast power",
            "size": "Size",
        }
        help_texts = {
            "name": "Staff can rename each strength.",
            "size": (
                "With a size chosen, a cast gains that share of a level at the caster's own "
                "level, and Cast power is not used. Blank keeps Cast power."
            ),
            "min_bond_tier": (
                "A thread-anchor bond at or above this tier reaches the strength. "
                "0 means the strength is not reached this way."
            ),
            "min_severity": (
                "A feeling condition at or above this severity reaches the strength. "
                "0 means the strength is not reached this way."
            ),
            "pull_levels": (
                "Thread levels as players read them, like a skill's: a thread pulled with "
                "this resonance reads this many levels higher. Perks scale one step for every "
                "ten levels, so a boost that would not raise a thread's step does nothing."
            ),
            "dig_deep_scale_percent": (
                "Percent a Dig deep surge grows when the resonance named is kindled at this "
                "strength. A Rally that names one of the ally's kindled resonances grows by the "
                "same percent."
            ),
        }


class ConfigRowsFormSet(BaseModelFormSet):
    """The rows of a table the Kindling config page edits beside its own one row.

    The admin builds every inline's formset with the parent row as ``instance``; these
    tables hang off no parent, so the argument is dropped.
    """

    def __init__(self, *args, instance=None, save_as_new=False, **kwargs):
        del instance, save_as_new
        super().__init__(*args, **kwargs)

    @classmethod
    def get_default_prefix(cls) -> str:
        """The model's name, as an inline's reverse name would be: three of these on one
        page must not all be ``form``."""
        return cls.model.__name__.lower()


class _NoParentInlineChecks(InlineModelAdminChecks):
    """Skip the check that the inline's model has a foreign key to the parent model."""

    def _check_relation(self, obj, parent_model):  # noqa: ARG002
        return []

    def _check_exclude_of_parent_model(self, obj, parent_model):  # noqa: ARG002
        return []


class ConfigRowsInline(admin.TabularInline):
    """A tabular inline over a whole table, on the page of a singleton that owns none of it.

    ``note`` is the help line shown under the table (the demo's "Staff can rename each
    strength..."). The singleton's change page then edits its own row and these tables in one
    form, one submit and one transaction, with the admin's own save and refused-save handling.
    """

    formset = ConfigRowsFormSet
    checks_class = _NoParentInlineChecks
    template = "admin/magic/kindling_config_inline.html"
    note = ""

    def get_formset(self, request, obj=None, **kwargs):
        fields = kwargs.pop("fields", None) or flatten_fieldsets(self.get_fieldsets(request, obj))
        exclude = list(self.get_readonly_fields(request, obj)) or None
        return modelformset_factory(
            self.model,
            form=self.form,
            formset=self.formset,
            fields=fields,
            exclude=exclude,
            formfield_callback=partial(self.formfield_for_dbfield, request=request),
            extra=self.get_extra(request, obj),
            min_num=self.get_min_num(request, obj),
            max_num=self.get_max_num(request, obj),
            can_delete=self.can_delete and self.has_delete_permission(request, obj),
            **kwargs,
        )


class KindledStrengthTierInline(ConfigRowsInline):
    """What each strength is called, what reaches it and what it gives (screen 8)."""

    model = KindledStrengthTier
    form = KindledStrengthTierForm
    # The three rows are seeded. Their rank is what every stored strength means, so it is
    # shown here but never edited, and no row is added or removed from this page.
    extra = 0
    max_num = 0
    can_delete = False
    readonly_fields = ["rank"]
    verbose_name_plural = "What each strength gives"
    fields = [
        "name",
        "rank",
        "min_bond_tier",
        "min_severity",
        "pull_levels",
        "cast_power",
        "size",
        "give_in_max_depth",
        "give_in_bonus_percent",
        "give_in_ease_tenths",
        "dig_deep_scale_percent",
        "earn_percent",
    ]

    def has_add_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False

    note = (
        "One row per strength, so the gains follow a curve, not a fixed step per point. Staff "
        "can rename each strength and tune its numbers; the game only knows their order."
    )


class RallyKindlingStrengthInline(StrengthByNameMixin, ConfigRowsInline):
    """The strength a roll's result kindles at: Rally and moment readers (screen 8, #5614)."""

    model = RallyKindlingStrength
    extra = 1
    verbose_name_plural = "A roll's result kindles at"
    fields = ["outcome_tier", "strength"]
    note = (
        "Read by a Rally, by a pose that points at a roll, and by a roll at long odds. A failed "
        "Rally kindles nothing. A pose or a long-odds roll with no row for its result kindles "
        "at the lowest strength."
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "outcome_tier":  # noqa: STRING_LITERAL - a model field name
            field.label = "The roll's result"
        return field


class KindledDeedAwardInline(ConfigRowsInline):
    """What a kindled deed earns per roll result, before the strength's share (screen 8)."""

    model = KindledDeedAward
    extra = 1
    verbose_name_plural = "Earned per result"
    fields = ["outcome_tier", "amount"]
    note = "Before the strength's Earned share. A result with no row earns nothing."

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "outcome_tier":  # noqa: STRING_LITERAL - a model field name
            field.label = "Result"
        elif db_field.name == "amount":  # noqa: STRING_LITERAL - a model field name
            field.label = "Earned"
        return field


class ThreadKindlingSituationForm(forms.ModelForm):
    """A kindling row that names no resonance and no affinity (#5347).

    Only the situations that kindle the resonances of a thread she holds can be picked; the
    row's resonance and affinity are never on the form, so they stay empty.
    """

    class Meta:
        model = KindlingSituation
        fields = [
            "situation",
            "threshold_percent",
            "strength",
            "is_active",
            "display_order",
            "reason_text",
        ]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        situation = cast(forms.ChoiceField, self.fields["situation"])
        situation.choices = [
            ("", "---------"),
            *(
                (value, label)
                for value, label in Situation.choices
                if value in THREAD_KINDLING_SITUATIONS
            ),
        ]


class ThreadKindlingSituationInline(StrengthByNameMixin, ConfigRowsInline):
    """The kindling rows that name no resonance and no affinity (#5347).

    "Someone she has a thread to is in danger here" and "Covenant members present are in bad
    shape together" kindle the resonances of a thread she holds, so their rows can hang off no
    Resonance or Affinity page. They are listed and authored here instead.
    """

    model = KindlingSituation
    form = ThreadKindlingSituationForm
    extra = 1
    blank_strength_label = "From the source"
    verbose_name = "situation that kindles her threads"
    verbose_name_plural = "What kindles the resonances of her threads"
    fields = [
        "situation",
        "threshold_percent",
        "strength",
        "is_active",
        "display_order",
        "reason_text",
    ]
    note = (
        "These rows name no resonance: each kindles the resonances of the thread the "
        "situation finds. A covenant row needs its threshold and a strength."
    )

    def get_queryset(self, request: HttpRequest):
        return (
            super().get_queryset(request).filter(resonance__isnull=True, for_affinity__isnull=True)
        )


class AnimaRitualResonanceAwardInline(ConfigRowsInline):
    """What an Anima ritual with a partner earns per roll result (#5181)."""

    model = AnimaRitualResonanceAward
    extra = 1
    verbose_name_plural = "Anima ritual earns"
    fields = ["outcome_tier", "amount"]
    note = (
        "Resonance an Anima ritual with a partner earns, before the strength's Earned share "
        "when the ritual's resonance is kindled. A result with no row earns nothing."
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "outcome_tier":  # noqa: STRING_LITERAL - a model field name
            field.label = "Result"
        elif db_field.name == "amount":  # noqa: STRING_LITERAL - a model field name
            field.label = "Earned"
        return field


@admin.register(KindlingConfig)
class KindlingConfigAdmin(admin.ModelAdmin):
    """The one Kindling config page (#5124, screen 8).

    Its change form edits the harm property and, on the same page and in the same submit,
    the strength table, Rally's table and the earned table. The list page opens the single
    row, creating it the first time.
    """

    change_form_template = "admin/magic/kindlingconfig/change_form.html"
    fields = ["harm_property", "recorded_act_days", "mood_fatigue_cost"]
    autocomplete_fields = ["harm_property"]
    inlines = [
        KindledStrengthTierInline,
        RallyKindlingStrengthInline,
        KindledDeedAwardInline,
        AnimaRitualResonanceAwardInline,
        ThreadKindlingSituationInline,
    ]

    def changelist_view(
        self,
        request: HttpRequest,
        extra_context: dict | None = None,  # noqa: ARG002
    ):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        config, _ = KindlingConfig.objects.get_or_create(pk=1)
        return HttpResponseRedirect(reverse("admin:arxii_kindlingconfig_change", args=(config.pk,)))

    def has_add_permission(self, request: HttpRequest) -> bool:
        return not KindlingConfig.objects.cached_exists() and super().has_add_permission(request)

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False


class PlayRowAdmin(admin.ModelAdmin):
    """Rows play writes (#5124): staff inspect them, nobody adds, edits or deletes by hand."""

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False


class PrimumStepForm(forms.ModelForm):
    """The step row's form: staff-facing column names (#5125)."""

    class Meta:
        model = PrimumStep
        fields = ["rank", "name", "starts_at", "points", "item_quality"]
        labels = {
            "rank": "Order",
            "name": "Name",
            "starts_at": "Starts at",
            "points": "Points",
            "item_quality": "Crafted item quality",
        }
        help_texts = {
            "rank": "1 is the least Primum. The game knows only this order.",
            "starts_at": "The least Primum a place or creature holds to read as this step.",
            "points": "What a source at this step is worth toward a caster's power.",
            "item_quality": "The quality a crafted Primum item has at this step. Can be blank.",
        }


class ResonanceChargeStepForm(forms.ModelForm):
    """The charge step row's form: staff-facing column names (#3771)."""

    class Meta:
        model = ResonanceChargeStep
        fields = [
            "rank",
            "name",
            "starts_at",
            "resist_difficulty_level",
            "kindled_strength",
            "added_share",
            "failure_harm",
            "botch_harm",
        ]
        labels = {
            "rank": "Rank",
            "name": "Name",
            "starts_at": "Starts at",
            "resist_difficulty_level": "Resist difficulty level",
            "kindled_strength": "Kindled strength",
            "added_share": "Added Abyssal share",
            "failure_harm": "Harm severity on a failure",
            "botch_harm": "Harm severity on a Critical Failure",
        }
        help_texts = {
            "rank": "1 is the weakest step. A higher rank is a stronger charge.",
            "starts_at": "The least charge a room holds in a resonance to read as this step.",
            "failure_harm": (
                "Severity the harm condition is applied at on a failed resist. Blank: no harm."
            ),
            "botch_harm": (
                "Severity the harm condition is applied at on a Critical Failure. Blank: no harm."
            ),
        }


class SubstancePowerStepForm(forms.ModelForm):
    """The power curve row's form (#5125)."""

    class Meta:
        model = SubstancePowerStep
        fields = ["points_reached", "power"]
        labels = {"points_reached": "Points", "power": "Power"}
        help_texts = {
            "points_reached": "The summed Primum points a caster must reach.",
            "power": "The power a caster who reaches those points gains.",
        }


class HarvestOutcomeForm(forms.ModelForm):
    """The harvest result row's form (#5125)."""

    class Meta:
        model = HarvestOutcome
        fields = ["outcome_tier", "amount_taken", "quantity", "quality_tier"]
        labels = {
            "outcome_tier": "Check result",
            "amount_taken": "Primum drawn out",
            "quantity": "Items received",
            "quality_tier": "Quality",
        }
        help_texts = {
            "amount_taken": (
                "Primum taken out of the place or creature. It gives up only what it has."
            ),
            "quality_tier": "The quality of the Primum items received.",
        }


class PrimumStepInline(ConfigRowsInline):
    """How much Primum a place or creature holds, in named steps, and what each is worth."""

    model = PrimumStep
    form = PrimumStepForm
    extra = 1
    verbose_name_plural = "Primum steps"
    fields = ["rank", "name", "starts_at", "points", "item_quality"]
    note = (
        "A place's amount is shown as the highest step whose Starts at it has reached. Points "
        "are what a source at that step is worth to a caster. Staff can rename a step; the "
        "game knows only their order."
    )


class ResonanceChargeStepInline(ConfigRowsInline):
    """How charged a room is in a resonance, in named steps."""

    model = ResonanceChargeStep
    form = ResonanceChargeStepForm
    extra = 1
    verbose_name_plural = "Resonance charge steps"
    fields = [
        "rank",
        "name",
        "starts_at",
        "resist_difficulty_level",
        "kindled_strength",
        "added_share",
        "failure_harm",
        "botch_harm",
    ]
    note = (
        "A place reads as the highest step its charge reaches. A blank effect is off. "
        "Rank: 1 is the weakest step. A higher rank is a stronger charge."
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "kindled_strength":  # noqa: STRING_LITERAL - a model field name
            # A plain select: the strengths are edited on the Kindling config page, and the
            # add and edit icons do not fit an eight-column table.
            field.widget.can_add_related = False
            field.widget.can_change_related = False
            field.widget.can_delete_related = False
            field.widget.can_view_related = False
        return field


class SubstancePowerStepInline(ConfigRowsInline):
    """The power a caster's summed Primum points reach, so each extra source adds less."""

    model = SubstancePowerStep
    form = SubstancePowerStepForm
    extra = 1
    verbose_name_plural = "Power curve"
    fields = ["points_reached", "power"]
    note = (
        "A caster's total points read the highest Points reached that they meet, and give that "
        "Power. A caster below the lowest Points gets none. Raise Points faster than Power so "
        "each extra source adds less."
    )


class HarvestOutcomeInline(ConfigRowsInline):
    """What each result of a harvest check yields."""

    model = HarvestOutcome
    form = HarvestOutcomeForm
    extra = 1
    verbose_name_plural = "What a harvest gives"
    fields = ["outcome_tier", "amount_taken", "quantity", "quality_tier"]
    note = "A check result with no row yields nothing."


class ResonanceEnvironmentConfigForm(forms.ModelForm):
    """The config row's form: staff-facing names for resisting a place (#3771)."""

    class Meta:
        model = ResonanceEnvironmentConfig
        fields = [
            "base_coefficient",
            "caster_power_scalar",
            "balanced_band",
            "backfire_base_difficulty_level",
            "backfire_difficulty_per_magnitude_tenths",
            "defile_degrade_per_cast",
            "defile_spread_per_cast",
            "defile_corruption_per_cast",
            "resist_check_type",
            "resist_fatigue_cost",
            "substance_place_cap_pct",
            "unmet_surroundings_penalty_pct",
            "substance_related_share_pct",
            "substance_power_cap",
            "substance_conjure_anima",
            "harvest_check_type",
            "harvest_skill",
            "harvest_thread_bonus",
            "harvest_ap_cost",
            "harvest_fatigue_cost",
            "updated_by",
        ]
        labels = {
            "resist_check_type": "Resist check",
            "resist_fatigue_cost": "Mental fatigue per resist",
        }
        help_texts = {
            "resist_check_type": (
                "Rolled when a place tests a cast. Do not give it Reflection or Heroism: "
                "the cast adds one."
            ),
            "resist_fatigue_cost": "Charged for every resist and Break Free roll.",
        }


@admin.register(ResonanceEnvironmentConfig)
class ResonanceEnvironmentConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for the resonance-environment primitive."""

    form = ResonanceEnvironmentConfigForm
    autocomplete_fields = ["updated_by"]

    list_display = (
        "pk",
        "base_coefficient",
        "caster_power_scalar",
        "balanced_band",
        "backfire_base_difficulty_level",
        "backfire_difficulty_per_magnitude_tenths",
        "updated_at",
    )

    inlines = [
        ResonanceChargeStepInline,
        PrimumStepInline,
        SubstancePowerStepInline,
        HarvestOutcomeInline,
    ]

    _SUBSTANCE_FIELDS = (
        "substance_place_cap_pct",
        "unmet_surroundings_penalty_pct",
    )

    _PRIMUM_FIELDS = (
        "substance_related_share_pct",
        "substance_power_cap",
        "substance_conjure_anima",
        "harvest_check_type",
        "harvest_skill",
        "harvest_thread_bonus",
        "harvest_ap_cost",
        "harvest_fatigue_cost",
    )

    _RESIST_FIELDS = (
        "resist_check_type",
        "resist_fatigue_cost",
    )

    def get_fieldsets(self, request, obj=None):
        """The existing settings, the #5018 gift-substance numbers, the Primum numbers, then
        the settings for resisting a place (#3771), beside the charge steps below them."""
        grouped = {*self._SUBSTANCE_FIELDS, *self._PRIMUM_FIELDS, *self._RESIST_FIELDS}
        fields = [f for f in self.get_fields(request, obj) if f not in grouped]
        return [
            (None, {"fields": fields}),
            ("Gift substance", {"fields": list(self._SUBSTANCE_FIELDS)}),
            ("Substances and Primum", {"fields": list(self._PRIMUM_FIELDS)}),
            ("Resisting a place", {"fields": list(self._RESIST_FIELDS)}),
        ]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not ResonanceEnvironmentConfig.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(Kindling)
class KindlingAdmin(PlayRowAdmin):
    """A kindling a Rally, a GM or a clear moment wrote for the length of a fight or scene
    (#5124, #5618). ``situation_row`` names the moment's row and is empty for the rest."""

    list_display = [
        "id",
        "character_sheet",
        "resonance",
        "strength",
        "source",
        "situation_row",
        "encounter",
        "scene",
        "kindled_by",
        "created_at",
    ]
    list_filter = ["source", "strength", "resonance"]
    list_select_related = [
        "character_sheet",
        "resonance",
        "encounter",
        "scene",
        "kindled_by",
        "situation_row__resonance",
    ]
    raw_id_fields = ["character_sheet", "kindled_by", "scene", "encounter"]
    date_hierarchy = "created_at"


@admin.register(MoodDeclaration)
class MoodDeclarationAdmin(PlayRowAdmin):
    """A mood a player declared and the reason she wrote, kept after the scene (#5614)."""

    list_display = ["id", "character_sheet", "mood", "depth_added", "scene", "created_at"]
    list_filter = ["mood"]
    list_select_related = ["character_sheet", "mood", "scene"]
    search_fields = ["reason"]
    raw_id_fields = ["character_sheet", "scene"]
    date_hierarchy = "created_at"


@admin.register(Reflection)
class ReflectionAdmin(PlayRowAdmin):
    """What a piece of writing reflects on, and what the writer does with it (#5124, #5177)."""

    list_display = [
        "id",
        "character_sheet",
        "choice",
        "resonance",
        "grant",
        "tether",
        "rite",
        "created_at",
    ]
    list_filter = ["choice", "resonance"]
    list_select_related = ["character_sheet", "resonance", "grant", "tether", "rite"]
    raw_id_fields = ["character_sheet", "grant", "tether", "interaction", "journal_entry", "rite"]
    date_hierarchy = "created_at"


class RecordedActSuggestionInline(admin.TabularInline):
    """What situations suggested for one recorded act, read-only (#5327)."""

    model = RecordedActSuggestion
    formset = OneRowPerFormSet
    extra = 0
    can_delete = False
    fields = ["resonance", "strength", "reason"]
    readonly_fields = ["resonance", "strength", "reason"]

    def has_add_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False


@admin.register(RecordedAct)
class RecordedActAdmin(PlayRowAdmin):
    """An act a player character took, waiting to be marked or already marked (#5327)."""

    list_display = [
        "id",
        "character_sheet",
        "label",
        "outcome",
        "fatigue_category",
        "marked_grant",
        "created_at",
    ]
    list_filter = ["fatigue_category", "outcome"]
    list_select_related = ["character_sheet", "outcome", "marked_grant"]
    raw_id_fields = [
        "character_sheet",
        "target_sheet",
        "target_persona",
        "check_type",
        "marked_grant",
        "marked_interaction",
        "marked_journal_entry",
    ]
    inlines = [RecordedActSuggestionInline]
    date_hierarchy = "created_at"


@admin.register(RecordedActSuggestion)
class RecordedActSuggestionAdmin(PlayRowAdmin):
    """A resonance a situation suggested for a recorded act (#5327)."""

    list_display = ["id", "act", "resonance", "strength"]
    list_select_related = ["act", "resonance", "strength"]
    raw_id_fields = ["act"]


@admin.register(SettlingRite)
class SettlingRiteAdmin(PlayRowAdmin):
    """One performed rite of settling: where, the roll's outcome and its share (#5124)."""

    list_display = ["id", "character_sheet", "scene", "outcome", "share", "performed_at"]
    list_filter = ["outcome"]
    list_select_related = ["character_sheet", "scene", "outcome"]
    raw_id_fields = ["character_sheet", "scene"]
    date_hierarchy = "performed_at"


@admin.register(ThreadPerk)
class ThreadPerkAdmin(ThreadPerkAdminBase):
    """The one catalog of thread perks, for every kind of thread (#4458).

    A perk says which threads it fits, when a thread can buy it, what it costs and what it
    does. The cost is worked out from the value and the limits and is never typed in. The
    form refuses a target that does not match the thread kind, a second target, and a
    perk that requires itself.
    """

    inlines = [
        ThreadPerkLimitInline,
        ThreadPerkDamageProfileInline,
        ThreadPerkAppliedConditionInline,
        PerkSituationalBonusInline,
        *PERK_REQUIREMENT_INLINES,
    ]


class ThreadPerkHoldingAdminForm(forms.ModelForm):
    """A held perk's text, refusing a look or sight text that could not be filled."""

    class Meta:
        model = ThreadPerkHolding
        fields = (
            "custom_name",
            "custom_description",
            "custom_look_text",
            "custom_sight_text",
        )

    def clean_custom_look_text(self) -> str:
        return check_persona_line(self.cleaned_data["custom_look_text"])

    def clean_custom_sight_text(self) -> str:
        return check_persona_line(self.cleaned_data["custom_sight_text"])


@admin.register(ThreadPerkHolding)
class ThreadPerkHoldingAdmin(EditOnlyAdmin):
    """The text a player wrote for a held perk, for staff to correct (#5403)."""

    form = ThreadPerkHoldingAdminForm
    list_display = ["__str__", "perk", "thread", "refunded_at"]
    list_select_related = ["perk", "thread"]
    search_fields = ["custom_name", "perk__name", "thread__owner__character__db_key"]
    fields = [
        "thread",
        "perk",
        "points_spent",
        "acquired_at",
        "refunded_at",
        "custom_name",
        "custom_description",
        "custom_look_text",
        "custom_sight_text",
    ]
    readonly_fields = ["thread", "perk", "points_spent", "acquired_at", "refunded_at"]


class MagicalAlterationTemplateAdminForm(forms.ModelForm):
    """A mage scar, with the sight text its condition holds.

    ``sight_text`` is a column of the scar's condition, beside the condition's other
    two texts. It is written only when staff change it here.

    It has no ``Meta``: the admin builds the model form, with every column.
    """

    sight_text = forms.CharField(
        required=False, label="Sight text", widget=forms.Textarea(attrs={"rows": 3})
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["sight_text"].initial = self.instance.condition_template.sight_text

    def clean_sight_text(self) -> str:
        value = self.cleaned_data["sight_text"]
        # Only a text staff change is checked: it is the only one that is written.
        if "sight_text" in self.changed_data:  # noqa: STRING_LITERAL
            check_persona_line(value)
        return value


@admin.register(MagicalAlterationTemplate)
class MagicalAlterationTemplateAdmin(admin.ModelAdmin):
    form = MagicalAlterationTemplateAdminForm
    list_display = ["__str__", "tier", "kind", "marks_body", "body_region", "is_library_entry"]
    list_select_related = ["condition_template"]
    list_filter = ["tier", "kind", "is_library_entry", "marks_body", "body_region"]
    search_fields = ["condition_template__name"]
    autocomplete_fields = ["condition_template", "origin_resonance", "resonance", "parent_template"]
    raw_id_fields = ["authored_by"]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        # A form field name, not a discriminator.
        if "sight_text" in form.changed_data:  # noqa: STRING_LITERAL
            condition = obj.condition_template
            # No form is bound to the condition, so a failed save has to be told to keep it.
            keep_for_this_admin_post(condition)
            condition.sight_text = form.cleaned_data["sight_text"]
            condition.save(update_fields=["sight_text"])


class CharacterScarLookAdminForm(forms.ModelForm):
    """A character's own scar spot and sight text, checked as the player's save checks it."""

    class Meta:
        model = CharacterScarLook
        fields = ("body_region", "sight_text")

    def clean_body_region(self) -> str:
        value = self.cleaned_data["body_region"]
        problems = scar_look_problems(value, "", marks_body=self.instance.scar.marks_body)
        if problems:
            raise forms.ValidationError(problems[0])
        return value

    def clean_sight_text(self) -> str:
        value = self.cleaned_data["sight_text"]
        problems = scar_look_problems("", value)
        if problems:
            raise forms.ValidationError(problems[0])
        return value


@admin.register(CharacterScarLook)
class CharacterScarLookAdmin(EditOnlyAdmin):
    """The spot and sight text a player wrote for a Mage Scar, for staff to correct (#5403)."""

    form = CharacterScarLookAdminForm
    list_display = ["__str__", "body_region"]
    list_select_related = ["character", "scar__condition_template"]
    search_fields = ["character__character__db_key", "scar__condition_template__name"]
    fields = ["character", "scar", "body_region", "sight_text"]
    readonly_fields = ["character", "scar"]
    # read-only: no widget is rendered
    large_table_widget_exempt = ["character"]


@admin.register(ThreadPerkConfig)
class ThreadPerkConfigAdmin(admin.ModelAdmin):
    """Singleton perk tuning: the action points a refund takes (#4759, #4458)."""

    list_display = ("pk", "refund_ap_cost", "updated_at", "updated_by")
    autocomplete_fields = ["updated_by"]
    fields = ("refund_ap_cost", "perk_points_note", "updated_by")
    readonly_fields = ("perk_points_note",)

    @admin.display(description="Perk points")
    def perk_points_note(self, obj: ThreadPerkConfig | None) -> str:  # noqa: ARG002
        """Where the points a thread earns are set: they are not a number on this page."""
        return format_html(
            "Perk points are set in the Thread perk points lane on the "
            '<a href="{}#panel-scaling">Scaling settings page</a>. '
            '<a href="{}">Open the lane rows</a>.',
            reverse("admin_tuning"),
            points_lane_link(),
        )

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not ThreadPerkConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False
