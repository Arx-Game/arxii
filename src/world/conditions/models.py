"""
Conditions System Models

Conditions are persistent states on targets (characters, objects, rooms) that
modify capabilities, checks, and resistances. They can progress through stages,
interact with damage types, and interact with other conditions.

Design doc: docs/plans/2026-01-25-conditions-models-design.md
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils.functional import cached_property

from core.managers import ArxSharedMemoryManager, ArxSharedMemoryQuerySet
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from core.prefetched_lists import KeepsPrefetchedLists
from evennia_extensions.cached_property import (
    PopsParentRowsMixin,
    PrunedCachedProperty,
)
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.achievements.models import DiscoverableContent
from world.checks.constants import VOW_ONLY_SIZE_REFUSAL, ModifierSize, is_vow_only_size
from world.checks.models import OutcomeTierAward
from world.conditions.constants import (
    BREAK_FREE_WORDS,
    Allegiance,
    BreakFreeMode,
    BreakFreeOutcome,
    CompulsionForbidden,
    CompulsionResult,
    CompulsionWant,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    ControlLossFiresOn,
    DamageTickTiming,
    DurationType,
    ReactiveMoment,
    ResonanceEffectAction,
    StackBehavior,
    TreatmentTargetKind,
)
from world.conditions.types import AdvancementResistFailureKind
from world.contributors.models import CreditedContent
from world.mechanics.derived_amount_models import DerivedAmountMixin

if TYPE_CHECKING:
    from world.conditions.handlers import ConditionTemplateReactiveHandler
    from world.mechanics.models import Property
    from world.scenes.models import Persona

# FK string constants reused across many fields / NaturalKeyConfig dependency
# lists below. Centralized to avoid the duplicated-literal SonarCloud smell
# (python:S1192).
_CONSEQUENCE_POOL_FK = "arxii.ConsequencePool"
_CONDITION_TEMPLATE_FK = "arxii.ConditionTemplate"
_CONDITION_STAGE_FK = "arxii.ConditionStage"
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"
_POSITION_FK = "arxii.Position"
_CHECK_TYPE_FK = "arxii.CheckType"
_DAMAGE_TYPE_FK = "arxii.DamageType"

# =============================================================================
# Lookup Tables (SharedMemoryModel - cached, rarely change)
# =============================================================================


class ConditionCategory(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    High-level condition groupings.

    Examples: damage-over-time, debuff, buff, control, poison, environmental
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)

    alters_behavior = models.BooleanField(
        default=False,
        help_text=(
            "Conditions in this category change how a character BEHAVES "
            "(compulsion, charm, fear) rather than only their capabilities/stats. "
            "Behavior-altering effects on another PC require that PC's consent."
        ),
    )

    self_shakeable = models.BooleanField(
        default=False,
        help_text=(
            "The character may shake this off herself with breakfree, without it "
            "altering her behaviour."
        ),
    )

    grants_intangibility = models.BooleanField(
        default=False,
        help_text=(
            "Conditions in this category make the bearer incorporeal (smoke, ghost, sunk "
            "into earth): they hold no ground. They stay targetable; protection comes from "
            "the condition's resistance rows (#4742). Aggregated by is_intangible()."
        ),
    )

    conceals_from_perception = models.BooleanField(
        default=False,
        help_text=(
            "Conditions in this category make the bearer imperceptible to others "
            "(invisibility, magical concealment, stealth). Aggregated by is_concealed()."
        ),
    )

    adds_loss_of_self_skills = models.BooleanField(
        default=False,
        help_text=(
            "Resist and break-free rolls on conditions in this category add the skills "
            "mapped to Resisting loss of self (corruption, atavism, possession)."
        ),
    )

    # Which sight finds a hidden condition of this category (#5423). Blank: plain eyes and
    # skill can find it. The category points at the capability, never the reverse (ADR-0010).
    revealed_by = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revealed_categories",
        help_text=(
            "The capability a character studies with to find a hidden condition of this "
            "category, such as aura sight. Blank: anyone can find it with plain eyes and skill."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name_plural = "Condition Categories"

    def __str__(self) -> str:
        return self.name

    @cached_property
    def cached_conditions(self) -> list[ConditionTemplate]:
        """Fallback for Prefetch(..., to_attr='cached_conditions').

        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.
        """
        return list(self.conditions.all())


class CapabilityTypeManager(NaturalKeyManager):
    """Manager for CapabilityType with natural key support, plus cached_all() (#1871)."""


class CapabilityType(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Capabilities that can be restricted or enhanced by conditions.

    Examples: movement, speech, fine_manipulation, perception,
              magic_use, melee_attack, ranged_attack, concentration
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    innate_baseline = models.IntegerField(
        default=0,
        help_text=(
            "Default value every character has for this capability before "
            "modifiers/conditions, on the capability ladder (ADR-0164): 5 = an "
            "unimpaired mortal. Foundational capacities (awareness, movement, "
            "limb_use) and the senses (sight, hearing) set this to 5; "
            "granted/specialty capabilities leave it 0."
        ),
    )
    innate_level_tenths = models.PositiveSmallIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "The level every character has in this capability before modifiers and "
            "conditions, in tenths of a level on the check curve (10 = level 1, the "
            "unimpaired mortal). Foundational capacities and the senses are 10; "
            "granted or specialty capabilities leave it 0."
        ),
    )
    prerequisite = models.ForeignKey(
        "arxii.Prerequisite",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="capability_types",
        help_text="Capability-level prerequisite checked for ALL sources of this Capability.",
    )

    objects = CapabilityTypeManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class DamageType(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Types of damage that can be dealt or resisted.

    Examples: fire, cold, lightning, acid, poison, shadow,
              force, sound, radiant, psychic, abyssal, witchfire
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    # Link to magic resonance if applicable (one resonance = one damage type)
    resonance = models.OneToOneField(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="damage_type",
        help_text="Associated magical resonance, if any",
    )

    # Display
    color_hex = models.CharField(
        max_length=7,
        blank=True,
        help_text="Hex color for UI display (e.g., #FF4400 for fire)",
    )
    icon = models.CharField(max_length=100, blank=True)

    # Consequence pools — nullable so a fallback config default can apply
    wound_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="wound_pool_damage_types",
        help_text="Permanent-wound pool for this damage type. Null = use config default.",
    )
    death_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="death_pool_damage_types",
        help_text="Tiered death consequences for this damage type. Null → config default.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


# =============================================================================
# Condition Templates
# =============================================================================


