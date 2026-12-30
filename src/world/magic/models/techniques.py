"""Techniques: player-created magical abilities and their building blocks.

EffectType / TechniqueStyle / Restriction / IntensityTier are lookup tables.
Technique is the player-created ability; TechniqueCapabilityGrant ties a
technique to a conditions.Capability with intensity-scaled value.
CharacterTechnique links a character to a known technique.
TechniqueOutcomeModifier maps technique check outcomes to Soulfray resilience
modifiers.
TechniqueAppliedCondition is an authored through-model binding a Technique to a
ConditionTemplate with formula-based severity/duration scaling.
"""

from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.functional import cached_property

from actions.constants import ActionCategory, ActionTargetType
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from world.achievements.models import DiscoverableContent
from world.checks.constants import (
    VOW_ONLY_SIZE_REFUSAL,
    ModifierSize,
    is_vow_only_size,
)
from world.checks.exceptions import ModifierConfigError
from world.contributors.models import CreditedContent
from world.covenants.constants import RoleArchetype
from world.locations.constants import StatKey
from world.magic.constants import (
    CREATION_PERSONALIZATION_MAX_LEVEL,
    CUSTOM_TECHNIQUE_NAME_MAX_LENGTH,
    AcquisitionOrigin,
    RestrictionKind,
    TechniqueCategory,
    TechniqueFunction,
    TechniqueReach,
)
from world.magic.models.gifts import Gift
from world.magic.skill_choices import (
    MAGIC_PICKER_SKILL_CHOICES,
    MAGIC_PICKER_SKILL_ERROR_MESSAGES,
    MAGIC_PICKER_SKILL_HELP,
)
from world.vitals.constants import NEVER_TO_FULL_FRACTION

if TYPE_CHECKING:
    from world.magic.models.power_config import CapabilityPowerConfig
    from world.magic.types.technique_effects import TechniqueEffectPayload

# App-qualified model paths repeated across FK references; centralized for dedup.
_TECHNIQUE_MODEL = "arxii.Technique"
_CONDITION_TEMPLATE_MODEL = "arxii.ConditionTemplate"
_CAPABILITY_TYPE_MODEL = "arxii.CapabilityType"

# Inert-apply-only-knob validation message, extracted to satisfy S1192.
_INERT_FOR_REMOVAL_ROW = "Inert for a removal row; leave at 0."

# Sentinel distinguishing "no config argument passed" (self-fetch) from an explicit
# ``config=None`` (caller already established no row exists — skip the fetch). Lets a
# sweep over many grants fetch CapabilityPowerConfig once and hand it to every
# ``calculate_value()`` call without re-triggering a per-grant query (#2708 Task 5 review).
_CONFIG_UNSET = object()


class ConditionTargetKind(models.TextChoices):
    """Who a condition applied by a technique targets."""

    SELF = "self", "Self"
    ALLY = "ally", "Ally"
    ENEMY = "enemy", "Enemy"


class EffectTypeManager(NaturalKeyManager):
    """Manager for EffectType with natural key support."""


class EffectType(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Type of magical effect.

    Defines types of magical effects (e.g., Attack, Defense, Buff, Movement).
    Some effects have power scaling (Attack, Defense), others are binary
    (Movement, Flight). Used in character creation to categorize techniques.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Effect type name (e.g., 'Attack', 'Defense', 'Movement').",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of this effect type.",
    )
    base_power = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Base power value for scaled effects. Null for binary effects.",
    )
    base_anima_cost = models.PositiveIntegerField(
        default=2,
        help_text="Base anima cost for this effect type.",
    )
    has_power_scaling = models.BooleanField(
        default=True,
        help_text="Whether this effect type uses power scaling.",
    )
    category = models.CharField(
        max_length=16,
        choices=TechniqueCategory.choices,
        default=TechniqueCategory.UTILITY,
        help_text=(
            "Player-facing grouping (Offense/Defense/...) for CG and category-keyed modifiers."
        ),
    )

    objects = EffectTypeManager()

    class Meta:
        verbose_name = "Effect Type"
        verbose_name_plural = "Effect Types"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class TechniqueStyleManager(NaturalKeyManager):
    """Manager for TechniqueStyle with natural key support."""


class TechniqueStyle(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    How a practitioner works magic (Manifestation, Subtle, Prayer, Incantation…).

    Style is a property of the **caster**, not of the technique (#2700): it hangs off
    ``classes.Path.style``, so the same catalog ``Technique`` is an Incantation when a
    Path of Tomes character casts it and a Manifestation when a Path of Steel one does.
    Many paths may share a style (higher-stage paths inherit their line's style).

    Exception: a Minor Gift may override this for its own techniques via
    ``Gift.style`` — a species gift the character never chose doesn't inherit the
    caster's Path-chosen manner (#2905, ADR-0199). The override affects
    ``cast_concealment`` and the cast's ``skill`` (``casting_style``); capability gating
    below still reads the caster's own Path style.

    The style also carries the cast's magic skill (#5002, ADR-5002): how a character
    works magic and how good they are at it are one thing seen from two sides, so a cast
    adds the ``skill`` of the style it is worked in unless the technique sets its own.

    Mechanical, not decorative: a style's ``StyleCapabilityRequirement`` rows gate
    casting on the caster's capabilities (an Incantation caster who cannot speak cannot
    incant). This does not conflict with ADR-0136 — the system still never dictates how
    a cast *looks*; players narrate that. Style answers what casting *requires*.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Style name (e.g., 'Manifestation', 'Subtle', 'Prayer').",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of this technique style.",
    )
    skill = models.ForeignKey(
        "arxii.Skill",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="technique_styles",
        limit_choices_to=MAGIC_PICKER_SKILL_CHOICES,
        error_messages=MAGIC_PICKER_SKILL_ERROR_MESSAGES,
        help_text=(
            "The skill every cast worked in this style adds (#5002): a Path's casts take "
            "the Path style's skill, a Gift with its own style takes that style's. A "
            "technique's own skill, if set, wins. Blank = casts in this style add no "
            f"skill. {MAGIC_PICKER_SKILL_HELP}"
        ),
    )
    cast_concealment = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "How hard it is to notice a cast worked in this style (#2710). 0 = overt: "
            "the cast is posed to the whole room exactly as an unconcealed cast is, and "
            "no detection check runs at all. Above 0 this is the difficulty floor an "
            "observer must beat, on top of the caster's own level opposition — so a "
            "Subtle style sits high and Manifestation stays 0. A magnitude, not a flag: "
            "styles differ in how subtle they are, not merely whether they are."
        ),
    )
    objects = TechniqueStyleManager()

    class Meta:
        ordering = ["name"]
        verbose_name = "Technique Style"
        verbose_name_plural = "Technique Styles"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name

    @cached_property
    def cached_capability_requirements(self) -> list:
        """Capability requirements this style imposes. Supports Prefetch(to_attr=)."""
        return list(self.capability_requirements.select_related("capability"))


class RestrictionManager(NaturalKeyManager):
    """Manager for Restriction with natural key support."""


