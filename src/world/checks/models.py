"""Check system models."""

from collections.abc import Sequence
from typing import ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PrunedCachedProperty
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.areas.positioning.constants import PositionKind
from world.assets.constants import AssetStatus
from world.checks.constants import (
    CheckCallTargetStatus,
    EffectTarget,
    EffectType,
    InfectionTarget,
    PositionDestination,
    PrimumRevealScope,
)

# Modifier value table, level baselines and tapers (#4594).
from world.checks.modifier_models import (  # noqa: F401
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
    ModifierTaper,
    ModifierValue,
)

# Import outcome models so migrations and admin discover them.
from world.checks.outcome_models import ConsequenceOutcome, ConsequenceOutcomeModifier  # noqa: F401

# The level share of the check scale (#5093).
from world.checks.scale_config import CheckScaleConfig  # noqa: F401
from world.contributors.models import CreditedContent
from world.scenes.action_constants import DifficultyChoice

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
CHECK_TYPE_MODEL = "arxii.CheckType"
CHECK_OUTCOME_MODEL = "arxii.CheckOutcome"


class OutcomeTierAward(SharedMemoryModel):
    """Shared base: one authored scalar per graded CheckOutcome tier.

    Generalizes the pattern `world.societies.models.GangTurfReputationAward`
    already used correctly — a staff-tunable DB row per canonical outcome tier,
    instead of a bespoke Python threshold re-derivation. Concrete subclasses add
    their own single value field (name/type/unit differs per consumer); this
    base only standardizes the tier FK. A missing row is a content gap for the
    consumer to handle explicitly (see each subclass's docstring), not a crash
    baked into this base.
    """

    outcome_tier = models.OneToOneField(
        CHECK_OUTCOME_MODEL,
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s",
    )

    class Meta:
        abstract = True
        ordering = ["outcome_tier__success_level"]


class CheckCategory(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Grouping for check types (Social, Combat, Exploration, Magic)."""

    name = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_social = models.BooleanField(
        default=False,
        help_text=(
            "Whether a check in this category is a social check (#5381). A crashout on a "
            "social check adds its fatigue to the social pool; on any other check it goes "
            "to the mental pool."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name_plural = "Check categories"

    def __str__(self):
        return self.name


class CheckType(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Staff-defined check type with trait and aspect composition.

    A row may instead be synthesized per character (one per CharacterSheet, via
    ``world.magic.seeds_checks.ensure_character_magic_check_type``) rather than
    staff-authored — ``owner_sheet`` discriminates the two.
    """

    name = models.CharField(max_length=100)
    category = models.ForeignKey(
        CheckCategory,
        on_delete=models.CASCADE,
        related_name="check_types",
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)
    # Set for the per-character CheckType `ensure_character_magic_check_type` synthesizes
    # (one per CharacterSheet). NULL means staff/lore-authored. The export filters on this
    # so a player's signature check never ships in the content corpus (#2724). Points at
    # CharacterSheet rather than ObjectDB: this can only ever be a character's row.
    owner_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="owned_check_types",
        help_text="Character this synthesized check belongs to. NULL = staff-authored.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name", "category"]
        dependencies = ["arxii.CheckCategory"]

    class Meta:
        ordering = ["category__display_order", "display_order", "name"]
        unique_together = ["name", "category"]

    def __str__(self):
        return self.name

    @property
    def public_name(self) -> str:
        """The name a reader other than its owner is shown for this check.

        A check made for one character carries that character's sheet id in its name, so
        anything every reader sees (a roll line, a wheel, a telnet line) names it by its
        category instead.
        """
        return str(self.category.name) if self.owner_sheet_id is not None else str(self.name)

    # The rows a check is composed of, each list loaded once and kept on the check type
    # (ADR-0298). A row's save or delete clears them through its ``related_cache_fields``,
    # and a queryset or cascade delete is pruned out on the next read.

    @PrunedCachedProperty
    def cached_trait_rows(self) -> list["CheckTypeTrait"]:
        return list(self.traits.select_related("trait").all())

    @PrunedCachedProperty
    def cached_specialization_rows(self) -> list["CheckTypeSpecialization"]:
        return list(self.specializations.select_related("specialization").all())

    @PrunedCachedProperty
    def cached_capability_rows(self) -> list["CheckTypeCapabilityModifier"]:
        return list(self.capability_modifiers.select_related("capability").all())

    @PrunedCachedProperty
    def cached_aspect_rows(self) -> list["CheckTypeAspect"]:
        return list(self.aspects.select_related("aspect").all())