class ConditionTemplate(NaturalKeyMixin, CreditedContent, DiscoverableContent, SharedMemoryModel):
    """
    Definition of a condition type.

    Examples: Burning, Frozen, Paralyzed, Poisoned (Paralytic),
              Empowered, Vulnerable, Channeling, Opening
    """

    name = models.CharField(max_length=100, unique=True)
    category = models.ForeignKey(
        ConditionCategory,
        on_delete=models.PROTECT,
        related_name="conditions",
    )
    # Helpful or harmful is the condition's own (#5568). It was the category's, which made
    # a category that holds both kinds wrong for some of its conditions.
    is_negative = models.BooleanField(
        default=True,
        db_default=True,
        help_text="Is this condition harmful to its bearer?",
    )
    description = models.TextField(blank=True)

    # What players see when they have this condition
    player_description = models.TextField(
        blank=True,
        help_text="Narrative description shown to the affected player",
    )
    # What others see
    observer_description = models.TextField(
        blank=True,
        help_text="Description shown to others observing the affected target",
    )
    # What a viewer with magical sight reads (#5403)
    sight_text = models.TextField(blank=True, default="", db_default="")

    # === Duration Settings ===
    default_duration_type = models.CharField(
        max_length=20,
        choices=DurationType.choices,
        default=DurationType.ROUNDS,
    )
    default_duration_value = models.PositiveIntegerField(
        default=3,
        help_text="Number of rounds if duration_type is 'rounds'",
    )

    # How many difficulty tiers EASIER checks against the bearer resolve while
    # this condition is active (#1697): the "exploitable state" seam — Smitten
    # eases social/scene actions rolled at its bearer by 2 tiers (PLACEHOLDER).
    # 0 (the default) means the condition never eases anything. Consumed by
    # world.scenes.social_difficulty.resolved_base_difficulty.
    exploitable_tiers = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Difficulty tiers checks against the bearer are eased by while this "
            "condition is active (0 = never eases; Smitten uses 2, PLACEHOLDER)."
        ),
    )

    # === Stacking Settings ===
    max_stacks = models.PositiveIntegerField(
        default=1,
        help_text="Maximum stacks. At 1 the condition does not stack.",
    )

    stack_behavior = models.CharField(
        max_length=20,
        choices=StackBehavior.choices,
        default=StackBehavior.INTENSITY,
        help_text="What stacking affects",
    )

    # === Removal Settings ===
    can_be_dispelled = models.BooleanField(
        default=True,
        help_text="Can magical dispel effects remove this?",
    )
    cure_check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cures_conditions",
        help_text="Check type used to cure this condition, if any",
    )
    cure_difficulty_level = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "Base difficulty to cure via check. Authored as a level (0 = no "
            "difficulty): the roll meets that level's baseline."
        ),
    )
    resist_check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resists_condition_applications",
        help_text="Check type the target rolls to resist this condition being "
        "applied, if any. Null = unconditional application.",
    )
    resist_difficulty_level = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "Base difficulty for the target's resist check. Authored as a level (0 = no "
            "difficulty): the roll meets that level's baseline."
        ),
    )

    # === Held Breath (#4741) ===
    holds_breath = models.BooleanField(
        default=False,
        help_text=(
            "Lasts only while the bearer holds her breath: a smoke form, being "
            "underwater. On application she rolls the breath check (Breath hold config) "
            "and its outcome sets the rounds; she ends it at will by taking a breath. "
            "Requires a Rounds duration."
        ),
    )
    breath_runs_out_condition = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Applied when the held breath runs out on its own (not when she breathes "
            "by choice or is made to): Drowning for being underwater. Its own resist roll, if "
            "any, still applies (struggling to the surface). Blank: it just ends."
        ),
    )
    breathed_with = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="breathable_conditions",
        help_text=(
            "The capability that breathes this condition's medium (water breathing for being "
            "underwater). A bearer whose level in it is above 0 rolls no breath check and never "
            "runs out of breath. Blank: nobody breathes it."
        ),
    )
    breaks_held_breath = models.BooleanField(
        default=False,
        help_text=(
            "Landing this condition makes the bearer breathe, ending every held-breath "
            "condition on her: a coughing fit. Its resist roll is her chance to avoid it."
        ),
    )

    # === Break-Free Settings (#2706) ===
    break_free_mode = models.CharField(
        max_length=20,
        choices=BreakFreeMode.choices,
        default=BreakFreeMode.NONE,
        help_text=(
            "Whether and how a target can shake off this condition once applied. "
            "NONE = subtle, no shake-off; SELF_INITIATED = player command; "
            "PERIODIC = auto-roll on ticks."
        ),
    )
    break_free_check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="breaks_free_conditions",
        help_text=(
            "Check type the target rolls to break free. Falls back to resist_check_type when null."
        ),
    )
    break_free_difficulty_tenths = models.PositiveIntegerField(
        default=20,
        help_text=(
            "Base difficulty for the break-free check (before caster level opposition). "
            "Authored in tenths of one level's width."
        ),
    )
    break_free_tenths_per_severity = models.PositiveIntegerField(
        default=0,
        help_text=(
            "How much harder Break Free and Rally get per point of the condition's "
            "severity, in tenths of one level's width (#5353). 0 = severity does not "
            "change the difficulty."
        ),
    )
    subtlety_tenths = models.PositiveIntegerField(
        default=0,
        help_text=(
            "How hard it is for an observer to detect this condition on a target (0 = "
            "obvious, higher = harder to detect). Every full level of it conceals the "
            "condition from a study by one success level. Authored in tenths of one level's "
            "width."
        ),
    )

    # === Combat Relevance ===
    turn_order_modifier = models.IntegerField(
        default=0,
        help_text="Modifier to turn order (positive = act earlier)",
    )
    draws_aggro = models.BooleanField(
        default=False,
        help_text="Does this condition make the target a priority for enemies?",
    )
    aggro_priority = models.PositiveIntegerField(
        default=0,
        help_text="Higher = more likely to be targeted",
    )
    forces_attack_on_source = models.BooleanField(
        default=False,
        help_text=(
            "While active on an NPC opponent, it attacks only the condition's source each "
            "round, unless an engagement lock holds it or the source is down, out of reach "
            "or gone. Read when the opponent chooses its target, so a provoke laid in round "
            "N holds from round N+1, and a 1-round duration ends before it is read. Player "
            "characters ignore it."
        ),
    )
    source_guards_bearer = models.BooleanField(
        default=False,
        help_text=(
            "While active, the condition's source tries to intercept each hit on the bearer "
            "with her own interpose roll, paying interpose fatigue and spending her reaction "
            "for the round. She still takes her own turn. Guards are bound before the round "
            "resolves, so a guard holds from the round after it lands."
        ),
    )
    spares_source = models.BooleanField(
        default=False,
        help_text=(
            "While active on an NPC, it will not attack the condition's source or the "
            "people that source protects. It never reads the NPC's mind, so it works on "
            "beasts and the dead too."
        ),
    )
    prevents_knockout = models.BooleanField(
        default=False,
        help_text=(
            "While active, the bearer's knockout roll is skipped. Until used: stops one "
            "knockout, then ends. Rounds: no knockout for that many rounds. NPC opponents "
            "have no knockout roll."
        ),
    )

    # === Display Settings ===
    icon = models.CharField(
        max_length=100,
        blank=True,
        help_text="Icon identifier for frontend",
    )
    color_hex = models.CharField(
        max_length=7,
        blank=True,
        help_text="Hex color for UI (e.g., #FF0000)",
    )
    display_priority = models.PositiveIntegerField(
        default=0,
        help_text="Higher = shown more prominently in UI",
    )
    is_visible_to_others = models.BooleanField(
        default=True,
        help_text="Can other characters see this condition?",
    )

    # === Dynamic Thumbnail (#2196) ===
    thumbnail = models.ForeignKey(
        "arxii.Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="condition_template_thumbnails",
        help_text="Thumbnail shown when a character has this condition (overrides persona default)",
    )

    # === Property Grants ===
    properties = models.ManyToManyField(
        "arxii.Property",
        related_name="condition_templates",
        blank=True,
        help_text=(
            "Properties temporarily granted while this condition is active. "
            "E.g., Werewolf Battleform grants 'clawed', 'bestial', 'large'."
        ),
    )

    # === Reactive Triggers ===
    reactive_triggers = models.ManyToManyField(
        "arxii.TriggerDefinition",
        blank=True,
        related_name="installing_templates",
        help_text=(
            "TriggerDefinitions installed as Trigger rows on the bearer when an "
            "instance of this template is applied. Cleanup is automatic via "
            "Trigger.source_condition CASCADE on ConditionInstance deletion."
        ),
    )

    # === Aftermath / Decay (Scope 6 §4.1) ===
    parent_condition = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="aftermath_children",
        help_text=(
            "Aftermath conditions point at their primary parent (e.g. soul_ache → soulfray). "
            "FK is authoritative even before the aftermath is wired into any stage."
        ),
    )
    passive_decay_per_day = models.PositiveIntegerField(default=0)
    passive_decay_max_severity = models.PositiveIntegerField(null=True, blank=True)
    passive_decay_blocked_in_engagement = models.BooleanField(default=True)

    # === Allegiance (#4091) ===
    sets_allegiance = models.CharField(
        max_length=10,
        choices=Allegiance.choices,
        blank=True,
        default="",
        help_text=(
            "Which side this condition puts its bearer on while it holds. Blank = no "
            "allegiance effect. Read by this field, never by the condition's name, so "
            "renaming the row changes nothing (#4091)."
        ),
    )
    allegiance_break_check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The check a player character rolls to break this hold when they harm its "
            "bearer. Required when sets_allegiance is set."
        ),
    )
    settle_consequence_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Graded results when this hold is settled or broken. A stage's own settle "
            "pool replaces this one at that stage. Empty = the hold simply ends."
        ),
    )

    # === Clash-Lock Marker (Task 1.5) ===
    meter_preset = models.CharField(
        max_length=100,
        blank=True,
        help_text="Meter preset key. Blank uses grip for clash locks and severity otherwise.",
    )
    is_clash_lock = models.BooleanField(
        default=False,
        help_text=(
            "Marks this condition as a clash-lock — a Suppress/Break Free clash forms around it."
        ),
    )
    clash_lock_strength = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The LOCK-clash MAX threshold (lock strength); set on clash-lock conditions. "
            "The LOCK-Clash MAX threshold (e.g. 10 = PCs must reach 10 progress to fully "
            "secure / fully break the lock)."
        ),
    )

    # === Reactive-defense cost ===
    upkeep_anima_per_round = models.PositiveIntegerField(
        default=0,
        help_text="Anima drained from the bearer each round to sustain this "
        "condition; can't pay → it lapses. 0 = free to maintain.",
    )
    reactive_anima_cost = models.PositiveIntegerField(
        default=0,
        help_text="Anima spent each time this condition's reactive effect fires "
        "(a dodge/reflect/absorb); can't pay → the effect fizzles. 0 = free. A condition "
        "an item gives (worn gear) charges this per use of the movement and dodge powers it "
        "gives, and the wearer overspends into Soulfray instead of being refused.",
    )
    retaliation_damage = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Damage dealt to an NPC that hits the bearer, as a strike-back read directly "
            "where combat damage lands. 0 deals none. Never strikes a player character."
        ),
    )
    retaliation_damage_type = models.ForeignKey(
        _DAMAGE_TYPE_FK,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Damage type of the strike-back damage. Empty is untyped.",
    )
    retaliation_condition = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Condition laid on an NPC that hits the bearer, with this condition's source as "
            "its source. Pair it with a provoke to make striking the ward mean facing the "
            "caster."
        ),
    )

    # === Authored narration for the reactive moments (#4587) ===
    # One line per moment, each beside the field that makes the moment happen. Read through
    # world.conditions.reactive_narration; validated in clean() with the same placeholder
    # rule that code applies when it fills the line.
    retaliation_narration = models.CharField(
        max_length=300,
        blank=True,
        default="",
        verbose_name="Strike-back line",
        help_text=(
            "Told to the room when this condition strikes back at a foe that hit its bearer. "
            "You can use {bearer}, {source} (who put the condition on the bearer) and "
            "{attacker} (the foe). Leave blank for a plain line."
        ),
    )
    guard_narration = models.CharField(
        max_length=300,
        blank=True,
        default="",
        verbose_name="Guard line",
        help_text=(
            "Told to the room when the condition's source steps in and stops or softens a "
            "blow meant for the bearer. You can use {bearer} (the one guarded), {source} "
            "(the guard) and {attacker} (the foe). Leave blank for a plain line."
        ),
    )
    provoke_narration = models.CharField(
        max_length=300,
        blank=True,
        default="",
        verbose_name="Provoked line",
        help_text=(
            "Told to the room when a foe carrying this condition turns on its source instead "
            "of its usual target. You can use {bearer} (the provoked foe) and {source} (who "
            "provoked it). Leave blank for a plain line."
        ),
    )
    grace_narration = models.CharField(
        max_length=300,
        blank=True,
        default="",
        verbose_name="Grace line",
        help_text=(
            "Told when this condition keeps its bearer from being knocked out. You can use "
            "{bearer} and {source} (who put the condition on the bearer). Leave blank for a "
            "plain line."
        ),
    )
    spent_narration = models.CharField(
        max_length=300,
        blank=True,
        default="",
        verbose_name="Spent line",
        help_text=(
            "Told when a once-only condition is used up. You can use {bearer} and {source} "
            "(who put the condition on the bearer). Leave blank for a plain line."
        ),
    )

    barrier_refill_percent = models.PositiveSmallIntegerField(
        default=0,
        db_default=0,
        validators=[MaxValueValidator(100)],
        help_text=(
            "The percent of a barrier pool this condition refills (#5424). 0: it refills nothing."
        ),
    )

    # === Corruption (Scope 7) ===
    corruption_resonance = models.ForeignKey(
        "arxii.Resonance",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="corruption_condition_templates",
        help_text=(
            "Non-null marks this template as a per-resonance Corruption "
            "ConditionTemplate. Drives is_protagonism_locked detection and "
            "decay-time field sync for the resonance's corruption_current."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]
        # Small catalog read by name on hot paths (battle resolution, plummet,
        # perk evaluators) — load it whole once (#2687).
        lookup_table = True

    class Meta:
        ordering = ["category", "name"]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.sets_allegiance == Allegiance.ENEMY:
            raise ValidationError(
                {"sets_allegiance": "Leave blank for no allegiance effect; Enemy is not one."}
            )
        if self.sets_allegiance and self.allegiance_break_check_type_id is None:
            raise ValidationError(
                {"allegiance_break_check_type": "Required when this condition sets allegiance."}
            )
        if self.holds_breath and self.default_duration_type != DurationType.ROUNDS:
            raise ValidationError(
                {"default_duration_type": "A held-breath condition lasts a number of rounds."}
            )
        self._clean_meter_preset()
        self._clean_reactive_narration()

    def _clean_meter_preset(self) -> None:
        """Refuse a meter preset key that play could not resolve (#5517).

        It asks the same resolver play uses, so a key this accepts is a key a fight, a
        grip or a severity change can run. The resolver fails for a key that names
        nothing and for a draft that was never published, so the message names both.
        """
        if not self.meter_preset:
            return
        from world.mechanics.meters import definition  # noqa: PLC0415

        try:
            definition(None, self.meter_preset)
        except ValidationError:
            raise ValidationError(
                {
                    "meter_preset": (
                        f"'{self.meter_preset}' is not a meter that can run. Use the key of a "
                        "built-in meter preset, or of a published definition under Meter "
                        "definitions. A definition that was never published cannot be used."
                    )
                }
            ) from None

    def _clean_reactive_narration(self) -> None:
        """Reject a reactive line that names an unknown placeholder or narrates an effect
        this condition does not have (#4587).

        A line for a moment the condition can never reach would sit unread, so staff are
        told here instead of discovering it in a fight.
        """
        from world.conditions.reactive_narration import (  # noqa: PLC0415
            line_field,
            reactive_line_problem,
        )

        errors: dict[str, str] = {}
        for moment in ReactiveMoment:
            field = line_field(moment)
            problem = reactive_line_problem(self, moment)
            if problem:
                errors[field] = problem
        if errors:
            raise ValidationError(errors)

    @classmethod
    def get_by_name(cls, name: str) -> ConditionTemplate:
        """Return the template with this name, case-insensitively.

        Delegates to the generic natural-key index (#2687). ``ConditionTemplate``
        is a ``lookup_table``, so the whole (small, always-used) table is loaded
        once and every lookup after that resolves from memory.

        Raises ConditionTemplate.DoesNotExist if no row matches.
        """
        return cls.objects.get_by_natural_key(name)

    def effect_stacks_at(self, stacks: int) -> int:
        """How many times over each effect counts on someone who carries ``stacks`` (#5647).

        Once for each stack, or once in all when a stack only adds rounds
        (``StackBehavior.DURATION``).
        """
        return 1 if self.stack_behavior == StackBehavior.DURATION else stacks

    @PrunedCachedProperty
    def cached_properties(self) -> list[Property]:
        """The properties this condition lists, loaded once (#5350).

        The one property reader asks it for every holder carrying the condition. Every writer
        of ``properties`` drops it through ``forget_listed_properties``
        (``world.mechanics.property_reader``): the admin's ``save_related`` and the staff
        builders. A deleted property drops out on read.
        """
        return list(self.properties.all())

    @PrunedCachedProperty
    def cached_stages(self) -> list[ConditionStage]:
        """This condition's stages (ADR-0298).

        Fed cold by a ``Prefetch(..., to_attr='cached_stages')``; this body is the
        fallback for a lone instance. A stage's save or delete clears it through
        ``ConditionStage.related_cache_fields``.
        """
        return list(self.stages.all())

    @PrunedCachedProperty
    def cached_check_modifiers(self) -> list[ConditionCheckModifier]:
        """This condition's check modifiers for all stages (ADR-0298).

        A row's save or delete clears it through
        ``ConditionCheckModifier.related_cache_fields``.
        """
        return list(self.conditioncheckmodifier_set.order_by("pk"))

    @property
    def has_sized_check_modifier(self) -> bool:
        """Whether a check modifier of this condition or of a stage has its own size (#6100)."""
        return any(
            row.modifier_size is not None
            for owner in (self, *self.cached_stages)
            for row in owner.cached_check_modifiers
        )

    @PrunedCachedProperty
    def cached_damage_dealt_modifiers(self) -> list[ConditionDamageDealtModifier]:
        """This row's outgoing-damage modifiers (#4742, ADR-0298).

        Fed cold by ``CharacterConditionHandler._active``'s ``Prefetch`` into this
        attribute; this body is the fallback for a lone instance. Writes clear it through
        ``ConditionDamageDealtModifier.related_cache_fields``.
        """
        return list(self.conditiondamagedealtmodifier_set.all())

    @PrunedCachedProperty
    def cached_capability_effects(self) -> list[ConditionCapabilityEffect]:
        """This condition's own capability effects, with their capabilities (#5423).

        Writes clear it through ``ConditionCapabilityEffect.related_cache_fields``.
        """
        return list(self.conditioncapabilityeffect_set.select_related("capability"))

    @cached_property
    def reactive_handler(self) -> ConditionTemplateReactiveHandler:
        from world.conditions.handlers import ConditionTemplateReactiveHandler  # noqa: PLC0415

        return ConditionTemplateReactiveHandler(self)


class ConditionStageManager(NaturalKeyManager):
    """Manager for ConditionStage with natural key support, plus cached_all() (#1871)."""


class ConditionStage(
    NaturalKeyMixin, RelatedCacheClearingMixin, CreditedContent, SharedMemoryModel
):
    """
    A stage in a progressive condition.

    Example for Paralytic Poison:
      Stage 1: Numbness (minor penalties)
      Stage 2: Weakness (moderate penalties, slowed)
      Stage 3: Paralysis (movement blocked, severe penalties)
    """

    condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="stages",
    )
    stage_order = models.PositiveIntegerField(
        help_text="Order in progression (1 = first stage)",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    # What others see while the bearer is in this stage (#5563)
    observer_description = models.TextField(
        blank=True,
        default="",
        db_default="",
        help_text=(
            "Description shown to others observing the affected target in this stage. "
            "Empty uses the condition's own observer description."
        ),
    )

    # Timing
    rounds_to_next = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Rounds until progression to next stage. Null = final stage.",
    )

    # Can a check prevent progression?
    resist_check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Check type to resist progression",
    )
    resist_difficulty_level = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "Difficulty to resist progression. Authored as a level (0 = no difficulty): "
            "the roll meets that level's baseline."
        ),
    )

    # Stage-specific severity multiplier
    severity_multiplier = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.00"),
        help_text="Multiplier applied to condition effects at this stage",
    )

    # Severity-driven progression (alternative to time-based rounds_to_next)
    severity_threshold = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "When accumulated severity reaches this value, "
            "condition advances to this stage. Null = time-based only."
        ),
    )

    advancement_resist_failure_kind = models.CharField(
        max_length=24,
        choices=AdvancementResistFailureKind.choices,
        default=AdvancementResistFailureKind.ADVANCE_AT_THRESHOLD,
        help_text=(
            "Behavior when severity reaches this stage's threshold. "
            "ADVANCE_AT_THRESHOLD preserves existing behavior. "
            "HOLD_OVERFLOW gates advancement on a resist check using "
            "this stage's resist_check_type + resist_difficulty."
        ),
    )

    intensity_per_round = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Intensity this stage adds to the bearer's combat engagement each round. "
            "Only a condition gained by a success or a choice may carry it; 0 = none."
        ),
    )

    # Per-cast consequence pool (fires on every action while at this stage)
    consequence_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="condition_stages",
        help_text="Consequence pool that fires per action while at this stage.",
    )
    settle_consequence_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Graded results when a hold at this stage is settled or broken. Replaces the "
            "template's settle pool at this stage; empty = use the template's (#4091)."
        ),
    )

    # === Dynamic Thumbnail (#2196) ===
    thumbnail = models.ForeignKey(
        "arxii.Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="condition_stage_thumbnails",
        help_text=(
            "Thumbnail shown when a progressive condition is at this stage "
            "(overrides template thumbnail)"
        ),
    )

    # === Stage-level tags / on-entry hooks (Scope 6 §4.1) ===
    properties = models.ManyToManyField(
        "arxii.Property",
        blank=True,
        related_name="condition_stages_carrying",
    )
    on_entry_conditions = models.ManyToManyField(
        _CONDITION_TEMPLATE_FK,
        through="arxii.ConditionStageOnEntry",
        related_name="applied_on_entry_of",
        blank=True,
    )

    objects = ConditionStageManager()

    class NaturalKeyConfig:
        fields = ["condition", "stage_order"]
        dependencies = [_CONDITION_TEMPLATE_FK]

    class Meta:
        unique_together = ["condition", "stage_order"]
        ordering = ["condition", "stage_order"]

    def __str__(self) -> str:
        return f"{self.condition.name} - {self.name}"

    def clean(self) -> None:
        """An emotional condition comes only from a success or a choice (#4739).

        A stage that feeds intensity each round may not belong to a condition a surge
        band hands out on a failed roll (outcome success level below 1), nor to the
        condition staff designate as Taunted, which lands the moment a taunt succeeds
        (#5328).
        """
        super().clean()
        if not self.intensity_per_round or self.condition_id is None:
            return
        from world.combat.models import (  # noqa: PLC0415
            SocialManeuverConfig,
            SurgeDegreeBand,
        )

        if SocialManeuverConfig.objects.filter(
            taunt_success_condition_id=self.condition_id
        ).exists():
            raise ValidationError(
                {
                    "intensity_per_round": (
                        "This condition is designated as Taunted, which lands at once on a "
                        "successful taunt, so it cannot feed intensity. Emotional conditions "
                        "come only from a success or a choice."
                    )
                }
            )
        if SurgeDegreeBand.objects.filter(
            condition_id=self.condition_id, outcome__success_level__lt=1
        ).exists():
            raise ValidationError(
                {
                    "intensity_per_round": (
                        "A surge band applies this condition on a failed roll, so it cannot "
                        "feed intensity. Emotional conditions come only from a success or a "
                        "choice; take it off that band first."
                    )
                }
            )

    # Clears the condition's cached_stages on save and delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["condition"]

    @PrunedCachedProperty
    def cached_properties(self) -> list[Property]:
        """The properties this stage lists, loaded once (#5350).

        The one property reader asks it for every holder carrying the stage as its current
        one. Every writer of ``properties`` drops it through ``forget_listed_properties``
        (``world.mechanics.property_reader``): the admin's ``save_related`` and the staff
        builders. A deleted property drops out on read.
        """
        return list(self.properties.all())

    @PrunedCachedProperty
    def cached_check_modifiers(self) -> list[ConditionCheckModifier]:
        """This stage's check modifiers (ADR-0298).

        A row's save or delete clears it through
        ``ConditionCheckModifier.related_cache_fields``.
        """
        return list(self.conditioncheckmodifier_set.order_by("pk"))

    @PrunedCachedProperty
    def cached_damage_dealt_modifiers(self) -> list[ConditionDamageDealtModifier]:
        """This row's outgoing-damage modifiers (#4742, ADR-0298).

        Fed cold by ``CharacterConditionHandler._active``'s ``Prefetch`` into this
        attribute; this body is the fallback for a lone instance. Writes clear it through
        ``ConditionDamageDealtModifier.related_cache_fields``.
        """
        return list(self.conditiondamagedealtmodifier_set.all())

    @PrunedCachedProperty
    def cached_capability_effects(self) -> list[ConditionCapabilityEffect]:
        """This stage's capability effects, with their capabilities (#5423).

        Writes clear it through ``ConditionCapabilityEffect.related_cache_fields``.
        """
        return list(self.conditioncapabilityeffect_set.select_related("capability"))