class Restriction(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A limitation that can be applied to techniques for power bonuses.

    Restrictions like "Touch Range" or "Undead Only" limit how a technique
    can be used in exchange for increased power. Each restriction specifies
    which effect types it can apply to.
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Name of the restriction (e.g., 'Touch Range', 'Undead Only').",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of this restriction's limitations.",
    )
    power_bonus = models.PositiveIntegerField(
        default=10,
        help_text=(
            "DESIGN: refunded against a design's power cost in the technique builder. "
            "PRICE: added to the caster's power on every cast, as a power-ledger term."
        ),
    )
    kind = models.CharField(
        max_length=10,
        choices=RestrictionKind.choices,
        default=RestrictionKind.DESIGN,
        help_text=(
            "DESIGN: limits a technique design and refunds its builder budget. "
            "PRICE: a visible cost a caster attaches to their own hold of a technique; "
            "its power bonus is added to every cast (#4099)."
        ),
    )
    creation_point_cost = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="PRICE only: character-creation points to take this price. Blank = "
        "not offered in creation.",
    )
    cast_narration = models.CharField(
        max_length=200,
        blank=True,
        help_text="PRICE only: the clause cast narration adds when the caster pays this "
        "price. Blank = the price's name.",
    )
    allowed_effect_types = models.ManyToManyField(
        EffectType,
        blank=True,
        related_name="available_restrictions",
        help_text="Effect types this restriction can be applied to.",
    )
    inflicted_condition = models.ForeignKey(
        _CONDITION_TEMPLATE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inflicting_prices",
        help_text=(
            "PRICE only: a condition applied to the caster on every cast that pays this "
            "price. Its own authored rules decide stacking and refreshing. Blank = none."
        ),
    )
    # #5018: a technique that needs surroundings its own gift does not make (wet air for a
    # storm technique). Never a refusal: unmet, the cast takes a heavy named roll penalty.
    surroundings_stat = models.CharField(
        verbose_name="Which room condition it needs",
        max_length=20,
        choices=StatKey.choices,
        blank=True,
        help_text=(
            "DESIGN only: the room condition this technique needs, such as Wet exposure for "
            "a storm technique. Leave blank for none. If its own gift already draws on this "
            "condition, this does nothing and refunds nothing."
        ),
    )
    surroundings_min = models.SmallIntegerField(
        verbose_name="At least",
        null=True,
        blank=True,
        help_text="DESIGN only: the room condition must be at least this. Blank = no floor.",
    )
    surroundings_max = models.SmallIntegerField(
        verbose_name="At most",
        null=True,
        blank=True,
        help_text="DESIGN only: the room condition must be at most this. Blank = no ceiling.",
    )

    objects = RestrictionManager()

    class Meta:
        verbose_name = "Restriction"
        verbose_name_plural = "Restrictions"
        constraints = [
            models.CheckConstraint(
                check=models.Q(surroundings_stat="") | models.Q(kind=RestrictionKind.DESIGN),
                name="restriction_surroundings_design_only",
            ),
            models.CheckConstraint(
                check=models.Q(surroundings_stat="")
                | models.Q(surroundings_min__isnull=False)
                | models.Q(surroundings_max__isnull=False),
                name="restriction_surroundings_has_bound",
            ),
            models.CheckConstraint(
                check=models.Q(surroundings_min__isnull=True)
                | models.Q(surroundings_max__isnull=True)
                | models.Q(surroundings_min__lte=models.F("surroundings_max")),
                name="restriction_surroundings_min_le_max",
            ),
            models.CheckConstraint(
                check=models.Q(creation_point_cost__isnull=True)
                | models.Q(kind=RestrictionKind.PRICE),
                name="restriction_creation_cost_price_only",
            ),
            models.CheckConstraint(
                check=models.Q(inflicted_condition__isnull=True)
                | models.Q(kind=RestrictionKind.PRICE),
                name="restriction_inflicted_condition_price_only",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return f"{self.name} (+{self.power_bonus})"

    def clean(self) -> None:
        """A consumed component or an inflicted condition belongs to a PRICE only (#4099).

        The condition half is also a DB constraint; the component half spans tables,
        so it is checked here (for an existing row) and on each requirement row.
        """
        super().clean()
        self._clean_surroundings()
        if self.kind == RestrictionKind.PRICE:
            return
        errors: dict[str, str] = {}
        if self.inflicted_condition_id is not None:
            errors["inflicted_condition"] = "Only a PRICE restriction can inflict a condition."
        if self.pk is not None and self.component_requirements.exists():
            errors["kind"] = "Remove this restriction's consumed components before changing kind."
        if errors:
            raise ValidationError(errors)

    def _clean_surroundings(self) -> None:
        """The surroundings columns (#5018): DESIGN only, a bound when set, in range."""
        has_bound = self.surroundings_min is not None or self.surroundings_max is not None
        if not self.surroundings_stat:
            if has_bound:
                raise ValidationError(
                    {"surroundings_stat": "Pick the room condition these bounds are for."}
                )
            return
        errors: dict[str, str] = {}
        if self.kind != RestrictionKind.DESIGN:
            errors["surroundings_stat"] = "Only a DESIGN restriction can need surroundings."
        if not has_bound:
            errors["surroundings_min"] = "Give an 'at least' or an 'at most' value."
        errors.update(self._surroundings_bound_errors())
        if errors:
            raise ValidationError(errors)

    def _surroundings_bound_errors(self) -> dict[str, str]:
        """Each bound inside the room condition's range, and at least no higher than at most."""
        from world.locations.services import stat_bounds  # noqa: PLC0415

        try:
            low, high = stat_bounds(StatKey(self.surroundings_stat))
        except ModifierConfigError:
            return {"surroundings_stat": "This room condition has no bounds row yet."}
        errors = {
            field: f"This room condition runs from {low} to {high}."
            for field, value in (
                ("surroundings_min", self.surroundings_min),
                ("surroundings_max", self.surroundings_max),
            )
            if value is not None and not low <= value <= high
        }
        lowest, highest = self.surroundings_min, self.surroundings_max
        if lowest is not None and highest is not None and lowest > highest:
            errors["surroundings_max"] = "'At most' cannot be below 'at least'."
        return errors

    @PrunedCachedProperty
    def cached_allowed_effect_types(self) -> list:
        """Effect types this restriction can apply to. Supports Prefetch(to_attr=)."""
        return list(self.allowed_effect_types.all())


class PriceComponentRequirement(SharedMemoryModel):
    """An item a PRICE consumes on every cast that pays it (#4099, ADR-4099).

    The price-side sibling of ``RitualComponentRequirement``: the same template /
    quantity / minimum-quality columns, matched and consumed by the same shared
    ``gather_consumable_pks`` / ``consume_materials`` helpers. Touchstone mode is
    deliberately absent: a touchstone is attuned and kept, never spent per cast.
    """

    restriction = models.ForeignKey(
        Restriction,
        on_delete=models.CASCADE,
        related_name="component_requirements",
    )
    item_template = models.ForeignKey(
        "arxii.ItemTemplate",
        on_delete=models.PROTECT,
        related_name="price_requirements",
    )
    quantity = models.PositiveSmallIntegerField(default=1)
    min_quality_tier = models.ForeignKey(
        "arxii.QualityTier",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        verbose_name = "Price component"
        verbose_name_plural = "Price components"
        constraints = [
            models.UniqueConstraint(
                fields=["restriction", "item_template"],
                name="pricecomponentrequirement_unique_template",
            ),
            models.CheckConstraint(
                check=models.Q(quantity__gte=1),
                name="pricecomponentrequirement_quantity_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.restriction.name} consumes {self.quantity}x {self.item_template.name}"

    def clean(self) -> None:
        super().clean()
        # Read the attached object, not ``restriction_id``: on the admin add form the
        # parent restriction is still unsaved, so its id is None while its kind is set.
        try:
            restriction = self.restriction
        except Restriction.DoesNotExist:
            return
        if restriction.kind != RestrictionKind.PRICE:
            raise ValidationError(
                {"restriction": "Only a PRICE restriction can consume components."}
            )


class IntensityTierManager(NaturalKeyManager):
    """Manager for IntensityTier with natural key support, plus cached_all() (#1846)."""


class IntensityTier(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Configurable thresholds for power intensity effects.

    Defines named tiers (e.g., Minor, Moderate, Major) based on
    calculated power thresholds. Used to determine narrative
    descriptions and control modifiers for technique effects.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Display name for this tier (e.g., 'Minor', 'Moderate').",
    )
    threshold = models.PositiveIntegerField(
        unique=True,
        help_text="Minimum calculated power to reach this tier.",
    )
    control_modifier = models.IntegerField(
        default=0,
        validators=[MinValueValidator(0)],
        help_text=(
            "Control this tier adds to a cast at this intensity. It can only add "
            "control: higher intensity never costs control (#4727 decision 5)."
        ),
    )
    description = models.TextField(
        blank=True,
        help_text="Player-facing description of this intensity level.",
    )
    admin_notes = models.TextField(
        blank=True,
        help_text="Staff-only notes about this tier.",
    )

    objects = IntensityTierManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["threshold"]
        verbose_name = "Intensity Tier"
        verbose_name_plural = "Intensity Tiers"

    def __str__(self) -> str:
        return f"{self.name} (threshold: {self.threshold})"


class TechniqueManager(NaturalKeyManager):
    """Manager for Technique with natural key support (#2474/#2486).

    Keyed ``(gift, name)`` rather than ``name`` alone: ``name`` is not unique
    on its own (different gifts can reuse a technique name). Within one Gift
    the pair is DB-unique (``unique_technique_gift_name``).
    """


class Technique(NaturalKeyMixin, DiscoverableContent, CreditedContent, SharedMemoryModel):
    """
    A specific magical ability within a Gift.

    Techniques represent magical abilities with intensity (raw power) and control
    (safety/precision). When intensity exceeds control at runtime, effects become
    unpredictable and anima cost can spike. Level gates progression and derives tier.
    A staff-authored catalog table (post-#2426): techniques belong to a Gift, not to
    an individual character, and are shared across every character who knows the Gift.
    """

    name = models.CharField(
        max_length=200,
        help_text="Name of the technique (unique within its gift).",
    )
    gift = models.ForeignKey(
        Gift,
        on_delete=models.CASCADE,
        related_name="techniques",
        help_text="The gift this technique belongs to.",
    )
    effect_type = models.ForeignKey(
        EffectType,
        on_delete=models.PROTECT,
        related_name="techniques",
        help_text="The type of effect this technique produces.",
    )
    enhances_effect_type = models.ForeignKey(
        EffectType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enhanced_by_techniques",
        help_text=(
            "#2022: If set, this is an enhancement technique — it boosts "
            "techniques whose effect_type matches this field rather than "
            "being a standalone cast. Role-granted gifts primarily carry "
            "enhancement techniques so a well-matched vow amplifies existing "
            "kit instead of competing with it. Null = standalone technique."
        ),
    )
    restrictions = models.ManyToManyField(
        Restriction,
        blank=True,
        related_name="techniques",
        limit_choices_to={"kind": RestrictionKind.DESIGN},
        help_text="Restrictions applied to this technique for power bonuses.",
    )
    level = models.PositiveIntegerField(
        default=1,
        help_text="The level of this technique (determines tier).",
    )
    intensity = models.PositiveIntegerField(
        default=1,
        help_text="Base power of the technique. Determines damage and effect strength.",
    )
    control = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Base safety/precision. When intensity exceeds control at runtime, "
            "effects become unpredictable and anima cost can spike."
        ),
    )
    action_category = models.CharField(
        max_length=10,
        choices=ActionCategory.choices,
        default=ActionCategory.PHYSICAL,
        help_text=(
            "Physical/social/mental arena this technique acts in "
            "(drives combat slot + fatigue routing)."
        ),
    )
    archetype_alignment = models.CharField(
        max_length=20,
        choices=RoleArchetype.choices,
        default=RoleArchetype.CROWN,
        help_text=(
            "#2529: which SWORD/SHIELD/CROWN blend axis boosts this technique "
            "(designer-authored; seeded from effect_type.category, override for "
            "edge cases like a self-damage-buff→SWORD)."
        ),
    )
    is_ultimate = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "#4098: an ultimate, a tide-turning power reachable only at Audere. Never "
            "learned as an ordinary technique (no CharacterTechnique row) and castable "
            "only while Audere or Audere Majora holds and it is the pick readied there. "
            "Attach it to its source: a Path Gift Grant, a Gift, a Worshipped Being or a "
            "Companion Archetype. Its archetype_alignment is its reveal category."
        ),
    )
    reach = models.CharField(
        max_length=20,
        choices=TechniqueReach.choices,
        default=TechniqueReach.ANY,
        help_text=(
            "Positional reach: which positions this technique can target "
            "(SAME=melee, ADJACENT=reach, ANY=ranged)."
        ),
    )
    reach_hops = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "When reach=REACH_N, the maximum number of passable edges "
            "BFS may traverse. Ignored for SAME/ADJACENT/ANY."
        ),
    )
    has_perceptible_effect = models.BooleanField(
        default=True,
        db_index=True,
        help_text=(
            "Whether working this technique produces something bystanders can see "
            "happen, independent of whether they can tell who did it (#2734). True "
            "for the overwhelming majority -- almost any condition produces some "
            "visible effect. Set False only for a working that leaves nothing to "
            "perceive at all (a silent binding, a curse laid at a distance): a "
            "concealed cast of one of those is hidden outright from anyone who "
            "fails detection, rather than narrated without attribution."
        ),
    )
    target_type = models.CharField(
        max_length=20,
        choices=ActionTargetType.choices,
        default=ActionTargetType.SINGLE,
        help_text=(
            "Per-technique target cardinality (how many / how selected). "
            "Relationship (self/ally/enemy) is derived from condition target_kinds "
            "+ hostility, not stored here."
        ),
    )
    combo_opening_probing = models.PositiveIntegerField(
        null=True,
        blank=True,
        default=None,
        help_text=(
            "If set, this technique used as a passive grants this much probing to "
            "engaged opponents when it resolves (feeds combo minimum_probing). "
            "None means the technique is not a combo-opening passive."
        ),
    )
    anima_cost = models.PositiveIntegerField(
        help_text="Anima cost to use this technique.",
    )
    strike_to_hit_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How much this technique adds to the hit roll of the Strike it is cast into "
            "(#5026), valued from the to-hit table at the level the technique roll reaches. "
            "Only a weapon technique (a damage profile that uses the equipped weapon) is "
            "cast into a Strike. Blank: it adds nothing to hit. Sizes above Major cannot be "
            "authored."
        ),
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this technique does.",
    )
    hit_narration = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Player-facing line for when this technique lands on a target (#3554). Use "
            "{actor} and {target}; both are required. The machine appends the damage "
            "figure and any wound, knockout or defeat clause after it, so write the blow, "
            "not the ledger: '{actor} hurls a spear of rime at {target}'. Blank falls back "
            "to the standard sentence. Plain register."
        ),
    )
    miss_narration = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Player-facing line for when this technique misses its target (#3554). Use "
            "{actor} and {target}; both are required. Blank falls back to the standard "
            "sentence. Plain register."
        ),
    )
    windup_rounds = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Rounds this technique winds up before it lands (#2705). 0 (default) is "
            "today's resolve-immediately behavior, so every existing technique is "
            "unchanged. > 0 creates a SustainedAction at declaration instead of "
            "resolving the same round; the commitment can be broken by landing hits "
            "before it matures."
        ),
    )
    # === Clash fields (Task 1.5) ===
    clash_capable = models.BooleanField(
        default=False,
        help_text=(
            "When True, this technique can be committed as a clash action. "
            "Drives clash-opportunity detection."
        ),
    )
    clash_resolution_pool = models.ForeignKey(
        "arxii.ConsequencePool",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Resolution consequence pool for clashes opened by this technique "
            "(CLASH or LOCK/Suppress). Null when no clash opens via this technique."
        ),
    )
    clash_per_round_pool = models.ForeignKey(
        "arxii.ConsequencePool",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Per-round incremental-feedback pool for clashes opened by this technique. "
            "Null when no per-round feedback is authored."
        ),
    )
    crit_pool = models.ForeignKey(
        "arxii.ConsequencePool",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="crit_techniques",
        help_text=(
            "Consequences fired when an attack with this technique is a critical success "
            "(#5424). Blank: none."
        ),
    )

    creator = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authored_techniques",
        help_text="Character who created this technique.",
    )
    action_template = models.ForeignKey(
        "arxii.ActionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="techniques",
        help_text="Resolution spec for using this technique outside challenge contexts.",
    )
    skill = models.ForeignKey(
        "arxii.Skill",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="override_techniques",
        limit_choices_to=MAGIC_PICKER_SKILL_CHOICES,
        error_messages=MAGIC_PICKER_SKILL_ERROR_MESSAGES,
        help_text=(
            "Overrides the cast skill for this one technique (#4450). Blank = use the "
            "skill of the style the cast is worked in: the Gift's own style if it sets "
            f"one, else the caster's Path style (#5002). {MAGIC_PICKER_SKILL_HELP}"
        ),
    )
    applied_conditions = models.ManyToManyField(
        _CONDITION_TEMPLATE_MODEL,
        through="arxii.TechniqueAppliedCondition",
        related_name="techniques_applying",
        blank=True,
        help_text="Conditions this technique can apply, with formula-based scaling.",
    )
    properties = models.ManyToManyField(
        "arxii.Property",
        related_name="techniques",
        blank=True,
        help_text="The technique's marks: how it works (e.g. teleport, incorporeal, "
        "shadow), ticked per technique. Its capability grants reach the applications that "
        "need these marks, clashes oppose by them, and reactive trigger filters read them "
        "via the has_property op. Its gift's resonances never count (#5066).",
    )
    target_prerequisites = models.ManyToManyField(
        "arxii.Prerequisite",
        related_name="gated_techniques",
        blank=True,
        help_text="Property-based targeting preconditions a target must satisfy "
        "(ALL must pass) to be a legal target for this technique.",
    )
    target_weather_type = models.ForeignKey(
        "arxii.WeatherType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conjuring_techniques",
        help_text="For SET_ENVIRONMENT battle actions (#1715): which WeatherType this "
        "cast conjures when successfully declared as a battle environmental effect. "
        "Null on every non-environmental technique.",
    )
    travel_anchor_kind = models.ForeignKey(
        "arxii.PortalAnchorKind",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="travel_techniques",
        help_text="Set = this technique is a portal-travel technique through this "
        "anchor medium (#2222).",
    )
    codex_entry = models.ForeignKey(
        "arxii.CodexEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="techniques",
        help_text="Lore entry this technique is bound to, if any.",
    )

    objects = TechniqueManager()

    class NaturalKeyConfig:
        fields = ["gift", "name"]
        dependencies = ["arxii.Gift"]

    class Meta:
        verbose_name = "Technique"
        verbose_name_plural = "Techniques"
        constraints = [
            models.UniqueConstraint(
                fields=["gift", "name"],
                name="unique_technique_gift_name",
            ),
        ]

    def clean(self) -> None:
        """Validate reach_hops for REACH_N and the authored outcome lines (#3554)."""
        from world.magic.narration import validate_outcome_narration  # noqa: PLC0415

        super().clean()
        if self.reach == TechniqueReach.REACH_N and self.reach_hops < 1:
            msg = "reach_hops must be >= 1 when reach is REACH_N."
            raise ValidationError({"reach_hops": msg})
        validate_outcome_narration(self.hit_narration, "hit_narration")
        validate_outcome_narration(self.miss_narration, "miss_narration")
        if is_vow_only_size(self.strike_to_hit_size):
            raise ValidationError({"strike_to_hit_size": VOW_ONLY_SIZE_REFUSAL})
        if self.is_ultimate and self.pk:
            in_pool = (
                self.granted_by_path_gifts.exists()
                or self.granted_by_tradition_gifts.exists()
                or self.grants.exists()
                or self.alternate_self_grants.exists()
            )
            if in_pool or self.character_grants.exists():
                msg = (
                    "An ultimate cannot sit in a starter pool, tradition pool, item/ritual "
                    "TechniqueGrant, alternate-self grant, or be known as an ordinary "
                    "technique. Remove it from those first."
                )
                raise ValidationError({"is_ultimate": msg})

    @PrunedCachedProperty
    def cached_restrictions(self) -> list:
        """Restrictions for this technique. Supports Prefetch(to_attr=)."""
        return list(self.restrictions.all())

    @cached_property
    def cached_variants(self) -> list:
        """Resonance-specialized variants of this technique. Supports Prefetch(to_attr=).

        Read by the shared specialization engine's ``_variant_queryset``
        (via list-comp filter) rather than ``.variants.filter()`` per project
        cached-property rule. To invalidate: ``del instance.cached_variants``.
        """
        return list(self.variants.all())

    @cached_property
    def cached_damage_profiles(self) -> list:
        """Damage profiles for this technique. Supports Prefetch(to_attr=).

        ``damage_type`` is select_related so a display or resolution pass that
        walks it costs no extra query (#2898).

        To invalidate: ``del instance.cached_damage_profiles``.
        """
        return list(self.damage_profiles.select_related("damage_type"))

    @property
    def enchants_strike(self) -> bool:
        """Whether this is a weapon technique, cast into a Strike (#5026): one of its damage
        profiles uses the equipped weapon."""
        return any(profile.uses_equipped_weapon for profile in self.cached_damage_profiles)

    @cached_property
    def cached_capability_grants(self) -> list:
        """Capability grants for this technique. Supports Prefetch(to_attr=).

        ``capability`` is select_related for the same reason as above (#2898).

        To invalidate: ``del instance.cached_capability_grants``.
        """
        return list(self.capability_grants.select_related("capability"))

    @cached_property
    def cached_condition_applications(self) -> list:
        """Applied conditions for this technique. Supports Prefetch(to_attr=).

        ``condition`` is select_related for the same reason as above (#2898).

        To invalidate: ``del instance.cached_condition_applications``.
        """
        return list(self.condition_applications.select_related("condition"))

    @cached_property
    def cached_removed_conditions(self) -> list:
        """Removed conditions (dispel payloads) for this technique. Supports Prefetch.

        ``condition`` is select_related for the same reason as above (#2898).

        To invalidate: ``del instance.cached_removed_conditions``.
        """
        return list(self.removed_conditions.select_related("condition"))

    @cached_property
    def cached_treatments(self) -> list:
        """Treatment payload rows for this technique (#3682). Supports Prefetch(to_attr=).

        The fourth cast payload family, and the one the #2898 summary never read:
        a technique whose only authored effect was a treatment described itself as
        having no effect at all, and ``derive_target_relationship`` fell through to
        SELF — so a heal authored for an ally was rejected at the cast gate.

        ``treatment_template`` and the condition it relieves are select_related
        for the same reason as above.

        To invalidate: ``del instance.cached_treatments``.
        """
        return list(self.treatments.select_related("treatment_template__target_condition"))

    @cached_property
    def cached_morale_effect(self) -> "TechniqueMoraleEffect | None":
        """The technique's morale payload row, or None (#4619).

        Read through the reverse one-to-one, which the payload prefetch fills.

        One row at most (a one-to-one), so this is a single object, not a list.
        A technique whose only authored effect is shaking morale still has an
        effect; the summary and the hostility test read this row.

        To invalidate: ``instance.forget_morale_effect()``, which also clears the
        reverse one-to-one's relation cache.
        """
        # The reverse one-to-one descriptor: the payload prefetch fills its cache.
        try:
            return self.morale_effect
        except ObjectDoesNotExist:
            return None

    def forget_morale_effect(self) -> None:
        """Drop the cached morale row so the next ``cached_morale_effect`` re-reads it.

        The payload prefetch fills the reverse one-to-one's relation cache, which
        Django offers no public call to clear; ``invalidate_technique_payload_caches``
        calls this beside popping the ``cached_*`` names.
        """
        self.__dict__.pop("cached_morale_effect", None)
        self._state.fields_cache.pop("morale_effect", None)

    @cached_property
    def cached_target_prerequisites(self) -> list:
        """Targeting preconditions for this technique. Supports Prefetch(to_attr=).

        To invalidate: ``del instance.cached_target_prerequisites``.
        """
        return list(self.target_prerequisites.all())

    @cached_property
    def cached_function_tags(self) -> list:
        """Fine-grained TechniqueFunction labels for this technique (#2443).

        Supports Prefetch(to_attr=). To invalidate: ``del instance.cached_function_tags``.
        """
        return list(self.function_tags.all())

    def has_property(self, name: str) -> bool:
        """Return True if this technique carries the named Property.

        Reads its ticked marks and its gift substance's property through the one seam the
        capability sources and clashes use (``effect_property_ids_by_technique``).
        """
        from world.magic.services.technique_marks import (  # noqa: PLC0415
            effect_property_ids_by_technique,
        )
        from world.mechanics.models import Property  # noqa: PLC0415

        ids = effect_property_ids_by_technique([self.pk])[self.pk]
        return Property.objects.filter(pk__in=ids, name=name).exists()

    def __str__(self) -> str:
        return f"{self.name} ({self.gift})"

    # Tier thresholds: level ranges for each tier
    TIER_1_MAX = 5
    TIER_2_MAX = 10
    TIER_3_MAX = 15
    TIER_4_MAX = 20

    @property
    def tier(self) -> int:
        """
        Tier derived from level.

        1-5 = T1, 6-10 = T2, 11-15 = T3, 16-20 = T4, 21+ = T5
        """
        if self.level <= self.TIER_1_MAX:
            return 1
        if self.level <= self.TIER_2_MAX:
            return 2
        if self.level <= self.TIER_3_MAX:
            return 3
        if self.level <= self.TIER_4_MAX:
            return 4
        return 5

    @cached_property
    def is_lock_applying(self) -> bool:
        """Return True if this technique applies any ConditionTemplate flagged as a clash-lock.

        Reads ``cached_condition_applications`` (whose ``condition`` is
        select_related) rather than issuing its own ``.filter().exists()``, so
        this shares the one query every other payload reader already paid (#2898).
        Returns False when no lock-flagged condition is found.
        """
        return any(row.condition.is_clash_lock for row in self.cached_condition_applications)

    @cached_property
    def cached_effect_summary(self) -> "TechniqueEffectPayload":
        """What this technique actually does, as the shape every surface shows (#2898).

        Built once per instance from the four payload tables and the two existing
        derivations (``derive_target_relationship`` / ``is_technique_hostile``).
        Because concrete models here are SharedMemoryModels, a technique fetched by
        pk anywhere in the process answers CG, the magic API, the in-scene cast
        list, the character sheet, and telnet from this one build.

        To invalidate after editing payload rows: ``del instance.cached_effect_summary``
        (``invalidate_technique_payload_caches`` does this alongside the payload
        lists it feeds on).
        """
        from world.magic.services.technique_effects import (  # noqa: PLC0415
            summarize_technique_effects,
        )

        return summarize_technique_effects(self)