class CheckTypeTrait(NaturalKeyMixin, RelatedCacheClearingMixin, SharedMemoryModel):
    """Weighted trait contribution to a check type."""

    check_type = models.ForeignKey(
        CheckType,
        on_delete=models.CASCADE,
        related_name="traits",
    )
    trait = models.ForeignKey(
        "arxii.Trait",
        on_delete=models.CASCADE,
        related_name="check_type_traits",
    )
    weight = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=1.0,
        help_text="Multiplier for this trait's contribution (default 1.0)",
    )

    objects = NaturalKeyManager()

    # Clears the check type's cached row lists on save and delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["check_type"]

    class NaturalKeyConfig:
        fields = ["check_type", "trait"]
        dependencies = [CHECK_TYPE_MODEL, "arxii.Trait"]

    class Meta:
        unique_together = ["check_type", "trait"]

    def __str__(self):
        return f"{self.check_type.name}: {self.trait.name} ({self.weight}x)"


class CheckTypeCapabilityModifier(NaturalKeyMixin, RelatedCacheClearingMixin, SharedMemoryModel):
    """Weighted capability contribution to a check type."""

    check_type = models.ForeignKey(
        CheckType,
        on_delete=models.CASCADE,
        related_name="capability_modifiers",
    )
    capability = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.CASCADE,
        related_name="check_type_modifiers",
    )
    weight = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=1.0,
        help_text=(
            "Multiplier applied to the character's effective capability value MINUS "
            "its innate baseline, so an unimpaired character contributes 0. "
            "Per-check contribution is int(sum of weight x deviation) truncated toward zero."
        ),
    )

    objects = NaturalKeyManager()

    # Clears the check type's cached row lists on save and delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["check_type"]

    class NaturalKeyConfig:
        fields = ["check_type", "capability"]
        dependencies = [CHECK_TYPE_MODEL, "arxii.CapabilityType"]

    class Meta:
        unique_together = ["check_type", "capability"]

    def __str__(self):
        return f"{self.check_type.name}: {self.capability.name} ({self.weight}x)"


class CheckTypeAspect(NaturalKeyMixin, RelatedCacheClearingMixin, SharedMemoryModel):
    """Weighted aspect relevance for a check type."""

    check_type = models.ForeignKey(
        CheckType,
        on_delete=models.CASCADE,
        related_name="aspects",
    )
    aspect = models.ForeignKey(
        "arxii.Aspect",
        on_delete=models.CASCADE,
        related_name="check_type_aspects",
    )
    weight = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=1.0,
        help_text="Relevance multiplier for this aspect (default 1.0)",
    )

    objects = NaturalKeyManager()

    # Clears the check type's cached row lists on save and delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["check_type"]

    class NaturalKeyConfig:
        fields = ["check_type", "aspect"]
        dependencies = [CHECK_TYPE_MODEL, "arxii.Aspect"]

    class Meta:
        unique_together = ["check_type", "aspect"]

    def __str__(self):
        return f"{self.check_type.name}: {self.aspect.name} ({self.weight}x)"


class CheckTypeSpecialization(NaturalKeyMixin, RelatedCacheClearingMixin, SharedMemoryModel):
    """Weighted specialization contribution to a check type (#1688).

    The third leg of the standing **stat + skill + specialization** check shape (see
    ``docs/roadmap/design-tenets.md``): the parent skill rides the ordinary ``CheckTypeTrait``
    path (a skill is Trait-backed), and this adds the specialization on top **when the character
    owns it** — ``CharacterSpecializationValue`` is 0 for a non-owner, so a non-specialist simply
    rolls stat + skill. Specialization values scale like skills, so they convert through the same
    ``PointConversionRange`` as a SKILL trait.
    """

    check_type = models.ForeignKey(
        CheckType,
        on_delete=models.CASCADE,
        related_name="specializations",
    )
    specialization = models.ForeignKey(
        "arxii.Specialization",
        on_delete=models.CASCADE,
        related_name="check_type_specializations",
    )
    weight = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=1.0,
        help_text="Multiplier for this specialization's contribution (default 1.0)",
    )

    objects = NaturalKeyManager()

    # Clears the check type's cached row lists on save and delete (ADR-0298).
    related_cache_fields: ClassVar[list[str]] = ["check_type"]

    class NaturalKeyConfig:
        fields = ["check_type", "specialization"]
        dependencies = [CHECK_TYPE_MODEL, "arxii.Specialization"]

    class Meta:
        unique_together = ["check_type", "specialization"]

    def __str__(self):
        return f"{self.check_type.name}: {self.specialization.name} ({self.weight}x)"