class ConditionStageOnEntry(SharedMemoryModel):
    """Through model: conditions applied when a target enters a stage (Scope 6 §4.1)."""

    stage = models.ForeignKey(
        ConditionStage,
        on_delete=models.CASCADE,
        related_name="on_entry_assocs",
    )
    condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.PROTECT,
    )
    severity = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["stage", "condition"],
                name="unique_on_entry_condition_per_stage",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.stage} → {self.condition} (sev {self.severity})"


# =============================================================================
# Condition Effects - Abstract Base
# =============================================================================


class OwnerCachedQuerySet(ArxSharedMemoryQuerySet):
    """Queryset writes to effect rows their condition or stage caches (ADR-0298).

    These rows are not identity-mapped, so a queryset write never reaches the instances in
    an owner's cached list, and it calls no model ``save()`` or ``delete()``: the owners'
    caches are cleared here.
    """

    def delete(self) -> tuple[int, dict[str, int]]:
        rows = list(self)
        result = super().delete()
        _clear_owner_caches(rows)
        return result

    delete.alters_data = True
    delete.queryset_only = True

    def update_with_reason(self, *, reason: str, **kwargs: Any) -> int:
        rows = list(self)
        updated = super().update_with_reason(reason=reason, **kwargs)
        # Both the owners the rows had and the ones they have now.
        _clear_owner_caches([*rows, *self.model.objects.filter(pk__in=[r.pk for r in rows])])
        return updated

    def bulk_update_with_reason(
        self,
        objs: Iterable[Any],
        fields: Iterable[str],
        batch_size: int | None = None,
        *,
        reason: str,
    ) -> int:
        rows = list(objs)
        updated = super().bulk_update_with_reason(rows, fields, batch_size, reason=reason)
        _clear_owner_caches(rows)
        return updated

    def bulk_create(self, objs: Iterable[Any], *args: Any, **kwargs: Any) -> list[Any]:
        created = super().bulk_create(objs, *args, **kwargs)
        _clear_owner_caches(created)
        return created


def _clear_owner_caches(rows: Iterable[RelatedCacheClearingMixin]) -> None:
    for row in rows:
        row.clear_related_caches()


class OwnerCachedEffectManager(NaturalKeyManager):
    """The manager of an effect model whose rows are cached on their condition or stage."""

    _queryset_class = OwnerCachedQuerySet


class ConditionOrStageEffect(KeepsPrefetchedLists, models.Model):
    """
    Abstract base class for effects that can apply to a condition or a stage.

    Uses mutually exclusive nullable FKs:
    - condition: set for "all stages" or non-progressive conditions
    - stage: set for stage-specific effects (condition derivable via stage.condition)

    Exactly one must be set, enforced by database CheckConstraint.
    Child classes must define their own UniqueConstraints since those involve
    model-specific fields.
    """

    condition = models.ForeignKey(
        "ConditionTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="%(class)s_set",
        help_text="Set for condition-level effects (all stages)",
    )
    stage = models.ForeignKey(
        "ConditionStage",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="%(class)s_set",
        help_text="Set for stage-specific effects",
    )
    scales_with_severity = models.BooleanField(
        default=False,
        help_text=(
            "When true, this effect's magnitude is multiplied by the condition "
            "instance's effective severity."
        ),
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                check=(
                    Q(condition__isnull=False, stage__isnull=True)
                    | Q(condition__isnull=True, stage__isnull=False)
                ),
                name="%(app_label)s_%(class)s_exactly_one_target",
            ),
        ]

    def get_condition_template(self) -> ConditionTemplate:
        """Get the associated condition template."""
        if self.condition:
            return self.condition
        return self.stage.condition


# =============================================================================
# Condition Effects - Concrete Models
# =============================================================================


class ConditionCapabilityEffect(NaturalKeyMixin, RelatedCacheClearingMixin, ConditionOrStageEffect):
    """
    Defines how a condition affects a capability.

    Uses an additive integer model on the capability ladder (ADR-0164). Negative
    values reduce, positive enhance; the total floors at 0 in
    ``get_effective_capability_value``.

    The ladder: 0 blocked, 1-3 impaired, 5 unimpaired mortal, 8-12 gifted,
    25+ greater supernatural, 100+ mythic. It is deliberately uncapped — a high
    enough value lets a being do what is impossible for a mortal.

    Blocking is emergent arithmetic, never a flag: a block is a negative large
    enough to beat the tier it is meant to beat.
      - Mundane block (-20): Grappled. Stops mortal and gifted; a greater
        supernatural walks out of it.
      - Potent block (-100): Frozen, Unconscious. Beats everything below mythic.
      - Absolute block (-1000): reserved for mythic-defeating effects.
      - Graded impairment: Chilled -2, Slowed -3, Hastened +3.
    """

    capability = models.ForeignKey(CapabilityType, on_delete=models.CASCADE)
    value = models.IntegerField(
        default=0,
        help_text=(
            "Additive modifier on the capability ladder (ADR-0164). Negative "
            "reduces, positive enhances; a block is a negative sized to the tier "
            "it must beat (mundane -20, potent -100, absolute -1000)."
        ),
    )
    level_tenths = models.SmallIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "Levels this effect adds to the capability, in tenths of a level on the "
            "check curve. Negative reduces, positive enhances (-10 is one level down, "
            "+5 is half a level up); a block is a negative large enough to take the "
            "capability to level 0."
        ),
    )

    objects = OwnerCachedEffectManager()

    # Clears the owner's cached_capability_effects on save and delete (#5423).
    related_cache_fields: ClassVar[list[str]] = ["condition", "stage"]

    class NaturalKeyConfig:
        fields = ["condition", "stage", "capability"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            "arxii.CapabilityType",
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.UniqueConstraint(
                fields=["condition", "capability"],
                condition=Q(condition__isnull=False),
                name="capability_effect_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "capability"],
                condition=Q(stage__isnull=False),
                name="capability_effect_unique_stage",
            ),
        ]

    def __str__(self) -> str:
        if self.stage:
            return f"{self.stage.condition.name} ({self.stage.name}): {self.capability.name}"
        return f"{self.condition.name}: {self.capability.name}"


