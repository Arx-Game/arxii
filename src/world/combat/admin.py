"""Django admin configuration for the combat system."""

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.http import HttpRequest

from world.admin_utils import OneRowPerFormSet, fieldsets_with_own_section
from world.combat.constants import COMBO_MIN_SLOTS
from world.combat.models import (
    BossPhase,
    BreakBarConfig,
    BreakBarContribution,
    Clash,
    ClashConfig,
    ClashContribution,
    ClashRound,
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatOpponentMove,
    CombatParticipant,
    CombatPull,
    CombatPullResolvedEffect,
    CombatRoundAction,
    ComboDefinition,
    ComboLearning,
    ComboSignature,
    ComboSlot,
    CreaturePhaseTemplate,
    CreatureTemplate,
    EncounterAftermathRule,
    EncounterOutcomeMapping,
    EncounterScalingConfig,
    EngagementLock,
    EscalationCurve,
    FleeConfig,
    FleeTierModifier,
    ImpactGradeShare,
    MitigationByGap,
    MovementConfig,
    NpcTacticsConfig,
    OpponentTierTemplate,
    PendingSelection,
    ResistanceProfile,
    ResistanceProfileEntry,
    RiskScalingModifier,
    SocialManeuverConfig,
    SpectacleConfig,
    SpectacleReactionLine,
    SpectacleRecord,
    StakesEscalationModifier,
    StakesLevelRequirement,
    StrainBurnReach,
    StrainConfig,
    SurgeDegreeBand,
    SurgeTuning,
    ThreatPool,
    ThreatPoolEntry,
    ThreatRecord,
)
from world.combat.surge_bands import validate_surge_bands
from world.magic.models import CreaturePrimum, PullBurnPart


class CombatOpponentInline(admin.TabularInline):
    model = CombatOpponent
    extra = 0
    fields = ["name", "persona", "tier", "health", "max_health", "status", "threat_pool"]


class CombatParticipantInline(admin.TabularInline):
    model = CombatParticipant
    formset = OneRowPerFormSet
    extra = 0
    raw_id_fields = ["covenant_role"]
    fields = ["character_sheet", "covenant_role"]


@admin.register(CombatEncounter)
class CombatEncounterAdmin(admin.ModelAdmin):
    autocomplete_fields = ["duel_winner", "room", "scene"]
    list_display = [
        "id",
        "encounter_type",
        "round_number",
        "status",
        "risk_level",
        "stakes_level",
        "created_at",
    ]
    list_filter = ["encounter_type", "status", "risk_level", "stakes_level"]
    inlines = [CombatOpponentInline, CombatParticipantInline]


class BossPhaseInline(admin.TabularInline):
    model = BossPhase
    formset = OneRowPerFormSet
    extra = 0
    fields = [
        "phase_number",
        "threat_pool",
        "soak_value",
        "probing_threshold",
        "health_trigger_percentage",
    ]


class BreakBarContributionInline(admin.TabularInline):
    model = BreakBarContribution
    fk_name = "opponent"
    extra = 0
    fields = ["round_number", "kind", "participant", "effect_type", "amount", "created_at"]
    readonly_fields = ["created_at"]
    raw_id_fields = ["participant", "effect_type"]


@admin.register(CombatOpponent)
class CombatOpponentAdmin(admin.ModelAdmin):
    autocomplete_fields = [
        "objectdb",
        "persona",
        "voice_persona",
        "summoned_by",
        "reinforces",
        "resistance_profile",
    ]
    search_fields = ["name"]
    list_display = [
        "name",
        "persona",
        "encounter",
        "tier",
        "health",
        "max_health",
        "status",
        "affinity",
        "reinforces",
    ]
    list_filter = ["tier", "status", "affinity"]
    inlines = [BossPhaseInline, BreakBarContributionInline]


@admin.register(CombatParticipant)
class CombatParticipantAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character_sheet"]
    list_display = ["character_sheet", "encounter", "covenant_role"]