# ---------------------------------------------------------------------------
# Generic Consequence system
# ---------------------------------------------------------------------------


class Consequence(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A possible outcome tied to a CheckOutcome tier.

    Generic consequence used by any system that maps check results to weighted
    outcomes: challenges, combat, magic, social scenes, etc. Domain-specific
    systems reference Consequence via through models that add context
    (e.g., ChallengeTemplateConsequence adds resolution_type).

    **Lore-authorable (#3071):** the effect layer is the load-bearing gap the
    template/link layer (``ChallengeTemplate``, mission routes) already crossed —
    a `ConsequenceEffect` is what actually fires a reward when an outcome lands,
    and until #3071 it was seeder/admin-only. Natural key is
    ``(outcome_tier, label)`` — there is no DB-enforced uniqueness backing it
    (mirrors ``ActionEnhancement``, #3034: several production seeders create rows
    via ``.objects.get_or_create()``/``.objects.create()`` directly, and adding a
    constraint now risks colliding with those). ``outcome_tier`` (``CheckOutcome``)
    itself is not corpus content (it's core mechanical scaffolding, not lore), but
    it carries its own natural key (``name``), so a `Consequence` fixture row
    resolves it by name against whatever `CheckOutcome` rows already exist on the
    target database.
    """

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["outcome_tier", "label"]
        dependencies = [CHECK_OUTCOME_MODEL]

    outcome_tier = models.ForeignKey(
        CHECK_OUTCOME_MODEL,
        on_delete=models.CASCADE,
        related_name="consequences",
    )
    label = models.CharField(max_length=200)
    mechanical_description = models.TextField(blank=True)
    weight = models.PositiveIntegerField(default=1)
    character_loss = models.BooleanField(default=False)
    theater = models.BooleanField(
        default=False,
        help_text=(
            "Authored drama flag (#924): a tier pool containing this "
            "consequence fires the roulette reveal even without a "
            "character_loss candidate (character_loss always fires it)."
        ),
    )
    deliberately_free = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "Trial rule (#4501): this consequence makes an entry that opens a technique "
            "known, or trains one, with no cost on purpose. Needs free_reason."
        ),
    )
    free_reason = models.TextField(
        blank=True,
        default="",
        db_default="",
        help_text="Why a technique-opening consequence is deliberately free of cost.",
    )
    death_check_difficulty_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The level the death check at this consequence meets (#5424). Blank: the vitals "
            "base, counted above the scene's level."
        ),
    )

    def __str__(self) -> str:
        return self.label

    def clean(self) -> None:
        """A deliberately-free consequence states why (#4501).

        The whole-set cost rule is ``trial_rule_errors``: it needs the consequence's
        effects, which a form saves after this model's ``clean`` runs, so the inline
        formset and the Trial builder call it with the proposed set instead.
        """
        super().clean()
        if self.deliberately_free and not self.free_reason.strip():
            raise ValidationError({"free_reason": "Say why this is deliberately free of cost."})
        if self.free_reason.strip() and not self.deliberately_free:
            raise ValidationError(
                {"deliberately_free": "A reason is written; tick deliberately free, or clear it."}
            )

    def trial_rule_errors(self, effects: Sequence["ConsequenceEffect"] | None = None) -> list[str]:
        """Trial save rules over this consequence's effect set (#4501).

        ``effects`` is the proposed set (unsaved rows allowed); defaults to the saved ones.
        """
        from world.checks.trial_rules import consequence_trial_errors  # noqa: PLC0415

        if effects is None:
            effects = list(self.effects.all()) if self.pk else []
        return consequence_trial_errors(self, effects)


class ConsequenceEffect(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A structured mechanical effect applied when a consequence is selected.

    Each consequence can have zero or more effects, executed in order.
    The effect_type determines which fields are relevant; clean() validates
    that the correct fields are populated.

    **Lore-authorable (#3071):** natural key is ``(consequence, execution_order)``
    — no DB-enforced uniqueness (mirrors ``Consequence`` above and
    ``ActionEnhancement``, #3034), since execution order is already how authors
    and code alike distinguish one effect row from a sibling on the same
    consequence.
    """

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["consequence", "execution_order"]
        dependencies = ["arxii.Consequence"]

    consequence = models.ForeignKey(
        Consequence,
        on_delete=models.CASCADE,
        related_name="effects",
    )
    effect_type = models.CharField(
        max_length=32,
        choices=EffectType.choices,
    )
    execution_order = models.PositiveIntegerField(default=0)
    target = models.CharField(
        max_length=20,
        choices=EffectTarget.choices,
        default=EffectTarget.SELF,
    )

    # Condition effects
    condition_template = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )
    condition_severity = models.PositiveIntegerField(null=True, blank=True)

    # Relationship-condition effects (#1697) — the directed-allure write side. The flirt/seduce
    # TARGET becomes Attracted To the actor; a null duration is permanent, a set duration creates a
    # temporary (expiring) condition (e.g. Very Attracted). Direction is resolved in the handler.
    relationship_condition = models.ForeignKey(
        "arxii.RelationshipCondition",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )
    relationship_condition_duration = models.DurationField(null=True, blank=True)

    # SHIFT_AFFECTION effects (#1697): signed track points applied to the TARGET's
    # relationship toward the actor (positive → Regard, negative → Friction),
    # first-per-scene-per-pair (see relationships.AffectionShift).
    affection_amount = models.IntegerField(null=True, blank=True)

    # SHIFT_NPC_REGARD effects (#2039): signed delta applied to the TARGET's
    # NpcRegard toward the actor (nemesis/toxic-bond buildup). Content-authored,
    # mirrors affection_amount — never derived at resolution time.
    npc_regard_amount = models.IntegerField(null=True, blank=True)

    # Property effects
    property = models.ForeignKey(
        "arxii.Property",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )
    property_value = models.PositiveIntegerField(null=True, blank=True)

    # Distinction-grant effects (#2037) — the consequence-pool acquisition source.
    # distinction_rank mirrors property_value: null means "advance one step" (the
    # grant_distinction seam's default), a set value means "set/raise to that rank".
    distinction = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )
    distinction_rank = models.PositiveIntegerField(null=True, blank=True)

    # Consumable restoration/intoxication effects (#2852)
    fatigue_amount = models.PositiveIntegerField(
        null=True, blank=True, help_text="RESTORE_FATIGUE: points recovered."
    )
    fatigue_category = models.CharField(
        max_length=16,
        blank=True,
        default="",
        help_text="RESTORE_FATIGUE: fatigue pool category (physical/social/mental).",
    )
    anima_amount = models.PositiveIntegerField(
        null=True, blank=True, help_text="RESTORE_ANIMA: anima points restored (clamped to max)."
    )
    intoxication_potency = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="INTOXICATE: severity added per use."
    )

    # Damage effects (stubbed — needs HP/combat system). A WEAR_ITEM effect reads it as the
    # durability the item used loses.
    damage_amount = models.PositiveIntegerField(null=True, blank=True)
    damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )

    # Flow effects
    flow_definition = models.ForeignKey(
        "arxii.FlowDefinition",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )

    # Codex effects
    codex_entry = models.ForeignKey(
        "arxii.CodexEntry",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )

    # Secret-grant effects (#3071) — mirrors codex_entry above. FK direction is
    # specific->general per ADR-0010: this consumer points at the reusable
    # secrets.Secret primitive, so secrets stays dependency-free.
    secret = models.ForeignKey(
        "arxii.Secret",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )

    # Legend award effects
    legend_base_value = models.PositiveIntegerField(null=True, blank=True)
    legend_source_type = models.ForeignKey(
        "arxii.LegendSourceType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consequence_effects",
    )
    legend_description_template = models.TextField(blank=True, default="")
    # #2987: the authored crime-tagging seam for pipeline deeds. Read only by
    # LEGEND_AWARD: _legend_award passes these through create_legend_event, so
    # the minted deed is born crime-tagged (tag_deed_crimes) and, when public
    # and interaction-anchored, opens a WITNESS reaction window for bystanders.
    # FK direction per ADR-0010: this consumer points at the justice CrimeKind
    # primitive; justice never imports checks.
    crime_kinds = models.ManyToManyField(
        "arxii.CrimeKind",
        blank=True,
        related_name="consequence_effects",
        help_text=(
            "Crime kinds the awarded deed is an instance of (LEGEND_AWARD only)."
            " A tagged deed accrues pursuit heat as word spreads and can open a"
            " bystander WITNESS reaction window."
        ),
    )

    # Capture effects (#931). Both optional: a captor org may be unnamed, and
    # the off-screen-loss flag defaults to the safe "never lost off-screen".
    capture_captor_organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="capture_consequence_effects",
        help_text="The org that takes the captive (and issues any ransom). Optional.",
    )
    capture_offscreen_loss_allowed = models.BooleanField(
        default=False,
        help_text=(
            "Authored default for the captive's off-screen-loss flag. False keeps"
            " the captive un-loseable while the player is away."
        ),
    )
    # Phase-4 per-capture overrides (#931). Each falls through to the one
    # CaptivityConfig default when left unset, so a marquee captor hand-crafts
    # its own cell + loops here while routine captures use the singleton.
    capture_captive_template = models.ForeignKey(
        "arxii.MissionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Override mission granted to this captive (escape + get-word-out loops)."
            " Unset = the CaptivityConfig default."
        ),
    )
    capture_rescue_template = models.ForeignKey(
        "arxii.MissionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Override rescue mission for this capture. Unset = the CaptivityConfig default.",
    )
    capture_cell_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Override cell room name. Unset = the CaptivityConfig default.",
    )
    capture_cell_description = models.TextField(
        blank=True,
        default="",
        help_text="Override cell room description. Unset = the CaptivityConfig default.",
    )
    capture_clue_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Override rescue-clue name at the capture site. Unset = CaptivityConfig default.",
    )
    capture_clue_description = models.TextField(
        blank=True,
        default="",
        help_text="Override rescue-clue description. Unset = the CaptivityConfig default.",
    )
    capture_clue_detect_difficulty_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Override Search difficulty to spot the rescue clue. Unset = config "
            "default. Authored as a level (0 = no difficulty): the roll meets that "
            "level's baseline."
        ),
    )

    # Trial effects (#4501). ``grants_known`` is read by GRANT_CODEX; the rest by
    # TECHNIQUE_TRAINING. ``scar_is_cosmetic`` is read by MAGICAL_SCARS.
    grants_known = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "GRANT_CODEX: make the entry KNOWN (through grant_codex_entry) instead of an "
            "uncovered lead. Success and Critical Success only."
        ),
    )
    technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consequence_effects",
        help_text="TECHNIQUE_TRAINING: the technique the trial trains. Never an ultimate.",
    )
    training_points = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="TECHNIQUE_TRAINING: points put on the technique's training meter.",
    )
    training_meter_size = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "TECHNIQUE_TRAINING: size of the meter this effect starts when the character has "
            "none. Authored per trial, as TechniqueGrant.acquisition_ap_cost is."
        ),
    )
    grants_technique_outright = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "TECHNIQUE_TRAINING: Critical Success only. Mint the technique through "
            "learn_technique with the TRIAL origin; every prerequisite is still checked."
        ),
    )
    scar_is_cosmetic = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "MAGICAL_SCARS: queue a cosmetic Mage Scar (no drawbacks, no wait on advancement). "
            "Never counts as a cost. Allowed on any result, except that a trial gives one only "
            "at Success or Critical Success."
        ),
    )

    # REVEAL_PRIMUM (#5125, #3771): how much of the Primum and charge in the room she perceives.
    primum_reveal = models.CharField(
        max_length=12,
        choices=PrimumRevealScope.choices,
        blank=True,
        default="",
        help_text=(
            "REVEAL_PRIMUM: how much of the Primum and charge in the place the character "
            "perceives. The strongest substance and resonance only, or every one."
        ),
    )

    # INFECT_FROM_SURPLUS (#5347): where a cast's surplus spreads, and how much of it.
    infection_target = models.CharField(
        max_length=16,
        choices=InfectionTarget.choices,
        blank=True,
        default="",
        verbose_name="Spreads into",
        help_text=(
            "INFECT_FROM_SURPLUS: where the surplus spreads. Nothing moves for a pair of "
            "affinities that has no Fall rate."
        ),
    )
    surplus_percent = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MaxValueValidator(100)],
        verbose_name="Percent of the surplus",
        help_text=(
            "INFECT_FROM_SURPLUS: each row moves floor(surplus x percent / 100) points, at least 1."
        ),
    )

    # Positioning / reshaping effects (#1018). Resolved contextually within the
    # actor's room at apply time; no FK to a per-room runtime Position.
    position_name = models.CharField(max_length=50, blank=True, default="")
    position_name_b = models.CharField(max_length=50, blank=True, default="")
    position_kind = models.CharField(
        max_length=20, choices=PositionKind.choices, blank=True, default=""
    )
    position_description = models.TextField(blank=True, default="")
    position_destination = models.CharField(
        max_length=20, choices=PositionDestination.choices, blank=True, default=""
    )
    position_connect_from_actor = models.BooleanField(default=True)
    position_place_occupant = models.BooleanField(default=False)

    # Asset status effects (#1905). Transitions an NPCAsset to a new status
    # (COMPROMISED/LOST/DISMISSED) as a consequence of a scene/stake/encounter.
    asset_status_target = models.CharField(
        max_length=20,
        choices=AssetStatus.choices,
        blank=True,
        default="",
        help_text=(
            "Target status for ASSET_STATUS effects (COMPROMISED/LOST/DISMISSED). "
            "Transitions all ACTIVE assets owned by the target character."
        ),
    )

    class Meta:
        ordering = ["execution_order"]

    def __str__(self) -> str:
        return f"{self.consequence.label}: {self.get_effect_type_display()}"

    # Maps effect_type -> list of (field_name, id_attr) that must be set.
    _REQUIRED_FIELDS: dict[str, list[tuple[str, str]]] = {
        EffectType.APPLY_CONDITION: [("condition_template", "condition_template_id")],
        EffectType.REMOVE_CONDITION: [("condition_template", "condition_template_id")],
        EffectType.SET_RELATIONSHIP_CONDITION: [
            ("relationship_condition", "relationship_condition_id")
        ],
        EffectType.ADD_PROPERTY: [("property", "property_id")],
        EffectType.REMOVE_PROPERTY: [("property", "property_id")],
        EffectType.GRANT_DISTINCTION: [("distinction", "distinction_id")],
        EffectType.DEAL_DAMAGE: [
            ("damage_amount", "damage_amount"),
            ("damage_type", "damage_type_id"),
        ],
        EffectType.LAUNCH_ATTACK: [("damage_type", "damage_type_id")],
        EffectType.LAUNCH_FLOW: [("flow_definition", "flow_definition_id")],
        EffectType.GRANT_CODEX: [("codex_entry", "codex_entry_id")],
        EffectType.GRANT_SECRET: [("secret", "secret_id")],
        # MAGICAL_SCARS names no template: the handler reads only the severity (the scar's
        # tier); a template here was left over from before it queued a PendingAlteration
        # (#4513, so the Trial builder's scar cost and cosmetic reward need no stand-in row).
        EffectType.CREATE_POSITION: [("position_name", "position_name")],
        EffectType.SEVER_EDGE: [
            ("position_name", "position_name"),
            ("position_name_b", "position_name_b"),
        ],
        EffectType.CONNECT_EDGE: [
            ("position_name", "position_name"),
            ("position_name_b", "position_name_b"),
        ],
        EffectType.ASSET_STATUS: [("asset_status_target", "asset_status_target")],
        EffectType.RESTORE_FATIGUE: [
            ("fatigue_amount", "fatigue_amount"),
            ("fatigue_category", "fatigue_category"),
        ],
        EffectType.RESTORE_ANIMA: [("anima_amount", "anima_amount")],
        EffectType.INTOXICATE: [("intoxication_potency", "intoxication_potency")],
        EffectType.TECHNIQUE_TRAINING: [("technique", "technique_id")],
        EffectType.REVEAL_PRIMUM: [("primum_reveal", "primum_reveal")],
        EffectType.WEAR_ITEM: [("damage_amount", "damage_amount")],
        EffectType.INFECT_FROM_SURPLUS: [
            ("infection_target", "infection_target"),
            ("surplus_percent", "surplus_percent"),
        ],
    }

    def clean(self) -> None:
        """Validate that the correct fields are populated for the effect type."""
        errors: dict[str, str] = {}
        self._validate_required_fields(errors)
        if self.effect_type == EffectType.LEGEND_AWARD:
            self._validate_legend_award_fields(errors)
        else:
            self._validate_non_legend_award_fields(errors)
        if self.effect_type == EffectType.MOVE_TO_POSITION:
            self._validate_move_to_position_fields(errors)
        from world.checks.trial_rules import effect_trial_errors  # noqa: PLC0415

        errors.update(effect_trial_errors(self))

        if errors:
            raise ValidationError(errors)

    def _validate_required_fields(self, errors: dict[str, str]) -> None:
        """Populate *errors* for any per-effect-type required field left unset."""
        required = self._REQUIRED_FIELDS.get(self.effect_type, [])
        for field_name, id_attr in required:
            if not getattr(self, id_attr, None):
                errors[field_name] = f"{field_name} is required for {self.effect_type}"

    def _validate_legend_award_fields(self, errors: dict[str, str]) -> None:
        """Populate *errors* for LEGEND_AWARD-required fields left unset/invalid."""
        if not self.legend_base_value or self.legend_base_value <= 0:
            msg = "legend_base_value must be a positive integer for LEGEND_AWARD effects"
            errors["legend_base_value"] = msg
        if not self.legend_source_type_id:
            msg = "legend_source_type is required for LEGEND_AWARD effects"
            errors["legend_source_type"] = msg

    def _validate_non_legend_award_fields(self, errors: dict[str, str]) -> None:
        """Populate *errors* for legend fields that must stay unset off LEGEND_AWARD."""
        if self.legend_base_value is not None:
            msg = "legend_base_value must be null for non-LEGEND_AWARD effects"
            errors["legend_base_value"] = msg
        if self.legend_source_type_id:
            msg = "legend_source_type must be null for non-LEGEND_AWARD effects"
            errors["legend_source_type"] = msg
        if self.legend_description_template:
            msg = "legend_description_template must be blank for non-LEGEND_AWARD effects"
            errors["legend_description_template"] = msg

    def _validate_move_to_position_fields(self, errors: dict[str, str]) -> None:
        """Populate *errors* for MOVE_TO_POSITION-specific required fields."""
        if not self.position_destination:
            errors["position_destination"] = "position_destination is required for MOVE_TO_POSITION"
            return
        if self.position_destination == PositionDestination.NAMED and not self.position_name:
            errors["position_name"] = "position_name is required when destination is NAMED"