class ConditionModifierEffect(NaturalKeyMixin, ConditionOrStageEffect, DerivedAmountMixin):
    """Defines how a condition sets a mechanics ModifierTarget value.

    Additive integer model, mirroring ConditionCapabilityEffect. Lets a condition
    feed the modifier system (e.g. a 'power' or 'power_multiplier' target) without
    materializing CharacterModifier rows — read at evaluation time. For
    'power_multiplier' the value is a percent-delta (35 = +35%); see _derive_power.

    With a derived-amount input (#4878, ``DerivedAmountMixin``) ``value`` is the amount per
    step of the input, read on the condition's bearer, and the severity and stage scaling no
    longer apply.
    """

    modifier_target = models.ForeignKey("arxii.ModifierTarget", on_delete=models.CASCADE)
    value = models.IntegerField(
        default=0,
        help_text="Additive contribution to the modifier target (or percent-delta).",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["condition", "stage", "modifier_target"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            "arxii.ModifierTarget",
            "arxii.CheckType",
            "arxii.Trait",
            "arxii.Facet",
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.UniqueConstraint(
                fields=["condition", "modifier_target"],
                condition=Q(condition__isnull=False),
                name="modifier_effect_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "modifier_target"],
                condition=Q(stage__isnull=False),
                name="modifier_effect_unique_stage",
            ),
        ]

    def __str__(self) -> str:
        if self.stage:
            return f"{self.stage.condition.name} ({self.stage.name}): {self.modifier_target.name}"
        return f"{self.condition.name}: {self.modifier_target.name}"

    def clean(self) -> None:
        """Check the derived-amount menu (#4878); an input replaces severity scaling."""
        super().clean()
        errors = self.clean_derived_amount(
            self.modifier_target if self.modifier_target_id else None
        )
        if self.has_amount_input and self.scales_with_severity:
            errors["scales_with_severity"] = (
                "An effect derives its amount or scales with severity, not both; clear one."
            )
        if errors:
            raise ValidationError(errors)


class ConditionCheckModifier(NaturalKeyMixin, RelatedCacheClearingMixin, ConditionOrStageEffect):
    """
    Defines how a condition modifies checks.

    Examples:
      - Frightened gives -20 to combat_attack checks
      - Focused gives +10 to concentration checks
      - Wounded gives -5 to all physical checks
    """

    check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        help_text="Specific check type. Mutually exclusive with check_category.",
    )
    check_category = models.ForeignKey(
        "arxii.CheckCategory",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="condition_check_modifiers",
        help_text=(
            "When set (and check_type is null), this modifier applies to ANY check "
            "in this category — including per-character checks like the signature "
            "magic check. Mutually exclusive with check_type."
        ),
    )
    modifier_value = models.IntegerField(
        help_text=(
            "Bonus above 0, penalty below 0. With a size, only the sign counts; "
            "with no size, this is the number of points."
        ),
    )
    modifier_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big this bonus or penalty is, as a share of a rank at the condition's own "
            "level (#6100). That level is the cast's, else the level of whoever or whatever "
            "caused it, else the scene's. A technique that sets its own size overrides this "
            "one. A sized modifier is not multiplied by severity. Blank keeps the points above. "
            "Sizes above Major are reached only through a vow and cannot be set here."
        ),
    )

    objects = OwnerCachedEffectManager()

    # Clears the owner's cached_check_modifiers on save and delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["condition", "stage"]

    class NaturalKeyConfig:
        fields = ["condition", "stage", "check_type", "check_category"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            _CHECK_TYPE_FK,
            "arxii.CheckCategory",
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.CheckConstraint(
                check=(
                    Q(check_type__isnull=False, check_category__isnull=True)
                    | Q(check_type__isnull=True, check_category__isnull=False)
                ),
                name="check_modifier_exactly_one_check_target",
            ),
            models.UniqueConstraint(
                fields=["condition", "check_type"],
                condition=Q(condition__isnull=False, check_type__isnull=False),
                name="check_modifier_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "check_type"],
                condition=Q(stage__isnull=False, check_type__isnull=False),
                name="check_modifier_unique_stage",
            ),
            models.UniqueConstraint(
                fields=["condition", "check_category"],
                condition=Q(condition__isnull=False, check_category__isnull=False),
                name="check_modifier_unique_condition_category",
            ),
            models.UniqueConstraint(
                fields=["stage", "check_category"],
                condition=Q(stage__isnull=False, check_category__isnull=False),
                name="check_modifier_unique_stage_category",
            ),
        ]

    def clean(self) -> None:
        """Validate exactly-one of check_type / check_category is set."""
        super().clean()
        has_check_type = self.check_type_id is not None
        has_check_category = self.check_category_id is not None
        if has_check_type and has_check_category:
            from django.core.exceptions import ValidationError  # noqa: PLC0415

            msg = "check_type and check_category are mutually exclusive — set exactly one."
            raise ValidationError(msg)
        if not has_check_type and not has_check_category:
            from django.core.exceptions import ValidationError  # noqa: PLC0415

            msg = "Exactly one of check_type or check_category must be set."
            raise ValidationError(msg)
        if is_vow_only_size(self.modifier_size):
            raise ValidationError({"modifier_size": VOW_ONLY_SIZE_REFUSAL})

    @property
    def amount_words(self) -> str:
        """The bonus or penalty as a line prints it: ``+Large`` with a size, else ``+4``."""
        if self.modifier_size is None:
            return f"{self.modifier_value:+d}"
        sign = "+" if self.modifier_value >= 0 else "-"
        return f"{sign}{ModifierSize(self.modifier_size).label}"

    def __str__(self) -> str:
        # An unsaved row being refused for having no check is named too (#4587).
        if self.check_category_id:
            target = f"{self.check_category.name} (category)"
        elif self.check_type_id:
            target = self.check_type.name
        else:
            target = "no check"
        if self.stage:
            return (
                f"{self.stage.condition.name} ({self.stage.name}): {self.amount_words} to {target}"
            )
        condition_name = self.condition.name if self.condition else self.stage.condition.name
        return f"{condition_name}: {self.amount_words} to {target}"