class TechniqueFunctionTagManager(NaturalKeyManager):
    """Natural-key manager for TechniqueFunctionTag."""


class TechniqueFunctionTag(NaturalKeyMixin, SharedMemoryModel):
    """One fine-grained function label carried by a technique (#2443).

    Content row (lore repo): links a Technique to a TechniqueFunction value.
    A technique may carry several (a damage+weaken cast carries WEAKEN).
    Consumed by per-vow specialties (#2443) and situational perks (#2536).
    """

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="function_tags",
    )
    function = models.CharField(max_length=32, choices=TechniqueFunction.choices)

    objects = TechniqueFunctionTagManager()

    class Meta:
        ordering = ["technique__name", "function"]
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "function"],
                name="unique_function_per_technique",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["technique", "function"]

    def __str__(self) -> str:
        return f"{self.technique.name}: {self.get_function_display()}"


class AbstractCapabilityGrant(SharedMemoryModel):
    """Abstract base holding the shared data columns for capability-grant payload rows.

    Concrete subclasses (TechniqueCapabilityGrant and the forthcoming TechniqueDraftCapabilityGrant)
    each add their own owner FK, prerequisite FK, and any UniqueConstraints.
    """

    capability = models.ForeignKey(
        _CAPABILITY_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="%(class)s_grants",
    )
    base_value = models.IntegerField(
        default=0,
        help_text="Flat Capability contribution.",
    )
    intensity_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        help_text=(
            "Sensitivity of this grant to the caster's power (#2708). 0 (default) is a "
            "flat, rock-steady grant; higher values curve the value harder as power "
            "rises. Inert (no curve at all) until a CapabilityPowerConfig row exists."
        ),
    )

    class Meta:
        abstract = True