class ThreatPoolEntryInline(admin.TabularInline):
    model = ThreatPoolEntry
    formset = OneRowPerFormSet
    extra = 0
    fields = [
        "name",
        "attack_category",
        "base_damage",
        "taunt_potency",
        "defense_check_type",
        "weight",
        "targeting_mode",
        "hit_narration",
        "miss_narration",
    ]


@admin.register(ThreatPool)
class ThreatPoolAdmin(admin.ModelAdmin):
    list_display = ["name"]
    search_fields = ["name"]
    inlines = [ThreatPoolEntryInline]


@admin.register(ThreatPoolEntry)
class ThreatPoolEntryAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "pool",
        "attack_category",
        "base_damage",
        "attack_size",
        "attack_shape",
        "taunt_potency",
        "defense_check_type",
        "weight",
        "targeting_mode",
        "covers_place",
    ]
    list_filter = [
        "attack_category",
        "targeting_mode",
        "target_selection",
        "defense_check_type",
        "covers_place",
        "attack_shape",
    ]


@admin.register(BossPhase)
class BossPhaseAdmin(admin.ModelAdmin):
    list_display = [
        "opponent",
        "phase_number",
        "soak_value",
        "probing_threshold",
        "health_trigger_percentage",
    ]


@admin.register(CombatRoundAction)
class CombatRoundActionAdmin(admin.ModelAdmin):
    autocomplete_fields = [
        "cast_resonance",
        "fury_resonance",
        "interaction",
        "item_instance",
        "redirect_object_target",
        "volatile_object_target",
    ]
    list_display = [
        "participant",
        "round_number",
        "focused_category",
        "effort_level",
    ]
    list_filter = ["focused_category", "effort_level"]


@admin.register(CombatOpponentAction)
class CombatOpponentActionAdmin(admin.ModelAdmin):
    list_display = ["opponent", "round_number", "threat_entry"]


@admin.register(CombatOpponentMove)
class CombatOpponentMoveAdmin(admin.ModelAdmin):
    list_display = ["opponent", "round_number", "kind", "goal_position", "fired"]
    list_filter = ["kind"]
    raw_id_fields = ["opponent", "goal_position", "barrier_edge", "threat_entry"]


class ComboSlotInline(admin.TabularInline):
    model = ComboSlot
    formset = OneRowPerFormSet
    extra = 0
    min_num = COMBO_MIN_SLOTS
    validate_min = True
    fields = ["slot_number", "required_action_type", "resonance_requirement"]


@admin.register(ComboDefinition)
class ComboDefinitionAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "slug",
        "hidden",
        "bypass_soak",
        "bonus_damage",
        "minimum_probing",
        "discovery_achievement",
    ]
    list_filter = ["hidden", "bypass_soak", "is_finisher"]
    search_fields = ["name", "slug"]
    autocomplete_fields = ["required_progress_condition"]
    prepopulated_fields = {"slug": ("name",)}
    inlines = [ComboSlotInline]


@admin.register(ComboSlot)
class ComboSlotAdmin(admin.ModelAdmin):
    list_display = ["combo", "slot_number", "required_action_type", "resonance_requirement"]
    list_filter = ["required_action_type"]


@admin.register(ComboLearning)
class ComboLearningAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character_sheet"]
    list_display = ["character_sheet", "combo", "learned_via", "learned_at", "use_count"]
    list_filter = ["learned_via"]


@admin.register(ComboSignature)
class ComboSignatureAdmin(admin.ModelAdmin):
    list_display = ["covenant", "combo", "signature_name", "unlock_threshold"]
    list_filter = ["covenant"]
    search_fields = ["signature_name", "combo__name"]


class CombatPullResolvedEffectInline(admin.TabularInline):
    model = CombatPullResolvedEffect
    extra = 0
    fields = [
        "kind",
        "authored_value",
        "level_multiplier",
        "scaled_value",
        "vital_target",
        "source_thread",
        "source_thread_level",
        "source_tier",
        "granted_capability",
        "capability_grant_value",
        "narrative_snippet",
    ]
    raw_id_fields = ["source_thread", "granted_capability"]