class ConditionResistanceModifier(NaturalKeyMixin, ConditionOrStageEffect):
    """
    Defines how a condition modifies resistance to damage types.

    Examples:
      - Wet gives +50 resistance to fire
      - Wet gives -50 resistance to lightning
      - Brittle gives -100 resistance to force
      - Warded gives +30 resistance to all magic (damage_type=null)
    """

    damage_type = models.ForeignKey(
        DamageType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        help_text="Specific damage type, or null for ALL damage types",
    )
    modifier_value = models.IntegerField(
        help_text="Modifier to resistance (positive = more resistant)",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["condition", "stage", "damage_type"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            _DAMAGE_TYPE_FK,
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.UniqueConstraint(
                fields=["condition", "damage_type"],
                condition=Q(condition__isnull=False),
                name="resistance_modifier_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "damage_type"],
                condition=Q(stage__isnull=False),
                name="resistance_modifier_unique_stage",
            ),
        ]

    def __str__(self) -> str:
        sign = "+" if self.modifier_value >= 0 else ""
        dtype = self.damage_type.name if self.damage_type else "ALL"
        if self.stage:
            return (
                f"{self.stage.condition.name} ({self.stage.name}): "
                f"{sign}{self.modifier_value} resistance to {dtype}"
            )
        return f"{self.condition.name}: {sign}{self.modifier_value} resistance to {dtype}"


class ConditionDamageDealtModifier(
    NaturalKeyMixin, RelatedCacheClearingMixin, ConditionOrStageEffect
):
    """How a condition changes its bearer's OUTGOING damage of one damage type (#4742).

    The attacker-side mirror of ConditionResistanceModifier: resistance is a flat
    amount off incoming hits, this is a percent on the bearer's own hits. A smoke
    form carries Physical -75 so plain steel barely lands, and no Fire row, so her
    fire strikes are untouched. Read by ``scaled_outgoing_damage`` for PC technique
    profiles, combo riders and joust strikes, and NPC attacks.
    """

    damage_type = models.ForeignKey(
        DamageType,
        on_delete=models.CASCADE,
        help_text="The damage type this row changes. Types with no row are unchanged.",
    )
    modifier_percent = models.IntegerField(
        help_text=(
            "Percent change to this bearer's outgoing damage of this type. "
            "-75 = a quarter of normal; +50 = half again."
        ),
    )

    objects = OwnerCachedEffectManager()

    # Clears the owner's cached_damage_dealt_modifiers on save/delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["condition", "stage"]

    class NaturalKeyConfig:
        fields = ["condition", "stage", "damage_type"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            _DAMAGE_TYPE_FK,
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.UniqueConstraint(
                fields=["condition", "damage_type"],
                condition=Q(condition__isnull=False),
                name="damage_dealt_modifier_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "damage_type"],
                condition=Q(stage__isnull=False),
                name="damage_dealt_modifier_unique_stage",
            ),
        ]

    def __str__(self) -> str:
        sign = "+" if self.modifier_percent >= 0 else ""
        owner = (
            f"{self.stage.condition.name} ({self.stage.name})"
            if self.stage
            else self.condition.name
        )
        return f"{owner}: {sign}{self.modifier_percent}% {self.damage_type.name} damage dealt"


class ConditionDamageOverTime(NaturalKeyMixin, ConditionOrStageEffect):
    """
    Defines periodic damage for a condition.

    Examples:
      - Burning deals 5 fire damage per round
      - Bleeding deals 3 physical damage per round, severity-scaled
      - Poison deals 2 poison damage per round, increasing each stage
    """

    # DoT effects scale with severity by default (a more severe affliction deals
    # more damage); override the base's opt-in default=False to preserve behavior.
    scales_with_severity = models.BooleanField(
        default=True,
        help_text=(
            "When true, this effect's magnitude is multiplied by the condition "
            "instance's effective severity."
        ),
    )

    damage_type = models.ForeignKey(DamageType, on_delete=models.CASCADE)
    base_damage = models.PositiveIntegerField(help_text="Base damage per tick")
    scales_with_stacks = models.BooleanField(
        default=True,
        help_text="Multiply damage by stack count?",
    )
    tick_timing = models.CharField(
        max_length=20,
        choices=DamageTickTiming.choices,
        default=DamageTickTiming.END_OF_ROUND,
        help_text=(
            "When this DoT ticks. END_OF_ROUND is the convention (poison, sunlight) and the "
            "safe default. START_OF_ROUND means damage that lands BEFORE any action resolves "
            "this round, so it is intentionally un-shieldable by Succor/Interpose in combat "
            "AND currently inert in non-combat scene rounds (no scene-round START tick "
            "exists) — choose it deliberately. See docs/systems/conditions.md."
        ),
    )
    is_long_term = models.BooleanField(
        default=False,
        help_text=(
            "Long-term/chronic DoT: skipped by the per-round acute tick and instead "
            "advanced by the daily batch_chronic_effect_tick with a non-lethal clamp."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["condition", "stage", "damage_type"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            _DAMAGE_TYPE_FK,
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.UniqueConstraint(
                fields=["condition", "damage_type"],
                condition=Q(condition__isnull=False),
                name="damage_over_time_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "damage_type"],
                condition=Q(stage__isnull=False),
                name="damage_over_time_unique_stage",
            ),
        ]

    def __str__(self) -> str:
        if self.stage:
            return (
                f"{self.stage.condition.name} ({self.stage.name}): "
                f"{self.base_damage} {self.damage_type.name} per tick"
            )
        return f"{self.condition.name}: {self.base_damage} {self.damage_type.name} per tick"


class ConditionResonanceEffect(NaturalKeyMixin, ConditionOrStageEffect):
    """Resonance or corruption a condition pays its bearer once, after it has held (#5347).

    A condition (or one stage of it) pushes some of a resonance into the bearer's aura, or
    accrues corruption in it, one time. It pays ``amount`` when the condition has been on the
    bearer for ``rounds_to_take_hold`` rounds, and then the condition ends. Break Free before
    that ends the condition and pays nothing. Rounds are combat or scene rounds only: a
    condition counts a round at each round end (``ConditionInstance.rounds_held``), and
    nothing is paid between scenes, so no one earns resonance by leaving a condition on.
    The push goes through ``grant_resonance`` (the earn rate and bonus roll apply); corruption
    goes through ``accrue_corruption``. The base class's ``scales_with_severity`` does not
    apply: the amount is paid as authored.

    ``ConditionDamageOverTime`` was weighed and ruled out as the carrier: it needs a damage
    type and its tick deals clamped health damage, so a push would mix two meanings in one row.
    """

    scales_with_severity = None  # type: ignore[assignment]  # the amount is paid as authored

    resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        related_name="condition_resonance_effects",
        help_text="The resonance this row pushes or accrues corruption in.",
    )
    action = models.CharField(
        max_length=24,
        choices=ResonanceEffectAction.choices,
        verbose_name="Does",
        help_text=(
            "Paid once, when the condition takes hold, through the normal gain, so her earn "
            "rate and bonus roll apply. A corruption row accrues corruption instead. The "
            "condition ends when it pays."
        ),
    )
    amount = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text="Resonance pushed, or corruption accrued, once, when the condition takes hold.",
    )
    rounds_to_take_hold = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text=(
            "How many rounds the condition must stay on the bearer before it pays. If she "
            "breaks free first, it never pays."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["condition", "stage", "resonance", "action"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _CONDITION_STAGE_FK,
            "arxii.Resonance",
        ]

    class Meta(ConditionOrStageEffect.Meta):
        constraints = [
            *ConditionOrStageEffect.Meta.constraints,
            models.UniqueConstraint(
                fields=["condition", "resonance", "action"],
                condition=Q(condition__isnull=False),
                name="resonance_effect_unique_condition",
            ),
            models.UniqueConstraint(
                fields=["stage", "resonance", "action"],
                condition=Q(stage__isnull=False),
                name="resonance_effect_unique_stage",
            ),
        ]

    def __str__(self) -> str:
        owner = (
            f"{self.stage.condition.name} ({self.stage.name})"
            if self.stage
            else self.condition.name
        )
        return (
            f"{owner}: {self.get_action_display()} "
            f"({self.amount} after {self.rounds_to_take_hold} rounds)"
        )


# =============================================================================
# Condition Interactions
# =============================================================================


class ConditionDamageInteraction(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Special interactions when a conditioned target takes specific damage.

    Examples:
      - Frozen + Force damage = +50% damage, removes Frozen
      - Burning + Cold damage = removes Burning
      - Wet + Fire damage = -30% damage (in addition to resistance)
    """

    condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="damage_interactions",
    )
    damage_type = models.ForeignKey(
        DamageType,
        on_delete=models.CASCADE,
    )

    # Damage modification (in addition to resistance modifiers)
    damage_modifier_percent = models.IntegerField(
        default=0,
        help_text="Additional percentage modifier to damage",
    )

    # Does this remove the condition?
    removes_condition = models.BooleanField(
        default=False,
        help_text="Does taking this damage remove the condition?",
    )

    # Does this apply a different condition?
    applies_condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applied_by_damage_interaction",
        help_text="Condition to apply as a result of this interaction",
    )
    applied_condition_severity = models.PositiveIntegerField(
        default=1,
        help_text="Severity of the applied condition",
    )
    narration_snippet = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Flavor text appended to combat narration when this interaction "
        "consumes or transforms a condition. Leave blank for a composed fallback.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["condition", "damage_type"]
        dependencies = [
            _CONDITION_TEMPLATE_FK,
            _DAMAGE_TYPE_FK,
        ]

    class Meta:
        unique_together = ["condition", "damage_type"]

    def __str__(self) -> str:
        result = f"{self.condition.name} + {self.damage_type.name}"
        if self.removes_condition:
            result += " -> removes"
        if self.damage_modifier_percent:
            sign = "+" if self.damage_modifier_percent > 0 else ""
            result += f" ({sign}{self.damage_modifier_percent}% damage)"
        return result


class ConditionConditionInteraction(NaturalKeyMixin, SharedMemoryModel):
    """
    How conditions interact when both present or when one is applied.

    Examples:
      - Burning + Wet applied = Burning removed
      - Frozen prevents Burning from being applied
      - Poisoned + Antidote applied = Poisoned removed
      - Empowered + Weakened = both removed (cancel out)
    """

    condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="interactions_as_primary",
    )
    other_condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="interactions_as_secondary",
    )

    trigger = models.CharField(
        max_length=20,
        choices=ConditionInteractionTrigger.choices,
    )

    outcome = models.CharField(
        max_length=20,
        choices=ConditionInteractionOutcome.choices,
    )

    # For transform/merge outcomes
    result_condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_by_interaction",
        help_text="Resulting condition for transform/merge outcomes",
    )

    # Priority for conflicting interactions
    priority = models.PositiveIntegerField(
        default=0,
        help_text="Higher priority interactions resolve first",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["condition", "other_condition", "trigger"]
        dependencies = [_CONDITION_TEMPLATE_FK]

    class Meta:
        unique_together = ["condition", "other_condition", "trigger"]

    def clean(self) -> None:
        super().clean()
        if (
            self.outcome
            in (ConditionInteractionOutcome.MERGE, ConditionInteractionOutcome.TRANSFORM_SELF)
            and self.result_condition_id is None
        ):
            raise ValidationError(
                {"result_condition": "Choose a result condition, or pick a different outcome."}
            )

    def __str__(self) -> str:
        return (
            f"{self.condition.name} + {self.other_condition.name} "
            f"({self.get_trigger_display()}) -> {self.get_outcome_display()}"
        )


# =============================================================================
# Condition Instances (Runtime State)
# =============================================================================


class SettleConfig(SharedMemoryModel):
    """Singleton (pk=1): how out-of-combat time settles round-based effects (#4120).

    Authored via admin; read through get_settle_config().
    """

    objects = ArxSharedMemoryManager()

    settled_seconds_per_round = models.PositiveIntegerField(
        default=300,
        validators=[MinValueValidator(1)],
        help_text=(
            "Real-time seconds of out-of-combat time that count as one round when "
            "settling round-based effects."
        ),
    )
    lapse_warning_seconds = models.PositiveIntegerField(
        default=300,
        validators=[MinValueValidator(1)],
        help_text=(
            "Lead time in seconds before a condition expires within which the bearer "
            "is sent its single fading warning."
        ),
    )
    sight_seconds = models.PositiveIntegerField(
        default=300,
        db_default=300,
        validators=[MinValueValidator(1)],
        help_text="Real-time seconds a sight lasts outside a fight.",
    )

    def __str__(self) -> str:
        return "Settle config"


class ConditionInstance(PopsParentRowsMixin, SharedMemoryModel):
    """
    An active condition on a character, object, or room.

    All targets in Evennia are ObjectDB, so we use a single model.

    Every write drops the target's condition handler (``obj.conditions``), so its next read
    loads the rows again (#5403): ``save()`` and ``delete()``, and a queryset or cascade
    delete through the identity-map collector, which also covers a delete that rolls back.
    """

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("target", "conditions")]

    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): a condition lands on a character, a room, an
    # item or an exit alike (a door can be Jammed, a vase Burning), so the bearer
    # is any game object.
    target = models.ForeignKey(
        "objects.ObjectDB",
        on_delete=models.CASCADE,
        related_name="condition_instances",
    )
    condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
    )

    # === Current State ===
    current_stage = models.ForeignKey(
        ConditionStage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Current stage for progressive conditions",
    )
    stacks = models.PositiveIntegerField(default=1)
    severity = models.PositiveIntegerField(
        default=1,
        help_text="Intensity/potency affecting modifier scaling",
    )
    # The success level of the cast that applied this instance (#5403). Not severity,
    # which mixes in bonuses. Null when no cast applied it.
    cast_success_level = models.SmallIntegerField(null=True, blank=True)
    absorb_remaining = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Force-field buffer: damage points this instance can still "
        "absorb. Decremented by the absorb_pool handler; expires at 0. Null = not "
        "an absorb condition.",
    )

    # === Timing ===
    applied_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Absolute expiration time, if applicable",
    )
    rounds_remaining = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Rounds until expiration, if duration is rounds",
    )
    last_resist_attempt_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When the bearer last manually attempted to shake this condition off "
            "(e.g. the wake check, #2287). Rate-limits out-of-combat attempts to "
            "one per round-equivalent (SECONDS_PER_ROUND)."
        ),
    )
    last_rally_attempt_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When someone last tried to Rally the bearer against this condition. Limits "
            "Rally on its own, so a Rally and the bearer's Break Free never block each other."
        ),
    )
    compulsion_retry_after = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Out of combat, when the bearer may next try to change back against this "
            "condition's compulsion after a failed roll (#4802). Set from "
            "Compulsion.retry_wait_minutes; the revert roll reads it."
        ),
    )
    stage_rounds_remaining = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Rounds until progression to next stage",
    )
    last_settled_tick_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When this instance's round-based effects were last settled out of combat "
            "(#4120). Elapsed time since this point converts to rounds via "
            "SettleConfig.settled_seconds_per_round."
        ),
    )
    lapse_warned_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When the bearer was last warned that this condition is about to lapse "
            "(#4120). Rate-limits the warning to one per SettleConfig.lapse_warning_seconds."
        ),
    )

    # === Break-Free State (#2706) ===
    is_aware = models.BooleanField(
        default=True,
        help_text=(
            "Whether the bearer is IC-aware of this condition. Unaware bearers "
            "cannot self-initiate break-free. Obvious conditions default True; "
            "subtle ones default False. Set when someone who studied it tells them."
        ),
    )
    pending_rally_bonus = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Pending helper bonus from a RallyAction, applied to the bearer's next "
            "break-free attempt and consumed (reset to 0) on use."
        ),
    )
    rallied = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "Set when an ally's rally lands on this instance (#4887) and kept for its "
            "life, unlike the bonus. A talked-down alternate self held by this condition "
            "lets her change back once it is set. Set by the game, not by staff."
        ),
    )

    # === Source Tracking ===
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#4217, reversing #2608's "retarget at CharacterSheet"
    # verdict): the source is whichever body applied the condition, and a
    # generic or ephemeral combat NPC has no CharacterSheet by design
    # (``CombatOpponent.objectdb``), yet ``npc_action`` records it here as the
    # source of the damage it deals. A sheet-typed FK would null every mook's
    # source: a nulled source names nobody, and it would put a mook's kill
    # under the away-player rule in ``death_is_permitted`` (ADR-0023 is
    # PvP-only). A character-shaped reader uses
    # ``source_character.character_sheet`` (None for a mook).
    source_character = models.ForeignKey(
        "objects.ObjectDB",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conditions_caused",
        help_text="Character who applied this condition",
    )
    source_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The face the one who applied this wore, when it was someone else (#5403). "
            "Players are shown this name, not whoever that face turns out to be."
        ),
    )
    source_technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conditions_caused",
        help_text="Technique used to apply this condition",
    )
    source_vow = models.ForeignKey(
        "arxii.CovenantRole",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The applier's engaged-vow anchor at apply time (#2643) — the first of "
            "``character.covenant_roles.currently_engaged_roles()``, resolved to its "
            "anchor (``parent_role`` or itself, never a resolved sub-role). Null when "
            "the applier had no engaged role. Drives vow-keyed diminishing returns on "
            "the bounded team-damage-percent lane's read "
            "(``world.magic.services.techniques._team_lane_delta``): contributions "
            "sharing one vow diminish; distinct vows stack fully."
        ),
    )
    source_item = models.ForeignKey(
        "arxii.ItemInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="worn_conditions_applied",
        help_text=(
            "The worn item that put this condition on its wearer (#5074), set only by "
            "``reconcile_worn_conditions``, which touches only conditions gear owns. "
            "Shown to the wearer as the source, never to onlookers. Set null, not "
            "cascaded, so the instance's own teardown still runs; every way an item is "
            "removed unequips it or releases the conditions it gave first."
        ),
    )
    source_description = models.CharField(
        max_length=200,
        blank=True,
        help_text="Freeform description of source (e.g., 'poisoned wine')",
    )
    place_room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The room that laid this condition on a visitor (#3771). Set by the game, which "
            "removes the condition when they leave. Never shown to players."
        ),
    )
    place_scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The scene running in that room when the place laid or last adjusted this "
            "condition (#3771). Blank with no scene running. Set by the game."
        ),
    )
    modifier_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The level this condition's check and stat modifiers count at (#4594, #4726): "
            "resolved from the applying cast's power and outcome, else the level of whoever or "
            "whatever caused it, else the scene's (#6100). Null keeps the flat "
            "authored values."
        ),
    )
    modifier_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "The size the applying technique authored for this buff or debuff (#4594). "
            "With modifier_level, its check modifiers read the check lane's value table "
            "and its stat modifiers the stat lane's (#4726), instead of their flat values."
        ),
    )
    modifier_vow_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The level the caster's vow size step is valued at (#4747): her vow thread's "
            "level in steps of 10 (a thread at 30 values at 3), fixed when the buff was "
            "cast (never capped by modifier_level). "
            "Set only when her engaged vow has a technique specialty for one of the "
            "technique's functions. Null means no step."
        ),
    )
    modifier_vow_tenths = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The vow size step's share in tenths (#4747), fixed at cast: the matching "
            "technique specialty's multiplier_tenths (the larger when role and sub-role "
            "both match), times SecondaryVowConfig.potency_tenths / 10 for a secondary "
            "vow. Each modifier adds (fraction(the next size up) minus fraction(size)) x the "
            "lane's level width at modifier_vow_level x this / 10, rounded half up, never "
            "tapered. Null or 0 means no step."
        ),
    )
    soulfray_consented = models.BooleanField(
        default=False,
        help_text=(
            "The caster consented, at cast time, to keep this condition's reactive cost "
            "and upkeep firing past zero anima at the price of Soulfray (#3573). Read by "
            "_try_spend_reactive and drain_reactive_upkeep; never changes after creation."
        ),
    )

    # === State Flags ===
    is_suppressed = models.BooleanField(
        default=False,
        help_text="Temporarily suppressed (effects don't apply)",
    )
    suppressed_until = models.DateTimeField(
        null=True,
        blank=True,
    )
    rounds_held = models.PositiveIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "Rounds this instance has been on its bearer at a round end, counted only for a "
            "condition with a resonance effect row. That row pays once when it reaches the "
            "row's rounds to take hold. Set by the game, not by staff."
        ),
    )
    awaiting_consent = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "Held suppressed until the bearer accepts or declines a behaviour-changing "
            "condition from a vow perk, a technique or a signature (#5347)"
        ),
    )

    detected_by = models.ManyToManyField(
        CHARACTER_SHEET_MODEL,
        through="ConditionInstanceDetection",
        related_name="detected_concealments",
        blank=True,
        help_text=(
            "Characters who have pierced this specific concealing instance via a "
            "detection check. Per-observer: one character detecting it does not "
            "reveal it to anyone else. Only meaningful when the condition's category "
            "has conceals_from_perception=True."
        ),
    )

    # === Resolution (Scope 6 §4.1) ===
    resolved_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Set when severity decays to 0. Used to filter out completed instances.",
    )

    # === Abandonment (#1479) ===
    abandoned_since_round = models.IntegerField(
        null=True,
        blank=True,
        help_text=(
            "Scene round_number at which this acute-peril condition was marked abandoned: "
            "the bearer is downed (present, cannot act) but no hostile party drove the round "
            "and a potential rescuer was present, so the peril HELD instead of advancing "
            "(#1479). Cleared (None) when a hostile party drives the round again."
        ),
    )

    # === Cast-time position targeting (#2019) ===
    cast_destination = models.ForeignKey(
        _POSITION_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cast_destination_instances",
        help_text=(
            "For position-targeting conditions (Phase Jump, Force Grip): the "
            "destination Position chosen at cast time. Null for non-position "
            "conditions. Set by the cast pipeline; read by the effect handler "
            "via payload.instance.cast_destination."
        ),
    )
    cast_position_a = models.ForeignKey(
        _POSITION_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cast_position_a_instances",
        help_text=(
            "For obstacle conditions (Barricade): the first Position of the "
            "edge to seal, chosen at cast time. Null for non-position conditions."
        ),
    )
    cast_position_b = models.ForeignKey(
        _POSITION_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cast_position_b_instances",
        help_text=(
            "For obstacle conditions (Barricade): the second Position of the "
            "edge to seal, chosen at cast time. Null for non-position conditions."
        ),
    )

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Record the source's face when the condition is first written (#5403)."""
        if self._state.adding and self.source_persona_id is None:
            self.source_persona = self.face_of_source()
        super().save(*args, **kwargs)

    def face_of_source(self) -> Persona | None:
        """The face someone else wore laying this; None for no source, herself or no sheet."""
        if self.source_character_id is None or self.source_character_id == self.target_id:
            return None
        sheet = self.source_character.character_sheet
        if sheet is None:
            return None
        return sheet.active_persona or next(iter(sheet.cached_primary_persona), None)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        """Settle the treat requests that point here, then delete (#4475).

        An open request is expired because its wound is gone, and each keeps a snapshot
        of what it treated. ``services.end_conditions`` deletes by queryset, so it
        settles the requests itself.
        The target's condition handler drops its rows too (#5403).
        """
        from world.scenes.action_services import (  # noqa: PLC0415
            settle_treatment_requests_for_condition,
        )

        with transaction.atomic():
            settle_treatment_requests_for_condition(self)
            return super().delete(*args, **kwargs)

    @PrunedCachedProperty
    def cached_detections(self) -> list[ConditionInstanceDetection]:
        """Who has pierced this concealment, read once per change (#5403).

        Every write to ``detected_by`` (``add``, ``remove``, ``set``, ``clear``, the admin, a
        cascade) goes through ``ConditionInstanceDetection``, whose writers pop this list.
        """
        return list(self.detections.all())

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["target", "condition"],
                name="unique_condition_per_target",
            ),
        ]
        indexes = [
            models.Index(fields=["expires_at"]),
            models.Index(fields=["resolved_at"]),
        ]

    def __str__(self) -> str:
        stage_str = f" ({self.current_stage.name})" if self.current_stage else ""
        stack_str = f" x{self.stacks}" if self.stacks > 1 else ""
        return f"{self.condition.name}{stage_str}{stack_str} on {self.target}"

    @property
    def is_expired(self) -> bool:
        """Check if this condition has expired by rounds."""
        if self.rounds_remaining is not None:
            return self.rounds_remaining <= 0
        return False

    @property
    def observer_clause(self) -> str:
        """What others see of this condition (#5563).

        The current stage's own observer description when staff wrote one, and the
        condition's otherwise. The stage is found among the condition's cached stage rows,
        so a look that lists many conditions runs no query for each.
        """
        own = ""
        if self.current_stage_id is not None:
            own = next(
                (
                    stage.observer_description.strip()
                    for stage in self.condition.cached_stages
                    if stage.pk == self.current_stage_id
                ),
                "",
            )
        return own or self.condition.observer_description.strip()

    @property
    def effective_severity(self) -> int:
        """Get severity adjusted by current stage multiplier."""
        if self.current_stage:
            return int(self.severity * self.current_stage.severity_multiplier)
        return self.severity

    @property
    def effect_stacks(self) -> int:
        """How many times over each of this instance's effects counts (#5647)."""
        return self.condition.effect_stacks_at(self.stacks)


class ConditionInstanceDetection(PopsParentRowsMixin, SharedMemoryModel):
    """One character who has pierced one concealing condition instance.

    The ``detected_by`` many-to-many's own table, made explicit so that its writers pop
    the instance's ``cached_detections`` (#5403). The table, columns and constraint are
    the ones Django created for the implicit table, unchanged.
    """

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [
        ("conditioninstance", "cached_detections"),
    ]

    conditioninstance = models.ForeignKey(
        ConditionInstance,
        on_delete=models.CASCADE,
        related_name="detections",
    )
    charactersheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="concealment_detections",
    )

    class Meta:
        db_table = "arxii_conditioninstance_detected_by"
        unique_together = [("conditioninstance", "charactersheet")]

    def __str__(self) -> str:
        return f"{self.charactersheet_id} detected {self.conditioninstance_id}"


# =============================================================================
# Treatments (Scope 6 §4.2)
# =============================================================================


class TreatmentTemplate(SharedMemoryModel):
    """
    Authorable recipe for attempting to treat a condition or pending alteration.

    Treatments come in three flavors (see ``target_kind``):
      - PRIMARY: reduce a primary condition's severity
      - AFTERMATH: reduce an aftermath child condition's severity
      - PENDING_ALTERATION: reduce a Mage Scar's pending alteration tier

    ``clean()`` enforces the narrative rule that any treatment with a resonance
    cost also requires a supporting bond thread (you can't spend bond resonance
    without a bond).
    """

    key = models.SlugField(unique=True, max_length=64)
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True)

    target_condition = models.ForeignKey(
        _CONDITION_TEMPLATE_FK,
        on_delete=models.PROTECT,
        related_name="treatments",
    )
    target_kind = models.CharField(
        max_length=32,
        choices=TreatmentTargetKind.choices,
    )

    check_type = models.ForeignKey(_CHECK_TYPE_FK, on_delete=models.PROTECT)
    target_difficulty_level = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Authored as a level (0 = no difficulty): the roll meets that level's baseline."
        ),
    )
    requires_bond = models.BooleanField(default=False)

    resonance_cost = models.PositiveIntegerField(default=0)
    anima_cost = models.PositiveIntegerField(default=0)

    once_per_scene_per_helper = models.BooleanField(default=True)
    scene_required = models.BooleanField(default=True)

    backlash_severity_on_failure = models.PositiveIntegerField(default=0)
    backlash_target_condition = models.ForeignKey(
        _CONDITION_TEMPLATE_FK,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="treatment_backlash_source",
        help_text="When null, perform_treatment falls back to target_condition.",
    )

    bonus_per_bond_depth = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Bonus to the treatment roll per point of relationship depth the helper has "
            "with the patient (#5354). 0 = the bond adds nothing."
        ),
    )
    reduction_on_crit = models.PositiveIntegerField(default=0)
    reduction_on_success = models.PositiveIntegerField(default=0)
    reduction_on_partial = models.PositiveIntegerField(default=0)
    reduction_on_failure = models.PositiveIntegerField(default=0)

    # === Bounded HP mend (#2644 — the attrition invariant) ===
    # Default 0 on all three: an existing severity-decay-only treatment is
    # unaffected (mend_on_* stay 0, mend_wound() never gets called for it).
    mend_on_crit = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "HP mended on a critical success of the scene treat roll, routed through "
            "mend_wound() (0 = no mend). A heal a technique casts takes its amount from its "
            "level, not from this column (#5424)."
        ),
    )
    mend_on_success = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "HP mended on a success of the scene treat roll, routed through mend_wound() "
            "(0 = no mend). A heal a technique casts takes its amount from its level, not "
            "from this column (#5424)."
        ),
    )
    mend_on_partial = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "HP mended on a partial success of the scene treat roll, routed through "
            "mend_wound() (0 = no mend). A heal a technique casts takes its amount from its "
            "level, not from this column (#5424)."
        ),
    )
    once_per_wound_per_helper = models.BooleanField(
        default=False,
        help_text=(
            "When true, the duplicate-attempt gate keys on (helper, wound instance) "
            "instead of (helper, scene) — each healer gets exactly one tending per "
            "wound, ever, scene-independent (#2644). Mend-bearing treatments should "
            "set this True; leave once_per_scene_per_helper governing everything else."
        ),
    )
    mend_intensity_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(0),
        help_text=(
            "Multiplied by the cast's power and added to the outcome-tier "
            "mend amount of the scene treat roll, before mend_wound()'s never-to-full cap "
            "is applied (0 = power has no effect, today's behavior). A heal a technique casts "
            "takes its amount from its level, not from this column (#5424)."
        ),
    )

    def clean(self) -> None:
        super().clean()
        if self.resonance_cost > 0 and not self.requires_bond:
            from django.core.exceptions import ValidationError  # noqa: PLC0415

            raise ValidationError(
                {"resonance_cost": "resonance_cost > 0 requires requires_bond=True."},
            )

    def __str__(self) -> str:
        return self.name