class AbstractAppliedCondition(SharedMemoryModel):
    """Abstract base holding the shared data columns for applied-condition payload rows.

    Concrete subclasses add their own owner FK, UniqueConstraints, and compute methods.
    """

    condition = models.ForeignKey(
        _CONDITION_TEMPLATE_MODEL,
        on_delete=models.PROTECT,
        related_name="%(class)s_applied",
    )
    target_kind = models.CharField(
        max_length=16,
        choices=ConditionTargetKind.choices,
        default=ConditionTargetKind.ENEMY,
    )
    minimum_success_level = models.PositiveIntegerField(
        default=1,
        help_text="Minimum success level required to apply this condition.",
    )

    base_severity = models.PositiveIntegerField(
        default=1,
        help_text="Flat base severity applied when the condition triggers.",
    )
    severity_intensity_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(0),
        help_text="Multiplied by effective_power and added to severity.",
    )
    severity_per_extra_sl = models.PositiveIntegerField(
        default=0,
        help_text="Extra severity added per success level above the minimum.",
    )

    base_duration_rounds = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Base duration in rounds. When null, falls back to condition.default_duration_value."
        ),
    )
    duration_intensity_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(0),
        help_text="Multiplied by effective_power and added to duration.",
    )
    duration_per_extra_sl = models.PositiveIntegerField(
        default=0,
        help_text="Extra duration rounds added per success level above the minimum.",
    )

    stack_count = models.PositiveIntegerField(
        default=1,
        help_text="Number of condition stacks applied when triggered.",
    )

    class Meta:
        abstract = True

    def clean(self) -> None:
        """Refuse a condition an item gives its wearer (#5074): one condition has one
        source, and a stack or refresh onto a gear-owned instance would be wiped when
        the item comes off."""
        super().clean()
        if self.condition_id is not None:
            from world.items.models import ItemWornCondition  # noqa: PLC0415

            if ItemWornCondition.objects.filter(condition_id=self.condition_id).exists():
                msg = "An item gives this condition. Choose one that only an effect applies."
                raise ValidationError({"condition": msg})

    def compute_severity(
        self,
        *,
        effective_power: int,
        success_level: int,
    ) -> int:
        """Return the severity to apply at the given power and success level.

        Severity formula:
            base_severity + floor(severity_intensity_multiplier * effective_power)
                + severity_per_extra_sl * max(0, success_level - minimum_success_level)
        """
        return _scale_by_power_and_sl(
            self.base_severity,
            self.severity_intensity_multiplier,
            effective_power,
            self.severity_per_extra_sl,
            success_level,
            self.minimum_success_level,
        )

    def compute_duration_rounds(
        self,
        *,
        effective_power: int,
        success_level: int,
    ) -> int | None:
        """Return the duration in rounds, falling back to condition.default_duration_value.

        Shared by every concrete payload subclass (Technique / TechniqueVariant /
        TechniqueDraft / ThreadPerk) so the apply seam can read the same
        formula off any applied-condition row.
        """
        base = self.base_duration_rounds
        if base is None:
            base = self.condition.default_duration_value
        return _scale_by_power_and_sl(
            base,
            self.duration_intensity_multiplier,
            effective_power,
            self.duration_per_extra_sl,
            success_level,
            self.minimum_success_level,
        )