class PullBurnPartInline(admin.TabularInline):
    """The resonances burned into this pull, frozen at declaration (#5347); read only."""

    model = PullBurnPart
    fk_name = "combat_pull"
    formset = OneRowPerFormSet
    extra = 0
    can_delete = False
    fields = [
        "resonance",
        "requested",
        "reached",
        "valued_points",
        "strain_units",
        "hasty_fall",
        "forced",
    ]
    readonly_fields = fields

    def has_add_permission(
        self,
        request: HttpRequest,  # noqa: ARG002
        obj: CombatPull | None = None,  # noqa: ARG002
    ) -> bool:
        return False


@admin.register(CombatPull)
class CombatPullAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "participant",
        "encounter",
        "round_number",
        "tier",
        "resonance_spent",
        "anima_spent",
        "committed_at",
    ]
    list_filter = ["tier"]
    search_fields = [
        "participant__character_sheet__display_name",
        "encounter__id",
    ]
    raw_id_fields = ["participant", "encounter", "threads"]
    inlines = [CombatPullResolvedEffectInline, PullBurnPartInline]


@admin.register(CombatPullResolvedEffect)
class CombatPullResolvedEffectAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "pull",
        "kind",
        "scaled_value",
        "vital_target",
        "source_thread",
        "source_tier",
        "granted_capability",
        "capability_grant_value",
    ]
    list_filter = ["kind", "vital_target", "source_tier"]
    search_fields = ["narrative_snippet"]
    raw_id_fields = ["pull", "source_thread", "granted_capability"]


# =============================================================================
# Clash admin (Task 1.7)
# =============================================================================


class ClashContributionInline(admin.TabularInline):
    model = ClashContribution
    formset = OneRowPerFormSet
    extra = 0
    fields = [
        "character",
        "action_slot",
        "anima_committed",
        "check_outcome",
        "progress_delta",
        "was_overburn",
        "was_audere",
        "soulfray_severity_accrued",
    ]
    raw_id_fields = ["character", "check_outcome"]


class ClashRoundInline(admin.TabularInline):
    model = ClashRound
    formset = OneRowPerFormSet
    extra = 0
    fields = [
        "round_number",
        "pc_progress_delta",
        "npc_progress_delta",
        "progress_after",
    ]


@admin.register(Clash)
class ClashAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "flavor",
        "encounter",
        "npc_opponent",
        "status",
        "progress",
        "pc_win_threshold",
        "npc_win_threshold",
        "started_round",
        "resolved_round",
        "resolution",
    ]
    list_filter = ["flavor", "status", "resolution"]
    raw_id_fields = [
        "encounter",
        "npc_opponent",
        "initiator",
        "resolution_consequence_pool",
        "per_round_consequence_pool",
    ]
    inlines = [ClashRoundInline]


@admin.register(ClashRound)
class ClashRoundAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "clash",
        "round_number",
        "pc_progress_delta",
        "npc_progress_delta",
        "progress_after",
    ]
    list_filter = ["clash__flavor"]
    raw_id_fields = ["clash"]
    inlines = [ClashContributionInline]


@admin.register(BreakBarContribution)
class BreakBarContributionAdmin(admin.ModelAdmin):
    list_display = ["id", "opponent", "round_number", "kind", "participant", "amount"]
    list_filter = ["kind"]
    raw_id_fields = ["opponent", "participant", "effect_type"]


@admin.register(StrainConfig)
class StrainConfigAdmin(admin.ModelAdmin):
    autocomplete_fields = ["updated_by"]
    list_display = [
        "pk",
        "conversion_base",
        "diminishing_step",
        "diminishing_floor",
        "burn_per_intensity",
        "engagement_share_percent",
        "intensity_per_control_surrendered",
        "strain_check_type",
        "updated_at",
    ]
    list_select_related = ["strain_check_type"]
    raw_id_fields = ["strain_check_type"]

    def get_fieldsets(self, request, obj=None):
        """The default form, with the safe amount's number in its own section (#5347)."""
        return fieldsets_with_own_section(
            self.get_fields(request, obj),
            "Abyssal corruption and safe amount",
            ("safe_burn_per_spare_control",),
        )