class TreatmentAttempt(SharedMemoryModel):
    """
    Historical record of one helper attempting one treatment on one target in one scene.

    The partial UniqueConstraint enforces one attempt per
    (helper, target, scene, treatment) for treatments authored with
    ``once_per_scene_per_helper=True`` (denormalized at insert time onto
    ``once_per_scene_guard``). Treatments authored with
    ``once_per_scene_per_helper=False`` permit repeats. Postgres partial
    index — project is PG-only per CLAUDE.md.
    """

    helper = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.PROTECT,
        related_name="treatment_attempts_as_helper",
    )
    target = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.PROTECT,
        related_name="treatment_attempts_as_target",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.PROTECT,
        related_name="treatment_attempts",
    )
    treatment = models.ForeignKey(
        "arxii.TreatmentTemplate",
        on_delete=models.PROTECT,
        related_name="attempts",
    )

    thread_used = models.ForeignKey(
        "arxii.Thread",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="treatment_attempts",
    )

    target_condition_instance = models.ForeignKey(
        "arxii.ConditionInstance",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="treatment_attempts_targeting_instance",
    )
    target_pending_alteration = models.ForeignKey(
        "arxii.PendingAlteration",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="treatment_attempts_targeting_alteration",
    )
    target_wound = models.ForeignKey(
        "arxii.Wound",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="treatment_attempts",
        help_text=(
            "The wound this attempt mended or tried to mend (#5436). Blank for a treatment "
            "that names no wound."
        ),
    )

    # CheckOutcome lookup row — FK to the catalog row, not a choices string.
    outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.PROTECT,
        related_name="treatment_attempts",
    )
    severity_reduced = models.IntegerField(default=0)
    tiers_reduced = models.IntegerField(default=0)
    helper_backlash_applied = models.IntegerField(default=0)
    resonance_spent = models.IntegerField(default=0)
    anima_spent = models.IntegerField(default=0)
    health_mended = models.IntegerField(
        default=0,
        help_text=(
            "HP actually mended by this attempt, as returned by "
            "world.vitals.services.mend_wound() (#2644) — may be less than the "
            "treatment's mend_on_* value when the fraction cap or max_health "
            "clamp bit. 0 for non-wound treatments and for every failure."
        ),
    )

    created_at = models.DateTimeField(
        help_text="Stamped at save with get_ic_now() fallback in the service.",
    )

    once_per_scene_guard = models.BooleanField(
        default=False,
        editable=False,
        help_text=(
            "Denormalized from treatment.once_per_scene_per_helper at insert time. "
            "True = the partial unique constraint enforces one attempt per "
            "(helper, target, scene, treatment). False = repeats permitted for "
            "treatments authored with once_per_scene_per_helper=False. See spec "
            "2026-05-09 §4.10."
        ),
    )
    once_per_wound_guard = models.BooleanField(
        default=False,
        editable=False,
        help_text=(
            "Denormalized from treatment.once_per_wound_per_helper at insert time "
            "(#2644) — mirrors once_per_scene_guard's pattern. True = the partial "
            "unique constraint enforces one attempt per (helper, target_wound), or per "
            "(helper, target_condition_instance) when no wound is named, "
            "scene-independent. False = the once_per_scene_guard (or no) "
            "gate governs instead."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["helper", "target", "scene", "treatment"],
                condition=models.Q(once_per_scene_guard=True),
                name="unique_treatment_attempt_per_helper_scene",
            ),
            models.UniqueConstraint(
                fields=["helper", "target_condition_instance"],
                condition=models.Q(once_per_wound_guard=True, target_wound__isnull=True),
                name="unique_treatment_attempt_per_helper_wound",
            ),
            models.UniqueConstraint(
                fields=["helper", "target_wound"],
                condition=models.Q(once_per_wound_guard=True, target_wound__isnull=False),
                name="unique_treatment_attempt_per_helper_target_wound",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.treatment} on {self.target} by {self.helper}"


class HazardResponseState(SharedMemoryModel):
    """Player-response tracking for an environmental-hazard condition (#2846).

    Created when a hazard condition (sunlight today; fire/cold later) first
    enters a damaging stage: the player is prompted (web + telnet) with their
    real options — retreat, cover up, seek shade, tough it out. This row tracks
    what happened since. Hazard-generic by design: nothing here is
    sunlight-specific; the per-hazard layer supplies the refuge logic.

    ``damage_observations`` counts sweep-observed health drops since the
    prompt; the AFK guard auto-flees after the configured count (never the
    first — nothing is instantaneously lethal). ``endured_until`` marks a
    successful tough-it-out: no re-prompt, no auto-flee while it holds.
    Lifecycle rides the condition instance (CASCADE); a re-applied condition is
    a new instance and therefore a fresh prompt.
    """

    condition_instance = models.OneToOneField(
        ConditionInstance,
        on_delete=models.CASCADE,
        related_name="hazard_response",
        help_text="The hazard condition instance this response state tracks.",
    )
    prompted_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When the hazard prompt was first shown.",
    )
    last_health_snapshot = models.IntegerField(
        help_text="Target health at the last observation; drops count as damage instances.",
    )
    damage_observations = models.PositiveSmallIntegerField(
        default=0,
        help_text="Observed damage instances since the prompt (auto-flee threshold input).",
    )
    responded_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the player answered the prompt (any option). Null = unanswered.",
    )
    endured_until = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Tough-it-out holds until this real time: no re-prompt, no auto-flee.",
    )

    class Meta:
        verbose_name = "Hazard Response State"
        verbose_name_plural = "Hazard Response States"

    def __str__(self) -> str:
        return f"HazardResponse for instance {self.condition_instance_id}"