class CheckCall(SharedMemoryModel):
    """A GM's room-visible request that named targets roll a catalog check (#3295).

    Created by ``CallForCheckAction`` (JUNIOR+ GM). Anchored on the scene the
    call was issued in -- the same scene-scoped anchor other in-scene prompt
    rows use (mirrors ``Petition.scene``) -- rather than the room directly, so
    the call travels with the scene's own log/audience rules. Per-target
    answer/decline state lives on ``CheckCallTarget``, not here: a call with
    three targets is three independent prompts, not one shared yes/no.

    Never selects, composes, or fires a ``ConsequenceOutcome``/consequence pool
    (the #2118 firewall, restated for #3295) -- ``check_type``/``band`` are the
    only mechanical inputs, and answering a call just dispatches the same
    catalog self-check core every other surface here uses.
    """

    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.CASCADE,
        related_name="check_calls",
        help_text="The scene this call was issued in.",
    )
    caller_persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.CASCADE,
        related_name="check_calls_issued",
        help_text="The GM's persona at the moment of the call.",
    )
    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="check_calls",
        help_text="The authored catalog check being called for.",
    )
    band = models.CharField(
        max_length=20,
        choices=DifficultyChoice.choices,
        help_text="The DifficultyChoice band the calling GM picked -- theater, echoed to targets.",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"CheckCall({self.check_type.name} @ {self.band}, scene {self.scene_id})"


class CheckCallTarget(SharedMemoryModel):
    """One targeted player's answer state for a ``CheckCall`` (#3295).

    Row existence is the pending prompt; ``status`` moves PENDING ->
    ANSWERED/DECLINED exactly once (``resolved_at`` stamps that transition).
    Answering dispatches the SAME ``SceneSelfCheckAction`` core bound to the
    call's own ``check_type``/``band`` -- the target never picks their own.
    """

    call = models.ForeignKey(
        CheckCall,
        on_delete=models.CASCADE,
        related_name="targets",
    )
    target_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="check_call_targets",
        help_text="The character asked to roll.",
    )
    status = models.CharField(
        max_length=20,
        choices=CheckCallTargetStatus.choices,
        default=CheckCallTargetStatus.PENDING,
        db_index=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        unique_together = ["call", "target_sheet"]

    def __str__(self) -> str:
        return f"CheckCallTarget({self.target_sheet_id}, {self.status})"