@admin.register(StrainBurnReach)
class StrainBurnReachAdmin(admin.ModelAdmin):
    """#4736 - the share of a requested resonance burn reached, per outcome tier."""

    list_display = ("outcome_tier", "reach_percent")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


@admin.register(ClashConfig)
class ClashConfigAdmin(admin.ModelAdmin):
    autocomplete_fields = ["updated_by"]
    list_display = [
        "pk",
        "passive_anima_cap",
        "break_abandon_idle_rounds",
        "max_round_cap",
        "updated_at",
    ]


@admin.register(EscalationCurve)
class EscalationCurveAdmin(admin.ModelAdmin):
    list_display = ("name", "start_round", "intensity_step", "max_escalation_level")
    search_fields = ("name",)


class SurgeDegreeBandForm(forms.ModelForm):
    """Inline row form: the formset owns the cross-row rule, so skip the stored-sibling check."""

    def _post_clean(self) -> None:
        self.instance.validate_against_stored_siblings = False
        try:
            super()._post_clean()
        finally:
            # Drop the instance attribute so the idmapper-shared row reverts to the class
            # default for any later plain full_clean().
            del self.instance.validate_against_stored_siblings


class SurgeDegreeBandFormSet(OneRowPerFormSet):
    """Checks the in-flight set of bands is monotonic before it is saved (#4737)."""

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
        problems = validate_surge_bands(bands)
        if problems:
            raise ValidationError(problems)


class SurgeDegreeBandInline(admin.TabularInline):
    model = SurgeDegreeBand
    form = SurgeDegreeBandForm
    formset = SurgeDegreeBandFormSet
    extra = 0
    fields = ["outcome", "intensity", "control_change", "condition"]


@admin.register(SurgeTuning)
class SurgeTuningAdmin(admin.ModelAdmin):
    list_display = ("trigger_kind", "check_type", "potency_base", "potency_per_depth")
    inlines = [SurgeDegreeBandInline]


# =============================================================================
# Encounter scaling admin (#566)
# =============================================================================


@admin.register(OpponentTierTemplate)
class OpponentTierTemplateAdmin(admin.ModelAdmin):
    list_display = [
        "tier",
        "base_health",
        "base_soak",
        "base_probing_threshold",
        "base_swarm_count",
        "boss_phase_count",
        "base_actions_per_round",
        "force_weight_percent",
    ]
    list_filter = ["tier"]


class BreakBarConfigInline(admin.TabularInline):
    model = BreakBarConfig
    extra = 0


class CreaturePhaseTemplateInline(admin.TabularInline):
    model = CreaturePhaseTemplate
    formset = OneRowPerFormSet
    extra = 0
    fk_name = "creature_template"
    inlines = [BreakBarConfigInline]


class CreaturePrimumInline(admin.TabularInline):
    """The Primum a slain creature of this kind holds, one row per substance (#5125)."""

    model = CreaturePrimum
    formset = OneRowPerFormSet
    extra = 0
    verbose_name = "Primum it carries"
    verbose_name_plural = "Primum it carries"
    autocomplete_fields = ["substance"]
    fields = ["substance", "amount"]


@admin.register(CreatureTemplate)
class CreatureTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "tier", "threat_pool", "tactics", "speed_hops", "traversal")
    list_filter = ("tier", "tactics", "traversal")
    search_fields = ("name",)
    autocomplete_fields = ("resistance_profile",)
    # Drives, cause and faction rules are authored on the Standoff Profile Builder
    # (#4354), opened from this page's "Open the Standoff Profile Builder" tool.
    inlines = [CreaturePhaseTemplateInline, CreaturePrimumInline]


@admin.register(CreaturePhaseTemplate)
class CreaturePhaseTemplateAdmin(admin.ModelAdmin):
    list_display = ("creature_template", "phase_number", "soak_value", "damage_multiplier")
    list_filter = ("creature_template__tier",)
    inlines = [BreakBarConfigInline]


@admin.register(BreakBarConfig)
class BreakBarConfigAdmin(admin.ModelAdmin):
    list_display = ("boss_phase", "max_threshold", "vulnerability_rounds", "intensity_bonus")