class BreathHoldConfig(SharedMemoryModel):
    """Singleton (pk=1): the check a character rolls to hold her breath (#4741).

    Read through ``get_breath_hold_config()``. The check's outcome tier picks the
    rounds from ``BreathHoldDurationAward``, so how long anyone can hold her breath
    is the whole check total (stats, skills, modifiers), tuned here and per tier.
    """

    objects = ArxSharedMemoryManager()

    check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The check rolled on entering a held-breath condition. Blank: the "
            "condition's own default rounds apply."
        ),
    )
    target_difficulty_level = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "Difficulty of the breath check. Authored as a level (0 = no difficulty): "
            "the roll meets that level's baseline."
        ),
    )

    def __str__(self) -> str:
        return "Breath hold config"


class BreathHoldDurationAward(OutcomeTierAward):
    """Rounds of held breath per CheckOutcome tier (#4741).

    A missing row falls back to the condition's own default rounds.
    """

    rounds = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text="Rounds she can hold her breath at this outcome.",
    )

    def __str__(self) -> str:
        return f"{self.outcome_tier}: {self.rounds} rounds"


class BreakFreeOutcomeAward(OutcomeTierAward):
    """What one Break Free outcome does to the condition's severity (#5353).

    One row per roll outcome. A condition carrying a Compulsion reads that Compulsion's
    resist band for the outcome first, when the band names a Break Free result. The
    default rows (``world.conditions.struggle_outcomes``) reproduce the old fixed table.
    """

    result = models.CharField(
        max_length=20,
        choices=BreakFreeOutcome.choices,
        help_text="What this outcome does to the condition. Staff pick it.",
    )
    severity_amount = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "How many points of severity an Eases result takes off, or a Worsens result "
            "adds. Ignored for Free and Holds."
        ),
    )

    def __str__(self) -> str:
        return f"{self.outcome_tier}: {self.get_result_display()}"


class RallyOutcomeAward(OutcomeTierAward):
    """What one Rally outcome does, in a scene or a fight (#5353, #5354).

    One row per roll outcome, for the one Rally action. The hold columns act wherever she
    is rallied; the last three act only in a fight. The default rows
    (``world.conditions.struggle_outcomes``) reproduce the old scene and combat tables.
    """

    lands = models.BooleanField(
        default=False,
        help_text=(
            "The rally reaches her. A talked-down alternate self held by the condition may "
            "change back once a rally has landed on it."
        ),
    )
    break_free_bonus = models.PositiveSmallIntegerField(
        default=0,
        help_text="Bonus to her next Break Free against the condition, used up on that roll.",
    )
    breaks_free_now = models.BooleanField(
        default=False,
        help_text="She rolls Break Free at once, with the bonus above.",
    )
    severity_ease = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Points of the condition's severity this rally takes off, before the bond adds "
            "its share (Movement config, Rally ease per bond depth)."
        ),
    )
    inspires = models.BooleanField(
        default=False,
        help_text="In a fight: she gets the Rally success condition (Social maneuver config).",
    )
    grants_free_dig_deeps = models.BooleanField(
        default=False,
        help_text="In a fight: she gets the free dig deeps the Strain config names.",
    )
    restores_summon_morale = models.BooleanField(
        default=False,
        help_text=(
            "In a fight: allied summons regain morale (the rallier's Rally morale per level)."
        ),
    )

    def __str__(self) -> str:
        return f"{self.outcome_tier}: rally"


class ApplicationResistAward(OutcomeTierAward):
    """How much of a condition lands when she resists it as it is laid on her (#5353).

    One row per roll outcome. The default rows reproduce the old pass or fail: a success
    or better blocks it, anything else lands it in full.
    """

    lands_percent = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(100)],
        help_text=(
            "Percent of the condition's severity that lands at this outcome. 0 blocks it; "
            "100 lands it in full. A partial share rounds up, so a condition that lands at "
            "all lands at severity 1 or more."
        ),
    )

    def __str__(self) -> str:
        return f"{self.outcome_tier}: {self.lands_percent}%"


class Compulsion(SharedMemoryModel):
    """What a condition drives its bearer to do, and the roll that resists it (#4802).

    One optional row per ``ConditionTemplate`` (most templates have none). Combat
    resolution rolls ``check_type`` when the bearer declares something the compulsion
    does not want, looks the outcome up in ``bands`` and, when the compulsion acts,
    replaces the declaration. Staff author it in the admin.
    """

    condition = models.OneToOneField(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="compulsion",
        help_text=(
            "The condition that carries this compulsion; the compulsion is active while "
            "a character holds it. Staff pick it; combat resolution reads it."
        ),
    )
    wants = models.CharField(
        max_length=30,
        choices=CompulsionWant.choices,
        default=CompulsionWant.ATTACK_OPPONENT,
        help_text="What the bearer is driven to do. Staff pick it; combat resolution reads it.",
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="compulsions",
        help_text=(
            "Blank reads the resonance from her corruption. Use it for places, monsters and "
            "Mage Scars."
        ),
    )
    check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.PROTECT,
        related_name="compulsions",
        help_text=(
            "The check the bearer rolls to go against the compulsion. Distinct from the "
            "template's resist check, which resists the condition being applied. Staff "
            "pick it; combat resolution rolls it."
        ),
    )
    base_difficulty_level = models.PositiveSmallIntegerField(
        help_text=(
            "Base difficulty of the resist roll. Staff set it; combat resolution reads "
            "it. Authored as a level (0 = no difficulty): the roll meets that level's "
            "baseline."
        ),
    )
    difficulty_per_severity_tenths = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Difficulty added per point of the condition's severity. Staff set it; "
            "combat resolution reads it. Authored in tenths of one level's width."
        ),
    )
    retry_wait_minutes = models.PositiveSmallIntegerField(
        default=5,
        help_text=(
            "Out of combat, how many minutes a character who failed to change back against "
            "this compulsion waits before trying again (in combat the wait is the rest of "
            "the round). Staff set it; the revert roll reads it."
        ),
    )

    class Meta:
        verbose_name = "Compulsion"
        verbose_name_plural = "Compulsions"

    def clean(self) -> None:
        """Reject a condition whose category does not alter behavior."""
        super().clean()
        if self.condition_id is None:
            return
        if not self.condition.category.alters_behavior:
            raise ValidationError(
                {
                    "condition": (
                        "A compulsion changes how a character behaves, so its condition "
                        "must be in a category marked 'alters behavior'."
                    )
                }
            )

    def __str__(self) -> str:
        return f"Compulsion: {self.condition.name}"