class AbstractMoraleEffect(SharedMemoryModel):
    """Abstract base for the morale payload: how much enemy morale a cast removes (#4619).

    Concrete subclasses add their own owner FK. The amount scales like damage:
    a base, plus a share of the cast's effective power, plus a step per success
    level above the minimum.
    """

    minimum_success_level = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Minimum success level for the cast to shake morale; extra levels count from here."
        ),
    )
    base_morale = models.PositiveIntegerField(
        default=0,
        help_text="Morale removed from each shaken opponent before any scaling.",
    )
    morale_intensity_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(0),
        help_text="Morale added per point of the cast's effective power (rounded down).",
    )
    morale_per_extra_sl = models.PositiveIntegerField(
        default=0,
        help_text="Morale added for each success level above the minimum.",
    )

    @property
    def removes_morale(self) -> bool:
        """False for a row whose base, power multiplier and per-level step are all zero."""
        return bool(
            self.base_morale or self.morale_intensity_multiplier or self.morale_per_extra_sl
        )

    def compute_morale(self, *, effective_power: int, success_level: int) -> int:
        """Morale removed from one opponent by a cast at this power and success level."""
        return _scale_by_power_and_sl(
            self.base_morale,
            self.morale_intensity_multiplier,
            effective_power,
            self.morale_per_extra_sl,
            success_level,
            self.minimum_success_level,
        )

    class Meta:
        abstract = True