@admin.register(RiskScalingModifier)
class RiskScalingModifierAdmin(admin.ModelAdmin):
    list_display = ["risk_level", "multiplier"]
    list_filter = ["risk_level"]


@admin.register(StakesLevelRequirement)
class StakesLevelRequirementAdmin(admin.ModelAdmin):
    list_display = [
        "stakes_level",
        "minimum_party_average_level",
        "minimum_gm_level",
    ]
    list_filter = ["stakes_level", "minimum_gm_level"]


@admin.register(EncounterScalingConfig)
class EncounterScalingConfigAdmin(admin.ModelAdmin):
    autocomplete_fields = ["updated_by"]
    list_display = [
        "pk",
        "baseline_party_size",
        "per_extra_member_pct",
        "per_avg_level_pct",
        "updated_at",
    ]


@admin.register(ThreatRecord)
class ThreatRecordAdmin(admin.ModelAdmin):
    list_display = ("encounter", "opponent", "participant", "threat_value")
    list_filter = ("encounter",)
    search_fields = ("opponent__name", "participant__character_sheet__character__db_key")


@admin.register(EngagementLock)
class EngagementLockAdmin(admin.ModelAdmin):
    list_display = (
        "encounter",
        "opponent",
        "participant",
        "status",
        "initiated_by",
        "started_round",
    )
    list_filter = ("status", "initiated_by")
    search_fields = (
        "opponent__name",
        "participant__character_sheet__character__db_key",
    )


@admin.register(PendingSelection)
class PendingSelectionAdmin(admin.ModelAdmin):
    list_display = ("selection_type", "participant", "encounter", "is_resolved")
    list_filter = ("selection_type",)
    readonly_fields = ("created_at", "resolved_at")
    raw_id_fields = ("participant", "encounter", "target_opponent")


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


@admin.register(EncounterOutcomeMapping)
class EncounterOutcomeMappingAdmin(admin.ModelAdmin):
    """#3831 - the (outcome, risk_level) -> CheckOutcome tier map for beat completion."""

    list_display = ["outcome", "risk_level", "check_outcome"]
    list_filter = ["outcome", "risk_level"]
    list_select_related = ["check_outcome"]
    autocomplete_fields = ["check_outcome"]