class CompulsionForbiddenAction(SharedMemoryModel):
    """An action a compulsion resists, with its own extra difficulty (#4802)."""

    compulsion = models.ForeignKey(
        Compulsion,
        on_delete=models.CASCADE,
        related_name="forbidden",
        help_text="The compulsion that resists this action. Set by staff in its inline.",
    )
    action = models.CharField(
        max_length=20,
        choices=CompulsionForbidden.choices,
        help_text="The action the bearer must roll to do. Staff pick it; combat reads it.",
    )
    extra_difficulty_tenths = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Difficulty added to the resist roll when the bearer attempts this action. "
            "Staff set it; combat resolution reads it. Authored in tenths of one "
            "level's width."
        ),
    )

    class Meta:
        verbose_name = "Compulsion Forbidden Action"
        verbose_name_plural = "Compulsion Forbidden Actions"
        ordering = ["compulsion", "action"]
        constraints = [
            models.UniqueConstraint(
                fields=["compulsion", "action"],
                name="unique_forbidden_action_per_compulsion",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.compulsion}: {self.get_action_display()}"


class CompulsionResistBand(SharedMemoryModel):
    """What one resist outcome does against a compulsion (#4802).

    One row per (compulsion, outcome). ``validate_compulsion_bands`` rejects a set where
    a better outcome is worse for the character.
    """

    compulsion = models.ForeignKey(
        Compulsion,
        on_delete=models.CASCADE,
        related_name="bands",
        help_text="The compulsion this band belongs to. Set by staff in its inline.",
    )
    outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The roll outcome this band answers. Staff pick it; combat looks it up.",
    )
    result = models.CharField(
        max_length=20,
        choices=CompulsionResult.choices,
        help_text="How the resist roll turns out. Staff pick it; combat resolution applies it.",
    )
    action_penalty = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Penalty on the strained action's roll when the result is Acts, strained. "
            "Only an action that rolls takes it: taking cover and using an item have no "
            "roll, so a strained cover or item use costs nothing. Staff set it; combat "
            "resolution applies it."
        ),
    )
    control_change = models.SmallIntegerField(
        default=0,
        help_text=(
            "Control change at this outcome; negative loses control. Staff set it; combat "
            "resolution applies it."
        ),
    )

    class Meta:
        verbose_name = "Compulsion Resist Band"
        verbose_name_plural = "Compulsion Resist Bands"
        ordering = ["compulsion", "outcome__success_level"]
        constraints = [
            models.UniqueConstraint(
                fields=["compulsion", "outcome"],
                name="unique_resist_band_per_compulsion_outcome",
            ),
        ]

    # The admin inline's form turns this off for its own validation (see SurgeDegreeBand).
    validate_against_stored_siblings: bool = True

    def clean(self) -> None:
        """Reject a band that breaks monotonic order against its compulsion's other bands."""
        from world.conditions.control_loss_bands import (  # noqa: PLC0415
            validate_compulsion_bands,
        )

        super().clean()
        if not self.validate_against_stored_siblings:
            return
        if self.compulsion_id is None or self.outcome_id is None:
            return
        siblings = [
            band
            for band in CompulsionResistBand.objects.filter(
                compulsion_id=self.compulsion_id
            ).select_related("outcome")
            if band.pk is None or band.pk != self.pk
        ]
        problems = validate_compulsion_bands([*siblings, self])
        if problems:
            raise ValidationError(problems)

    def __str__(self) -> str:
        return f"{self.compulsion}: {self.outcome.name}"


class ConditionStruggleBand(SharedMemoryModel):
    """What one struggle outcome does to one condition (#5347, #3771).

    A set of rows owned by one condition, one per roll outcome, like a Compulsion's resist
    bands. Break Free reads ``break_free_result`` (blank falls back: a place condition to its
    own rule, every other condition to the general ``BreakFreeOutcomeAward`` rows). Calm reads
    it too (#5614): another character's Calm does what the band says at its roll's outcome,
    and with no band a successful Calm removes the condition whole. A cast's
    resist reads ``forced_burn_percent``: against a resonance Compulsion on this condition, or
    against this place condition at its second stage, the share of her burn reach the outcome
    forces into the cast. A place condition moves one level per event whatever the severity
    column says.
    """

    condition = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="struggle_bands",
        help_text="The condition this band belongs to. Set by staff in its inline.",
    )
    outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The roll outcome this band answers. Staff pick it.",
    )
    break_free_result = models.CharField(
        max_length=20,
        choices=BreakFreeOutcome.choices,
        blank=True,
        help_text=(
            "What Break Free at this outcome does to the condition, and what Calm does when "
            "the condition is one Calm lifts. Blank uses the general Break Free outcome rows, "
            "or for a place condition its own rule (one level toward Fortified only on a "
            "Critical Success, a Critical Failure worsens). For another character's Calm, "
            "blank means a success removes the condition whole."
        ),
    )
    break_free_severity = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Severity an Eases result takes off, or a Worsens result adds. A place condition "
            "moves one level instead."
        ),
    )
    forced_burn_percent = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
        help_text=(
            "The share of her reach this outcome burns into her cast whether she meant to or "
            "not. 0 means none."
        ),
    )

    class Meta:
        # What staff read for a row (an admin history line, a delete confirmation). Built
        # from the one line that holds the words; the class name keeps the old word. A
        # change to that line needs an ``AlterModelOptions`` migration for these two.
        verbose_name = f"Condition {BREAK_FREE_WORDS.title()} Band"
        verbose_name_plural = f"Condition {BREAK_FREE_WORDS.title()} Bands"
        ordering = ["condition", "outcome__success_level"]
        constraints = [
            models.UniqueConstraint(
                fields=["condition", "outcome"],
                name="unique_struggle_band_per_condition_outcome",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.condition.name}: {self.outcome.name}"


class ControlLossTrigger(SharedMemoryModel):
    """An event that can make a vulnerable character lose control (#4802).

    A vulnerability is a condition the character carries; each trigger names one event
    (the moon pulls, a wound crosses a threshold, the condition enters a stage) that
    rolls ``check_type`` and looks the outcome up in ``bands``. The kind-specific
    columns are nullable and a CheckConstraint per kind says which a row takes.
    """

    vulnerability = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.CASCADE,
        related_name="control_loss_triggers",
        help_text=(
            "The condition a character carries to be subject to this trigger. Staff pick "
            "it; the trigger engine finds triggers through the characters' conditions."
        ),
    )
    fires_on = models.CharField(
        max_length=20,
        choices=ControlLossFiresOn.choices,
        help_text="The event that fires this trigger. Staff pick it; the engine reads it.",
    )
    min_moon_pull = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Moon pull only: the lowest moon pull that rolls. Staff set it; the engine reads "
            "it. Blank = any pull."
        ),
    )
    health_below_percent = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text=(
            "Wound threshold only (required there): fires when a hit takes health below this "
            "percent of maximum. Staff set it; the engine reads it."
        ),
    )
    stage = models.ForeignKey(
        ConditionStage,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="control_loss_triggers",
        help_text=(
            "Condition stage only (required there): fires on entering this stage, which "
            "must belong to the vulnerability. Staff pick it; the engine reads it."
        ),
    )
    check_type = models.ForeignKey(
        _CHECK_TYPE_FK,
        on_delete=models.PROTECT,
        related_name="control_loss_triggers",
        help_text="The check the character rolls to keep control. Staff pick it.",
    )
    base_difficulty_level = models.PositiveSmallIntegerField(
        help_text=(
            "Base difficulty of the roll. Staff set it; the engine reads it. Authored "
            "as a level (0 = no difficulty): the roll meets that level's baseline."
        ),
    )
    difficulty_per_pull_tenths = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Moon pull only: difficulty added per point of pull. Staff set it. Authored "
            "in tenths of one level's width."
        ),
    )
    relief_per_level_tenths = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Difficulty removed per character level, as relief for the experienced. "
            "Staff set it; the engine reads it. Authored in tenths of one level's "
            "width."
        ),
    )
    relief_gift = models.ForeignKey(
        "arxii.Gift",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Moon pull only: a gift whose threads give relief. Staff pick it.",
    )
    relief_per_thread_level_tenths = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Moon pull only: relief per level of thread in the relief gift. Staff set "
            "it. Authored in tenths of one level's width."
        ),
    )
    relief_cap_tenths = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Moon pull only: the most relief the gift can give. Staff set it. Authored "
            "in tenths of one level's width."
        ),
    )
    exempt_from_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Moon pull only: characters at or above this level never roll. Staff set it. "
            "Blank = nobody is exempt."
        ),
    )
    impaired_willpower_drop = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Moon pull only: the impaired threshold. A character whose willpower from "
            "conditions is at or below minus this value counts as impaired and rolls even "
            "past the exempt level. Staff set it; the engine reads it."
        ),
    )

    class Meta:
        verbose_name = "Control Loss Trigger"
        verbose_name_plural = "Control Loss Triggers"
        ordering = ["vulnerability", "fires_on"]
        constraints = [
            models.CheckConstraint(
                check=~Q(fires_on=ControlLossFiresOn.MOON_PULL)
                | Q(health_below_percent__isnull=True, stage__isnull=True),
                name="control_loss_moon_pull_columns",
            ),
            models.CheckConstraint(
                check=~Q(fires_on=ControlLossFiresOn.WOUND_THRESHOLD)
                | Q(
                    health_below_percent__isnull=False,
                    stage__isnull=True,
                    min_moon_pull__isnull=True,
                    difficulty_per_pull_tenths__isnull=True,
                    relief_gift__isnull=True,
                    relief_per_thread_level_tenths__isnull=True,
                    relief_cap_tenths__isnull=True,
                    exempt_from_level__isnull=True,
                    impaired_willpower_drop__isnull=True,
                ),
                name="control_loss_wound_threshold_columns",
            ),
            models.CheckConstraint(
                check=~Q(fires_on=ControlLossFiresOn.CONDITION_STAGE)
                | Q(
                    stage__isnull=False,
                    health_below_percent__isnull=True,
                    min_moon_pull__isnull=True,
                    difficulty_per_pull_tenths__isnull=True,
                    relief_gift__isnull=True,
                    relief_per_thread_level_tenths__isnull=True,
                    relief_cap_tenths__isnull=True,
                    exempt_from_level__isnull=True,
                    impaired_willpower_drop__isnull=True,
                ),
                name="control_loss_condition_stage_columns",
            ),
        ]

    def clean(self) -> None:
        """Reject a stage that belongs to a different condition than the vulnerability."""
        super().clean()
        if self.stage_id is not None and self.stage.condition_id != self.vulnerability_id:
            raise ValidationError(
                {"stage": "The stage must be one of the vulnerability condition's stages."}
            )

    def __str__(self) -> str:
        return f"{self.vulnerability.name}: {self.get_fires_on_display()}"


class ControlLossBand(SharedMemoryModel):
    """What one roll outcome does when a control-loss trigger fires (#4802).

    One row per (trigger, outcome). ``validate_control_loss_bands`` rejects a set where
    a better outcome is worse for the character. ``forces_form`` is allowed only on a
    moon-pull trigger in this slice, the only one with a form-provisioning seam.
    """

    trigger = models.ForeignKey(
        ControlLossTrigger,
        on_delete=models.CASCADE,
        related_name="bands",
        help_text="The trigger this band belongs to. Set by staff in its inline.",
    )
    outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The roll outcome this band answers. Staff pick it; the engine looks it up.",
    )
    intensity = models.PositiveIntegerField(
        default=0,
        help_text="Intensity gained at this outcome. Staff set it; the engine applies it.",
    )
    control_change = models.SmallIntegerField(
        default=0,
        help_text=(
            "Control change at this outcome; negative loses control. Staff set it; the "
            "engine applies it."
        ),
    )
    applies = models.ForeignKey(
        ConditionTemplate,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Condition applied at this outcome. Staff pick it; the engine applies it. Blank = none."
        ),
    )
    severity = models.PositiveSmallIntegerField(
        default=1,
        help_text="Severity of the applied condition. Staff set it; the engine reads it.",
    )
    duration_rounds = models.PositiveSmallIntegerField(
        default=1,
        help_text="Rounds the applied condition lasts. Staff set it; the engine reads it.",
    )
    forces_form = models.BooleanField(
        default=False,
        help_text=(
            "Force the character into her battle form at this outcome. Only moon-pull "
            "triggers allow it. Staff set it; the engine reads it."
        ),
    )

    class Meta:
        verbose_name = "Control Loss Band"
        verbose_name_plural = "Control Loss Bands"
        ordering = ["trigger", "outcome__success_level"]
        constraints = [
            models.UniqueConstraint(
                fields=["trigger", "outcome"],
                name="unique_control_loss_band_per_trigger_outcome",
            ),
        ]

    validate_against_stored_siblings: bool = True

    def clean(self) -> None:
        """Reject a forced form off the moon, and a band that breaks monotonic order."""
        from world.conditions.control_loss_bands import (  # noqa: PLC0415
            validate_control_loss_bands,
        )

        super().clean()
        if self.trigger_id is None:
            return
        if self.forces_form and self.trigger.fires_on != ControlLossFiresOn.MOON_PULL:
            raise ValidationError({"forces_form": "Only a moon-pull trigger can force a form."})
        if not self.validate_against_stored_siblings or self.outcome_id is None:
            return
        siblings = [
            band
            for band in ControlLossBand.objects.filter(trigger_id=self.trigger_id).select_related(
                "outcome"
            )
            if band.pk is None or band.pk != self.pk
        ]
        problems = validate_control_loss_bands([*siblings, self])
        if problems:
            raise ValidationError(problems)

    def __str__(self) -> str:
        return f"{self.trigger}: {self.outcome.name}"


@receiver(pre_delete, sender=ConditionInstance)
def _retire_grip(instance, **_kwargs):
    """A deleted grip must never leave behind a playable standalone LOCK."""
    from world.conditions.severity_meters import close_grip  # noqa: PLC0415

    if instance.condition.is_clash_lock:
        close_grip(instance)