class AbstractDamageProfile(SharedMemoryModel):
    """Abstract base holding the shared data columns for damage-profile payload rows.

    Concrete subclasses add their own owner FK, UniqueConstraints, and compute methods.
    """

    damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="%(class)s_damage_profiles",
        help_text="Damage type for resistance lookup. Null = untyped damage.",
    )
    minimum_success_level = models.PositiveIntegerField(default=1)

    damage_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big this damage is, as a share of a level at the technique's level (#5424). "
            "Blank deals no damage of its own: a row with no size and no equipped weapon "
            "deals nothing."
        ),
    )
    ignores_soak = models.BooleanField(
        default=False,
        help_text=(
            "Toughness takes nothing off this profile's hits: the share of the damage it "
            "would have mitigated is not taken off (#5424)."
        ),
    )
    resistance_shift = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Points this profile's hit takes off the target's resistance to its damage type, "
            "counted as a share of a level of toughness at the target's level (#5424). "
            "Every hit counts, untyped ones as Physical."
        ),
    )
    bypasses_wards = models.BooleanField(
        default=False,
        help_text=(
            "This profile's damage skips the target's barrier pool and meets its toughness "
            "(#5424). A barrier never stops a technique's conditions: they land the same "
            "either way."
        ),
    )
    uses_equipped_weapon = models.BooleanField(
        default=False,
        help_text=(
            "When True, this is a weapon technique, cast into a Strike (#5026). The "
            "weapon's damage is dealt as the weapon's own type; this profile's damage is "
            "dealt as its own type, each meeting the target's resistance to that type. "
            "Blank damage type: the profile's damage joins the weapon's."
        ),
    )
    execute_missing_health_multiplier = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal(0),
        help_text=(
            "Smooth execute ramp (#2643): the resolving hit's damage is scaled by "
            "1 + this * missing_health_fraction, computed off the target's PRE-hit "
            "health (never recursive). Default 0 is a no-op — most techniques don't "
            "execute; Strike-family techniques opt in via authored data. Applied at "
            "both damage seams (world.combat.services.apply_damage_to_opponent / "
            "apply_damage_to_participant)."
        ),
    )

    @property
    def deals_damage(self) -> bool:
        """Whether the row is authored to deal damage: it has a size or uses the weapon.

        A row with neither is an empty row and deals nothing (#5424).
        """
        return self.damage_size is not None or self.uses_equipped_weapon

    @property
    def size_tenths(self) -> int:
        """The row's size in tenths of a level (0 with no size): Large is 5, Full is 10.

        The unit the technique builder prices a damage row in and the clash scaffold reads
        an attack's strength in, so neither needs a flat damage number (#5424).
        """
        return (self.damage_size or 0) // 10

    @property
    def damage_size_label(self) -> str:
        """The size this row deals, in words: its size, ``weapon`` or ``no damage``."""
        if self.damage_size is not None:
            return self.get_damage_size_display()
        return "weapon" if self.uses_equipped_weapon else "no damage"

    class Meta:
        abstract = True


class TechniqueCapabilityGrant(NaturalKeyMixin, AbstractCapabilityGrant):
    """
    A Capability a cast of a Technique gives, with value derived from power.

    What one cast can do (#5503, ADR-5503): knowing the technique gives none of it.
    An action the grant opens (a challenge approach, a movement use, a mission
    option) casts the technique, and the cast's power sets the value.

    See ``calculate_value()`` for the exact formula (ADR-0169): a geometric curve
    driven by the caster's real power when a ``CapabilityPowerConfig`` row exists,
    falling back to the pre-#2708 additive shape (``base_value +
    intensity_multiplier * power``) when it doesn't.

    A single Technique typically grants 2-4 Capabilities.
    """

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="capability_grants",
    )
    prerequisite = models.ForeignKey(
        "arxii.Prerequisite",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="technique_grants",
        help_text="Source-specific prerequisite, checked in addition to Capability-level ones.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique", "capability"]
        dependencies = [_TECHNIQUE_MODEL, _CAPABILITY_TYPE_MODEL]

    class Meta:
        # Authoring order. These rows are read back into the player-facing effect
        # sentence, so an unordered queryset lets the same technique read
        # differently between two requests. Ordering by pk keeps the sentence in
        # the order staff attached the rows.
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "capability"],
                name="technique_capability_grant_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.technique.name} grants {self.capability.name}"

    def calculate_value(
        self,
        *,
        effective_power: int | None = None,
        config: "CapabilityPowerConfig | None" = _CONFIG_UNSET,  # type: ignore[assignment]
    ) -> int:
        """Calculate the effective capability value, in check points.

        With a CapabilityPowerConfig row (#2708, #5350), ``base_value`` is read as a level on
        the check curve, power adds ``intensity_multiplier * power / power_per_level`` levels
        to it, and the result is read back as points:

            value_at_level(level_of(base_value) + intensity_multiplier * power / power_per_level)

        ``intensity_multiplier`` is the grant's **sensitivity** — how responsive this
        capability is to the caster's power. 0 (the authored default) means a flat,
        rock-steady grant; higher values curve harder. The pre-#2708 additive shape
        (``base + multiplier * power``) is RETIRED, not merely bypassed — see the ADR.

        Without a config row the curve is disabled and the additive shape is returned
        unchanged, so this lands inert and is turned on by tuning.

        ``effective_power``: when provided, used as the aggregate. When None, falls back
        to ``self.technique.intensity`` — the oracles supply the real figure.

        ``config``: pass an already-fetched ``CapabilityPowerConfig`` (or ``None`` when
        the caller has already established no row exists) so a sweep over many grants
        issues one config query total, not one per grant (#2708 Task 5 review — this
        helper was placed inside both oracles' per-grant loops, and its own single-fetch
        default previously meant a real row was fetched TWICE per grant: once here for the
        inert check, once more inside ``grant_points_from_power``). Omit the argument
        entirely to self-fetch — the single-call convenience path callers used before this
        param existed.
        """
        from world.magic.services.capability_curve import (  # noqa: PLC0415
            get_capability_power_config,
            grant_points_from_power,
        )

        power = effective_power if effective_power is not None else self.technique.intensity
        if config is _CONFIG_UNSET:
            config = get_capability_power_config()
        if config is None:
            return int(self.base_value + (self.intensity_multiplier * Decimal(power)))
        return grant_points_from_power(
            self.base_value,
            power=power,
            sensitivity=self.intensity_multiplier,
            config=config,
        )


class TechniqueCapabilityRequirement(NaturalKeyMixin, SharedMemoryModel):
    """A capability a character must possess (at >= minimum_value) to perform
    this Technique. Evaluated against get_effective_capability_value. Example:
    a two-handed strike requires limb_use >= 2; nearly all techniques require
    awareness >= 1.
    """

    technique = models.ForeignKey(
        _TECHNIQUE_MODEL,
        on_delete=models.CASCADE,
        related_name="capability_requirements",
    )
    capability = models.ForeignKey(
        _CAPABILITY_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="technique_requirements",
    )
    minimum_value = models.PositiveIntegerField(
        default=1,
        help_text="Minimum effective capability value required. 1 = presence.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique", "capability"]
        dependencies = [_TECHNIQUE_MODEL, _CAPABILITY_TYPE_MODEL]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "capability"],
                name="technique_capability_requirement_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.technique.name} requires {self.capability.name} >= {self.minimum_value}"