@admin.register(FleeConfig)
class FleeConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton authored flee-check wiring (#878)."""

    list_display = ["pk", "check_type", "base_difficulty_level", "updated_at"]
    autocomplete_fields = ["check_type", "consequence_pool", "updated_by"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not FleeConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(MovementConfig)
class MovementConfigAdmin(admin.ModelAdmin):
    """#4663 - the singleton authored movement wiring (the held-ground pass)."""

    list_display = [
        "pk",
        "held_ground_challenge",
        "dodge_anima_cost",
        "dodge_fatigue_cost",
        "reach_neighbour_at",
        "reach_two_places_at",
        "reach_anywhere_at",
        "strength_per_success_level_percent",
        "reaction_difficulty_step",
        "mitigation_level_gap_cap",
        "mitigation_leak_percent",
        "wound_cap_shrink_per_round",
        "reactive_save_max_cut",
        "steadying_capability",
        "steady_anima_cost",
        "steady_bonus_per_depth",
        "rally_ease_per_depth",
        "updated_at",
    ]
    autocomplete_fields = ["held_ground_challenge", "steadying_capability", "updated_by"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not MovementConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(SocialManeuverConfig)
class SocialManeuverConfigAdmin(admin.ModelAdmin):
    """#4739 - which check types and condition the social maneuvers use."""

    list_display = [
        "pk",
        "taunt_check_type",
        "demoralize_check_type",
        "parley_check_type",
        "rally_success_condition",
    ]
    list_select_related = [
        "taunt_check_type",
        "demoralize_check_type",
        "parley_check_type",
        "rally_success_condition",
    ]
    autocomplete_fields = [
        "taunt_check_type",
        "demoralize_check_type",
        "parley_check_type",
        "rally_success_condition",
    ]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not SocialManeuverConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(FleeTierModifier)
class FleeTierModifierAdmin(admin.ModelAdmin):
    """#3831 - the authored flee-difficulty modifier per opponent tier."""

    list_display = ["tier", "difficulty_modifier_tenths"]
    list_filter = ["tier"]


@admin.register(EncounterAftermathRule)
class EncounterAftermathRuleAdmin(admin.ModelAdmin):
    """#3831 - the authored aftermath wiring per (outcome, risk_level) cell."""

    list_display = ["outcome", "risk_level", "check_type", "base_difficulty_level"]
    list_filter = ["outcome", "risk_level"]
    list_select_related = ["check_type", "consequence_pool"]
    autocomplete_fields = ["check_type", "consequence_pool"]


@admin.register(StakesEscalationModifier)
class StakesEscalationModifierAdmin(admin.ModelAdmin):
    """#3831 - the authored stakes-level -> escalation coupling."""

    list_display = ["stakes_level", "intensity_step_bonus", "initial_surge", "default_curve"]
    list_filter = ["stakes_level"]
    list_select_related = ["default_curve"]
    autocomplete_fields = ["default_curve"]


@admin.register(SpectacleConfig)
class SpectacleConfigAdmin(admin.ModelAdmin):
    """The singleton spectacle tuning row (#4147)."""

    fieldsets = (
        (
            "Base hit per display",
            {
                "fields": (
                    "audere_entry_hit",
                    "ultimate_hit",
                    "ultimate_hit_per_success_level",
                    "crossing_hit",
                    "critical_technique_hit",
                    "critical_technique_hit_per_success_level",
                    "devastating_action_hit",
                )
            },
        ),
        (
            "What counts as a display",
            {
                "fields": (
                    "critical_technique_min_intensity",
                    "critical_technique_min_success_level",
                    "devastating_action_force_percent",
                )
            },
        ),
        (
            "Scaling",
            {
                "fields": (
                    "levels_per_step",
                    "percent_per_step",
                    "minimum_percent",
                    "mindless_percent",
                    "ally_gain_percent",
                )
            },
        ),
    )

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not SpectacleConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """The singleton cannot be deleted."""
        return False


@admin.register(NpcTacticsConfig)
class NpcTacticsConfigAdmin(admin.ModelAdmin):
    """The singleton NPC tactics tuning row (#4609)."""

    fields = ("bash_rounds_limit", "retreat_rounds_limit", "unanswered_hit_morale")

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not NpcTacticsConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """The singleton cannot be deleted."""
        return False


@admin.register(SpectacleReactionLine)
class SpectacleReactionLineAdmin(admin.ModelAdmin):
    list_display = ("reaction", "creature_template", "kind", "text")
    list_filter = ("reaction", "kind")
    autocomplete_fields = ("creature_template",)


@admin.register(SpectacleRecord)
class SpectacleRecordAdmin(admin.ModelAdmin):
    """Read-only play state: who already shook whom (#4147)."""

    list_display = ("opponent", "caster", "kind", "technique")
    list_select_related = ("opponent", "caster", "technique")
    raw_id_fields = ("opponent", "caster", "technique")

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        return False


@admin.register(ImpactGradeShare)
class ImpactGradeShareAdmin(admin.ModelAdmin):
    """The share of a level an impact roll's success level adds to the damage level (#5424)."""

    list_display = ["success_level", "share"]
    list_editable = ["share"]


@admin.register(MitigationByGap)
class MitigationByGapAdmin(admin.ModelAdmin):
    """The percent of a hit mitigation takes off at each toughness-to-damage gap (#5424)."""

    list_display = ["gap", "percent"]
    list_editable = ["percent"]


class ResistanceProfileEntryInline(admin.TabularInline):
    model = ResistanceProfileEntry
    extra = 1
    autocomplete_fields = ["damage_type"]


@admin.register(ResistanceProfile)
class ResistanceProfileAdmin(admin.ModelAdmin):
    """Levels a creature adds to its toughness per damage type, shared by many (#5424)."""

    list_display = ["name"]
    search_fields = ["name"]
    inlines = [ResistanceProfileEntryInline]