class StyleCapabilityRequirement(NaturalKeyMixin, SharedMemoryModel):
    """A capability the *caster* must possess to work magic in this style (#2700).

    The caster-scoped sibling of ``TechniqueCapabilityRequirement``: that model asks
    "what does this technique demand of anyone who performs it," this one asks "what
    does this style demand of whoever casts in it." Style comes from the caster's
    ``Path`` (``classes.Path.style``), so the two sets answer different questions and
    cannot be collapsed — "Incantation requires speech" must bind a Path of Tomes
    caster and leave a Path of Whispers caster casting the same technique unaffected.

    Both sets are evaluated by ``technique_performable`` against the same
    ``get_effective_capability_value`` oracle, so this is one gate reading two
    requirement sources, not a second gate.
    """

    style = models.ForeignKey(
        TechniqueStyle,
        on_delete=models.CASCADE,
        related_name="capability_requirements",
    )
    capability = models.ForeignKey(
        _CAPABILITY_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="style_requirements",
    )
    minimum_value = models.PositiveIntegerField(
        default=1,
        help_text="Minimum effective capability value required. 1 = presence.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["style", "capability"]
        dependencies = ["arxii.TechniqueStyle", _CAPABILITY_TYPE_MODEL]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["style", "capability"],
                name="style_capability_requirement_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.style.name} requires {self.capability.name} >= {self.minimum_value}"


class CharacterTechnique(PopsParentRowsMixin, SharedMemoryModel):
    """
    Links a character to a Technique they know.

    Characters learn techniques under Gifts they know.
    Techniques can be taught individually.
    """

    # The sheet's ``cached_techniques`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("character", "cached_techniques")]

    character = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="character_techniques",
        help_text="The character who knows this technique.",
    )
    technique = models.ForeignKey(
        Technique,
        on_delete=models.PROTECT,
        related_name="character_grants",
        help_text="The technique known.",
    )
    acquired_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When this technique was acquired.",
    )
    origin = models.CharField(
        max_length=30,
        choices=AcquisitionOrigin.choices,
        default=AcquisitionOrigin.CHARACTER_CREATION,
        help_text="How this technique was acquired (#3055). Default covers pre-existing rows "
        "minted before this field existed, which were overwhelmingly CG catalog picks; every "
        "creation site now sets this explicitly.",
    )
    source = models.ForeignKey(
        "arxii.ModifierSource",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="granted_techniques",
        help_text=(
            "If set, this technique is GRANTED by a modifier source (e.g. an active "
            "alternate self's ability-suite) and is deleted when that source's rows are "
            "cleaned up. Null = permanently learned."
        ),
    )
    role_source = models.ForeignKey(
        "arxii.CharacterCovenantRole",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="granted_techniques",
        help_text=(
            "#2022: If set, this technique was auto-granted by an engaged covenant "
            "role's granted_gifts. Auto-revoked when the role disengages (the #2051 "
            "vow-dim path). Null = permanently learned or granted by another source."
        ),
    )
    custom_name = models.CharField(
        max_length=CUSTOM_TECHNIQUE_NAME_MAX_LENGTH,
        blank=True,
        help_text="The player's own name for this technique (#4099). Display only, never "
        "a lookup key; blank = the catalog name.",
    )
    custom_description = models.TextField(
        blank=True,
        help_text="The player's own look and feel for this technique (#4099). Blank = the "
        "catalog description.",
    )
    price = models.ForeignKey(
        "arxii.Restriction",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="paying_holds",
        limit_choices_to={"kind": RestrictionKind.PRICE},
        help_text="The price this character pays to cast it (#4099); its power bonus "
        "enters every cast.",
    )
    early_form = models.ForeignKey(
        "arxii.TechniqueVariant",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="early_holds",
        help_text="A specialized form bought in creation before the gift thread reaches "
        "its level (#4099). Applies at its own resonance only.",
    )

    default_dodge = models.BooleanField(
        default=False,
        help_text=(
            "Her saved default: this technique answers her automatic dodges in a fight "
            "unless her dodge plan picks another (#5066). At most one per character."
        ),
    )

    class Meta:
        unique_together = ["character", "technique"]
        verbose_name = "Character Technique"
        verbose_name_plural = "Character Techniques"
        constraints = [
            models.UniqueConstraint(
                fields=["character"],
                condition=models.Q(default_dodge=True),
                name="character_technique_one_default_dodge",
            ),
            # Computed (not literal) dash characters: the identifier-dashes linter flags
            # a literal em/en-dash in a `*name*` kwarg as a likely typo, but this
            # constraint's whole job is detecting that exact character, not naming
            # anything (#4099).
            models.CheckConstraint(
                check=~models.Q(custom_name__contains=chr(0x2014))
                & ~models.Q(custom_name__contains=chr(0x2013)),
                name="character_technique_custom_name_no_dash",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.technique} on {self.character}"

    def clean(self) -> None:
        # `technique` is a required FK; without `technique_id` set, nothing below
        # can be checked against it. An admin partial-clean pass can reach here
        # with `technique` already excluded from `clean_fields()` (it was flagged
        # required-but-blank there), so returning early avoids crashing on
        # `self.technique`'s `RelatedObjectDoesNotExist` instead of just leaving
        # that one clean field-required error to surface (#4099 final fix).
        if self.technique_id is None:
            return
        errors: dict[str, str] = {}
        if self.price_id is not None:
            if self.price.kind != RestrictionKind.PRICE:
                errors["price"] = "Only a PRICE restriction can be a price."
            else:
                # Queries freshly rather than `cached_allowed_effect_types` (#4099 Task 2
                # review): that accessor is a plain `cached_property` on the
                # idmapper-shared `Restriction`, so once read it stays stale for the life
                # of the process even after staff edit the allowed effect types.
                allowed = self.price.allowed_effect_types
                if (
                    allowed.exists()
                    and not allowed.filter(pk=self.technique.effect_type_id).exists()
                ):
                    errors["price"] = "This price doesn't allow this technique's effect type."
        if self.early_form_id is not None:
            if self.early_form.parent_technique_id != self.technique_id:
                errors["early_form"] = "The early form must be a form of this technique."
            elif self.early_form.unlock_thread_level > CREATION_PERSONALIZATION_MAX_LEVEL:
                errors["early_form"] = (
                    "An early form can't be granted above creation's level "
                    f"{CREATION_PERSONALIZATION_MAX_LEVEL} ceiling."
                )
        if errors:
            raise ValidationError(errors)

    @property
    def display_name(self) -> str:
        """What the owner calls this technique: their own name, else the catalog's."""
        return self.custom_name or self.technique.name


class TechniqueOutcomeModifier(NaturalKeyMixin, SharedMemoryModel):
    """Maps technique check outcome tiers to signed modifiers for the Soulfray resilience check.

    When a character uses a technique while in Soulfray, the technique's check outcome
    modifies the subsequent resilience check. Botching penalizes; critting helps.
    """

    outcome = models.OneToOneField(
        "arxii.CheckOutcome",
        on_delete=models.CASCADE,
        related_name="technique_warp_modifier",
        help_text="The technique check outcome tier.",
    )
    modifier_value = models.IntegerField(
        help_text="Signed modifier applied to the Soulfray resilience check. Negative = penalty.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["outcome"]
        dependencies = ["arxii.CheckOutcome"]

    class Meta:
        verbose_name = "Technique Outcome Modifier"
        verbose_name_plural = "Technique Outcome Modifiers"

    def __str__(self) -> str:
        sign = "+" if self.modifier_value >= 0 else ""
        return f"{self.outcome}: {sign}{self.modifier_value} to resilience"


def _scale_by_power_and_sl(  # noqa: PLR0913
    base: int,
    multiplier: Decimal,
    effective_power: int,
    per_extra_sl: int,
    success_level: int,
    minimum_success_level: int,
) -> int:
    """Shared scaling formula: base + floor(multiplier * power) + per_sl * max(0, sl - min_sl)."""
    power_contribution = int(multiplier * effective_power)
    sl_above = max(0, success_level - minimum_success_level)
    return base + power_contribution + per_extra_sl * sl_above


class TechniqueAppliedCondition(NaturalKeyMixin, AbstractAppliedCondition):
    """Authored row binding a Technique to a ConditionTemplate with formula-based
    severity / duration scaling. One Technique may have many of these.

    Severity formula:
        base_severity + floor(severity_intensity_multiplier * effective_power)
            + severity_per_extra_sl * max(0, success_level - minimum_success_level)

    Duration formula (falls back to condition.default_duration_value when base_duration_rounds
    is None):
        base + floor(duration_intensity_multiplier * effective_power)
            + duration_per_extra_sl * max(0, success_level - minimum_success_level)
    """

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="condition_applications",
    )
    modifier_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big this buff or debuff is for the level its cast resolves to (#4594). "
            "A technique that only buffs is Large; one that also does something else is "
            "Minor or Moderate; narrow use is one step higher, up to Major. Blank "
            "lets the condition's severity say how big it is (#6100). Sizes above Major are "
            "reached only through a vow and cannot be authored here."
        ),
    )
    narrow_use = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "The buff only applies in narrow circumstances or to a niche effect, which "
            "pays for one size step more than the technique's focus allows (#4594)."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique", "condition", "target_kind"]
        dependencies = [_TECHNIQUE_MODEL, _CONDITION_TEMPLATE_MODEL]

    class Meta:
        # Authoring order — see TechniqueCapabilityGrant.Meta.
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "condition", "target_kind"],
                name="unique_applied_condition_per_technique",
            ),
        ]
        verbose_name = "Technique Applied Condition"
        verbose_name_plural = "Technique Applied Conditions"

    def __str__(self) -> str:
        return f"{self.technique.name} → {self.condition.name} ({self.target_kind})"

    def clean(self) -> None:
        """Refuse a size above Major, and a Fortified condition.

        Only a vow's size step reaches a size above Major (#4551 section 5.3). Fortified is earned
        one level at a time, so no technique grants it (#3771).
        """
        super().clean()
        from world.magic.models.resonance_environment import (  # noqa: PLC0415
            AffinityInteraction,
        )

        if (
            self.condition_id is not None
            and AffinityInteraction.objects.filter(
                fortified_condition_id=self.condition_id
            ).exists()
        ):
            raise ValidationError({"condition": "A technique cannot grant a Fortified condition."})
        if is_vow_only_size(self.modifier_size):
            raise ValidationError({"modifier_size": VOW_ONLY_SIZE_REFUSAL})


def validate_inert_removal_knobs(row: AbstractAppliedCondition) -> None:
    """Refuse a removal row whose inert apply-only knobs are off their defaults.

    Shared by ``TechniqueRemovedCondition`` and ``VowAddedEffectRemovedCondition``:
    a removal row deletes (or decrements) a condition instance, so severity,
    duration and stack count mean nothing on it. Raises
    ``ValidationError({field: message})`` for the first knob off its default.
    """
    # Defined as (field, expected, message) tuples so the check stays a single
    # loop instead of seven near-identical blocks.
    inert_defaults: list[tuple[str, object, str]] = [
        ("base_severity", 1, "Severity is inert for a removal row; leave at default 1."),
        ("severity_intensity_multiplier", Decimal(0), _INERT_FOR_REMOVAL_ROW),
        ("severity_per_extra_sl", 0, _INERT_FOR_REMOVAL_ROW),
        ("base_duration_rounds", None, "Duration is inert for a removal row; leave null."),
        ("duration_intensity_multiplier", Decimal(0), _INERT_FOR_REMOVAL_ROW),
        ("duration_per_extra_sl", 0, _INERT_FOR_REMOVAL_ROW),
        ("stack_count", 1, "Stack count is inert for a removal row; leave at default 1."),
    ]
    for field_name, expected, message in inert_defaults:
        if getattr(row, field_name) != expected:
            raise ValidationError({field_name: message})


class TechniqueRemovedCondition(NaturalKeyMixin, AbstractAppliedCondition):
    """Authored row binding a Technique to a ConditionTemplate it *removes* on cast.

    Mirrors ``TechniqueAppliedCondition`` but for dispel/cleanse: when the technique
    is cast, each row strips the named condition from the resolved target. The
    severity / duration / stack-count knobs inherited from ``AbstractAppliedCondition``
    are inert for removal — ``clean()`` enforces they stay at defaults. The one
    removal-specific field is ``remove_all_stacks`` (forwarded to
    ``remove_condition(remove_all_stacks=...)``).

    A condition whose template has ``can_be_dispelled=False`` is a no-op (hard gate).
    When ``cure_check_type`` is set on the condition template, an opposed
    ``perform_check`` is rolled before removal (#1585).
    """

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="removed_conditions",
    )
    remove_all_stacks = models.BooleanField(
        default=True,
        help_text=(
            "If True, all stacks of the condition are removed. If False, only one "
            "stack is decremented (the condition persists with stacks - 1)."
        ),
    )
    cure_power_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal(0),
        help_text=(
            "Multiplied by the cast's power and added to the opposed "
            "cure check (0 = power has no effect on the roll, today's behavior)."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique", "condition", "target_kind"]
        dependencies = [_TECHNIQUE_MODEL, _CONDITION_TEMPLATE_MODEL]

    class Meta:
        # Authoring order — see TechniqueCapabilityGrant.Meta.
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "condition", "target_kind"],
                name="unique_removed_condition_per_technique",
            ),
        ]
        verbose_name = "Technique Removed Condition"
        verbose_name_plural = "Technique Removed Conditions"

    def __str__(self) -> str:
        return f"{self.technique.name} → removes {self.condition.name} ({self.target_kind})"

    def clean(self) -> None:
        """Enforce that inert apply-only knobs stay at their defaults.

        Severity, duration, and stack_count are meaningless for removal - a removal
        row deletes (or decrements) a condition instance; it does not apply one.
        Keeping these at defaults prevents authored-but-inert data from misleading
        the budget pricer or future readers.
        """
        super().clean()
        validate_inert_removal_knobs(self)


#: Help text shared by every treatment payload row that carries a mend fraction (#4600).
MEND_CAP_FRACTION_HELP = (
    "How far this treatment may heal a wound, as a share of the damage the wound did "
    "(0.40 heals at most 40%). Healing on one wound never passes the highest share any "
    f"healer used on it. At most {NEVER_TO_FULL_FRACTION}, the ceiling no healing passes."
)

#: The database half of the mend-fraction rule: above 0 and below full (#4600).
MEND_CAP_FRACTION_IN_RANGE = Q(mend_cap_fraction__gt=0) & Q(mend_cap_fraction__lt=1)


#: The field half of the mend-fraction rule (#4600): at least 0.01 and at most the
#: never-to-full ceiling, so an admin form names the field and the limit in plain words.
MEND_CAP_FRACTION_VALIDATORS = [
    MinValueValidator(Decimal("0.01")),
    MaxValueValidator(NEVER_TO_FULL_FRACTION),
]


class TechniqueTreatment(NaturalKeyMixin, SharedMemoryModel):
    """Authored row binding a Technique to a TreatmentTemplate it performs on cast.

    When the technique is cast, each row whose minimum_success_level is met
    attempts to perform the linked TreatmentTemplate on each resolved target
    that carries the treatment's target condition. The treatment runs its own
    internal check roll and enforces all bounded-mend gates (per-healer-once,
    the row's own mend fraction, costs, TreatmentAttempt record) via
    perform_treatment.

    ``mend_cap_fraction`` (#4600) is how far this technique may heal a wound, as
    a share of the damage the wound did. It lives here, not on the
    TreatmentTemplate: the template is a shared, named recipe that mundane first
    aid uses too, so a fraction there would need a new template per fraction.

    The engagement gate is skipped for technique-cast treatments (magical
    treatment works in combat); the scene gate still applies.
    """

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="treatments",
    )
    treatment_template = models.ForeignKey(
        "arxii.TreatmentTemplate",
        on_delete=models.PROTECT,
        related_name="technique_payloads",
    )
    target_kind = models.CharField(
        max_length=16,
        choices=ConditionTargetKind.choices,
        default=ConditionTargetKind.ALLY,
    )
    minimum_success_level = models.PositiveIntegerField(
        default=1,
        help_text="Minimum success level required to perform this treatment.",
    )
    mend_cap_fraction = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        default=NEVER_TO_FULL_FRACTION,
        validators=MEND_CAP_FRACTION_VALIDATORS,
        help_text=MEND_CAP_FRACTION_HELP,
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique", "treatment_template"]
        dependencies = [_TECHNIQUE_MODEL, "arxii.TreatmentTemplate"]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "treatment_template"],
                name="unique_treatment_per_technique",
            ),
            models.CheckConstraint(
                condition=MEND_CAP_FRACTION_IN_RANGE,
                name="technique_treatment_mend_cap_fraction_in_range",
            ),
        ]
        verbose_name = "Technique Treatment"
        verbose_name_plural = "Technique Treatments"

    def __str__(self) -> str:
        return f"{self.technique.name} → treats {self.treatment_template.name} ({self.target_kind})"


class TechniqueDamageProfile(NaturalKeyMixin, AbstractDamageProfile):
    """One damage component a technique deals when used in combat.

    A technique can have multiple rows for multi-component damage
    (e.g., a slashing fire sword: one slashing row + one fire row).
    Each row scales independently and applies as a separate damage
    event on the target.
    """

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="damage_profiles",
    )
    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique", "damage_type"]
        dependencies = [_TECHNIQUE_MODEL, "arxii.DamageType"]

    class Meta:
        # Authoring order — see TechniqueCapabilityGrant.Meta. The damage clause
        # sorts its type names itself, but the rows also feed combat resolution,
        # so a stable read order is worth having here too.
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "damage_type"],
                condition=Q(damage_type__isnull=False),
                name="unique_damage_profile_per_technique_per_type",
            ),
            models.UniqueConstraint(
                fields=["technique"],
                condition=Q(damage_type__isnull=True),
                name="unique_untyped_damage_profile_per_technique",
            ),
        ]

    def __str__(self) -> str:
        type_str = self.damage_type.name if self.damage_type else "untyped"
        return f"{self.technique.name} → {self.damage_size_label} {type_str}"


class TechniqueMoraleEffect(NaturalKeyMixin, AbstractMoraleEffect):
    """The morale a technique removes from the enemies it hits (#4619).

    At most one row per technique. Combat reads it after the cast's roll and
    removes ``compute_morale`` from each enemy opponent the cast reaches.
    """

    technique = models.OneToOneField(
        Technique,
        on_delete=models.CASCADE,
        related_name="morale_effect",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["technique"]
        dependencies = [_TECHNIQUE_MODEL]

    class Meta:
        verbose_name = "Technique Morale Effect"
        verbose_name_plural = "Technique Morale Effects"

    def clean(self) -> None:
        super().clean()
        if not self.removes_morale:
            msg = (
                "This row removes no morale. Set a base amount, a power multiplier "
                "or an amount per extra success level."
            )
            raise ValidationError(msg)

    def __str__(self) -> str:
        return f"{self.technique.name} -> shakes {self.base_morale} morale"
