"""
Mechanics System Models

Game engine mechanics for the modifier system, roll resolution, and other
mechanical calculations. This app provides the core infrastructure for
how modifiers from various sources (distinctions, magic, equipment, conditions)
are collected, stacked, and applied to checks and other game mechanics.
"""

from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property

from core.kept_text import KeptTextVersion, keep_replaced_texts
from core.managers import ArxSharedMemoryManager, ArxSharedMemoryQuerySet
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from core.testing import register_test_cache_flusher
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from evennia_extensions.mixins import RelatedCacheClearingMixin

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.checks.services import DifficultyTables
    from world.mechanics.types import PrerequisiteEvaluation
    from world.traits.models import Trait
from world.areas.positioning.constants import CreatureTraversal
from world.checks.constants import ModifierSize
from world.contributors.models import CreditedContent
from world.magic.constants import TechniqueFunction
from world.mechanics.constants import (
    BOTCH_IMMUNITY_CATEGORY_NAME,
    CONDITION_PERCENT_CATEGORY_NAMES,
    EFFECT_KIND_LANE,
    FAVOR_CATEGORY_NAMES,
    MANEUVER_EFFECT_CATEGORY_NAME,
    MANEUVER_EFFECT_KIND,
    SOURCE_TYPE_ACHIEVEMENT_REWARD,
    SOURCE_TYPE_DISTINCTION,
    SOURCE_TYPE_FEATURE,
    SOURCE_TYPE_FORM,
    SOURCE_TYPE_RESIDENCE_COMFORT,
    SOURCE_TYPE_UNKNOWN,
    TECHNIQUE_SCOPE_KINDS,
    ChallengeType,
    DiscoveryType,
    EffectKind,
    ManeuverEffectKey,
    PropertyHolder,
    ResolutionType,
    TargetTextField,
    WayOfPerceiving,
)
from world.scenes.action_constants import (
    DIFFICULTY_BAND_SHIFT_TENTHS,
)

_DAMAGE_TYPE_MODEL_PATH = "arxii.DamageType"
_CONSEQUENCE_POOL_MODEL = "arxii.ConsequencePool"
_CHALLENGE_TEMPLATE_MODEL = "arxii.ChallengeTemplate"
OBJECTDB_MODEL = "objects.ObjectDB"

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
TRAIT_MODEL = "arxii.Trait"
CAPABILITY_TYPE_MODEL = "arxii.CapabilityType"
CHECK_TYPE_MODEL = "arxii.CheckType"
CHECK_CATEGORY_MODEL = "arxii.CheckCategory"
ASPECT_MODEL = "arxii.Aspect"
CONSEQUENCE_MODEL = "arxii.Consequence"


class ModifierCategoryManager(NaturalKeyManager):
    """Manager for ModifierCategory with natural key support."""


class ModifierCategory(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Categories for organizing modifier targets.

    Examples: stat, magic, affinity, resonance, goal_points, roll
    These are broad groupings that help organize the unified modifier target registry.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Category name (e.g., 'stat', 'magic', 'affinity')",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this category represents",
    )
    display_order = models.PositiveIntegerField(
        default=0,
        help_text="Order for display purposes (lower values appear first)",
    )

    objects = ModifierCategoryManager()

    class Meta:
        verbose_name_plural = "Modifier categories"
        ordering = ["display_order", "name"]

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self):
        return self.name


class ModifierTargetManager(NaturalKeyManager):
    """Manager for ModifierTarget with natural key support, plus cached_all() (#1846)."""


class ModifierTarget(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Unified registry of all things that can be modified.

    This replaces the separate Affinity, Resonance, and GoalDomain models
    with a single unified system. Each modifier target belongs to a category
    and can be referenced by the modifier system.
    """

    name = models.CharField(
        max_length=100,
        help_text="Modifier target name",
    )
    category = models.ForeignKey(
        ModifierCategory,
        on_delete=models.CASCADE,
        related_name="targets",
        help_text="Category this modifier target belongs to",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this modifier target represents",
    )
    player_words = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text=(
            "The words a player reads for this target on a card and on a sheet. Blank "
            "reads as the words in code."
        ),
    )
    display_order = models.PositiveIntegerField(
        default=0,
        help_text="Order for display purposes within category (lower values appear first)",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this modifier target is currently active in the game",
    )
    spent_at_creation = models.BooleanField(
        default=False,
        help_text=(
            "A bonus on this target is used up inside character creation (technique picks, "
            "the training pool, the statistics budget), so the sheet's Bonuses band leaves it "
            "out (#5206)."
        ),
    )
    is_styleable = models.BooleanField(
        default=False,
        help_text=(
            "Crafters may work this axis into a piece as an Accent at craft "
            "time (#2878) — e.g. allure, menace. Data designation, never an "
            "enum: adding a styleable axis is a row flip, not a migration."
        ),
    )
    styleable_adjective = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text=(
            "Adjective form used in item display grammar (#2878): menace → "
            "'menacing', allure → 'alluring' ('a quite menacing breastplate'). "
            "Blank falls back to the target name."
        ),
    )
    # F12 (#4090): the help_text below is stale — this FK is also populated for the
    # LANGUAGE category (comprehension traits), not only "stat category". Left as a
    # code comment instead of a help_text edit because any help_text change here
    # generates an AlterField migration (verified via `makemigrations --dry-run`);
    # fix the wording for real the next time this field's migration churns anyway.
    target_trait = models.ForeignKey(
        TRAIT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_targets",
        help_text="The trait this target modifies. Populated for stat category; "
        "null for categories whose target systems aren't built yet. "
        "See TECH_DEBT.md for tracking.",
    )
    target_affinity = models.OneToOneField(
        "arxii.Affinity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_target",
        help_text="The affinity this target represents (affinity category only).",
    )
    target_resonance = models.OneToOneField(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_target",
        help_text="The resonance this target represents (resonance category only).",
    )
    target_capability = models.OneToOneField(
        CAPABILITY_TYPE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_target",
        help_text="The capability this target represents (capability category only).",
    )
    target_check_type = models.OneToOneField(
        CHECK_TYPE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_target",
        help_text="The check type this target represents (check category only).",
    )
    # #4827: a distinction's +N on an Aspect is a modifier on every check that weights
    # that Aspect, scaled by the check's aspect weight (the modifier seam's ASPECT block).
    # An FK, not a name match, so a renamed Aspect keeps its lever (#3676's lesson).
    target_aspect = models.OneToOneField(
        ASPECT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_target",
        help_text="The Aspect this target represents (aspect category only).",
    )
    target_damage_type = models.OneToOneField(
        _DAMAGE_TYPE_MODEL_PATH,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="modifier_target",
        help_text="The damage type this target represents (resistance category only).",
    )
    target_being = models.ForeignKey(
        "arxii.WorshippedBeing",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="modifier_targets",
        help_text=(
            "The being this favor target belongs to (favor_invocation and favor_earning "
            "categories only, #4333). Null in those categories means any being. A plain "
            "FK, not one-to-one: a being has one target in each favor category. CASCADE, "
            "not SET_NULL: clearing it would widen a being's target to every being."
        ),
    )
    targets_patron = models.BooleanField(
        default=False,
        verbose_name="Your patron",
        help_text=(
            "Favor categories only (#4341): this target means the character's own patron, "
            "and reaches her only while she is that being's Chosen. Never names a being; "
            "one per favor category."
        ),
    )
    # CASCADE, not SET_NULL, on scope_maneuver_effect: clearing it would widen the
    # target to every effect. Maneuver effect category only (#4783); set this or the
    # kind, not both (modifier_target_one_scope).
    scope_maneuver_effect = models.ForeignKey(
        "arxii.ManeuverEffect",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="modifier_targets",
        verbose_name="Scope - one effect",
        help_text="This effect only.",
    )
    scope_effect_kind = models.CharField(
        max_length=32,
        choices=EffectKind.choices,
        blank=True,
        default="",
        verbose_name="Scope - kind of effect",
        help_text=(
            "This kind of effect on every maneuver; damage and the two condition kinds also "
            "reach techniques. Set this or the effect above, not both."
        ),
    )
    # #4822: the technique-side scopes narrow a kind of effect to one technique, one gift,
    # one technique function, one damage type or one resonance. They combine (all that are
    # set must hold) and they need the kind (modifier_target_technique_scope_needs_kind).
    # CASCADE on each FK: clearing one would widen the target to every technique.
    scope_technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="effect_modifier_targets",
        verbose_name="Scope - technique",
        help_text="This technique only.",
    )
    scope_gift = models.ForeignKey(
        "arxii.Gift",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="effect_modifier_targets",
        verbose_name="Scope - gift",
        help_text="Techniques of this gift and of its child gifts.",
    )
    scope_technique_function = models.CharField(
        max_length=32,
        choices=TechniqueFunction.choices,
        blank=True,
        default="",
        verbose_name="Scope - technique function",
        help_text="Every technique that carries this function.",
    )
    scope_damage_type = models.ForeignKey(
        _DAMAGE_TYPE_MODEL_PATH,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="effect_modifier_targets",
        verbose_name="Scope - damage type",
        help_text="Damage of this type only (damage effects only).",
    )
    scope_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="effect_modifier_targets",
        verbose_name="Scope - resonance",
        help_text="Techniques whose gift manifests as this resonance for the caster.",
    )
    # #4823: the opponent-side scopes narrow the same kinds of effect by who the effect
    # lands on: the opponent's property or the condition the opponent is under. They
    # are narrowing scopes with the technique scopes' rules (combine, need a kind, never
    # ride with one maneuver effect). CASCADE: clearing one would widen the target to
    # every opponent.
    scope_opponent_property = models.ForeignKey(
        "arxii.Property",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="opponent_modifier_targets",
        verbose_name="Scope - opponent property",
        help_text="Only when the opponent has this property.",
    )
    scope_opponent_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="opponent_modifier_targets",
        verbose_name="Scope - opponent condition",
        help_text="Only while the opponent has this condition.",
    )
    # #4386: a botch-immunity target names one check category or one check type, never
    # both. A plain FK, not one-to-one: each scope has at most one target in the
    # botch_immunity category (the partial unique constraints below), and other
    # categories may come to scope by check later. CASCADE, not SET_NULL: clearing it
    # would leave a target that scopes to nothing (or, read loosely, to everything).
    target_check_category = models.ForeignKey(
        CHECK_CATEGORY_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="modifier_targets",
        help_text=(
            "Characters with a positive total for this target cannot botch at checks of "
            "this type or category. Set exactly one."
        ),
    )
    target_scope_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="scoped_modifier_targets",
        help_text=(
            "Characters with a positive total for this target cannot botch at checks of "
            "this type or category. Set exactly one."
        ),
    )
    scope_all_checks = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "A modifier on this target counts at every check, whatever the check type (#5424). "
            "Off: it counts only at the checks its other scope columns name."
        ),
    )
    # #5381: a target in one of the four condition percent categories (build rate,
    # control, penalty, and fade rate since #5579) names the condition its percent is
    # for. A link, not a match on
    # the target's name, so a renamed condition keeps its lever (#3676's lesson). A plain
    # FK, not one-to-one: a condition has one target in each of the four categories (the
    # partial unique constraint below). SET_NULL, like the typed links above: a target
    # that names no condition reaches no condition, so clearing the link switches the
    # lever off and never widens it, and deleting a condition never deletes a card's row.
    target_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="percent_modifier_targets",
        help_text=(
            "The condition this percent applies to (the condition build rate, control, "
            "fade and penalty categories only)."
        ),
    )
    # See TECH_DEBT.md §"Future Target FKs" for the categories still without a typed link.
    objects = ModifierTargetManager()

    # Class-level cache mapping target_trait_id -> ModifierTarget, the same
    # whole-table-once idea Trait's natural-key lookup_table uses (#2687). The
    # stat-modifier hot path (TraitHandler._get_stat_modifier) resolves a
    # ModifierTarget by its target_trait FK per stat read; that lookup is keyed
    # by a non-PK field, so it misses the SharedMemoryModel identity map and
    # re-queries each call. This cache serves it from memory after the first
    # build (#552).
    # The target_aspect map (#4827) is built by the same query: the check seam asks
    # for the target of every Aspect a check weights, on every roll, and a roll already
    # builds the trait map through its stat reads, so the aspect map comes for nothing
    # and a game with no aspect target authored yet pays no query for the walk.
    _trait_cache_built = False
    _trait_to_target_map: dict[int, "ModifierTarget"] = {}
    _aspect_to_target_map: dict[int, "ModifierTarget"] = {}
    # The botch-immunity maps (#4386) come from the same query: every check asks which
    # active botch_immunity targets scope to its type or its category, so a game with
    # none authored pays no query per roll.
    _botch_immunity_by_check_type: dict[int, list["ModifierTarget"]] = {}
    _botch_immunity_by_check_category: dict[int, list["ModifierTarget"]] = {}
    # The targets that cover every check (#5424, ``scope_all_checks``), read for any type.
    _botch_immunity_all_checks: list["ModifierTarget"] = []
    # The condition percent map (#5381), keyed by (category name, condition id), comes
    # from the same query: every application of a condition and every check a condition
    # penalises asks for the condition's target, so a game with none authored pays no
    # query for either.
    _condition_percent_map: dict[tuple[str, int], "ModifierTarget"] = {}

    class Meta:
        unique_together = ["category", "name"]
        ordering = ["category__display_order", "display_order", "name"]
        constraints = [
            # One target per (favor category, being) (#4333). The single "any being"
            # target per favor category is held by clean(): a partial index on a null
            # target_being cannot be scoped to the two favor categories, and every
            # other category's targets are null here.
            models.UniqueConstraint(
                fields=["category", "target_being"],
                condition=models.Q(target_being__isnull=False),
                name="unique_modifier_target_category_being",
            ),
            # The patron target (#4341) is resolved when read, so it never names a being,
            # and each favor category has at most one.
            models.CheckConstraint(
                condition=~(models.Q(targets_patron=True) & models.Q(target_being__isnull=False)),
                name="modifier_target_patron_names_no_being",
            ),
            models.UniqueConstraint(
                fields=["category"],
                condition=models.Q(targets_patron=True),
                name="unique_modifier_target_patron_per_category",
            ),
            # One scope at a time (#4783): a target names one effect or one kind.
            models.CheckConstraint(
                condition=~(
                    models.Q(scope_maneuver_effect__isnull=False) & ~models.Q(scope_effect_kind="")
                ),
                name="modifier_target_one_scope",
            ),
            # A technique scope narrows a kind of effect (#4822): with no kind it would
            # widen to every effect, and it never rides with a single maneuver effect.
            models.CheckConstraint(
                condition=(
                    models.Q(scope_technique__isnull=True)
                    & models.Q(scope_gift__isnull=True)
                    & models.Q(scope_technique_function="")
                    & models.Q(scope_damage_type__isnull=True)
                    & models.Q(scope_resonance__isnull=True)
                    & models.Q(scope_opponent_property__isnull=True)
                    & models.Q(scope_opponent_condition__isnull=True)
                )
                | (
                    models.Q(scope_effect_kind__in=TECHNIQUE_SCOPE_KINDS)
                    & models.Q(scope_maneuver_effect__isnull=True)
                ),
                name="modifier_target_technique_scope_needs_kind",
            ),
            # A damage type narrows damage and nothing else (#4822).
            models.CheckConstraint(
                condition=models.Q(scope_damage_type__isnull=True)
                | models.Q(scope_effect_kind=EffectKind.DAMAGE),
                name="modifier_target_damage_type_scope_is_damage",
            ),
            # A botch-immunity target scopes to a check category or a check type, not
            # both (#4386). "Exactly one, and only in botch_immunity" is held by clean():
            # a constraint cannot read the category's name.
            models.CheckConstraint(
                condition=models.Q(target_check_category__isnull=True)
                | models.Q(target_scope_check_type__isnull=True),
                name="modifier_target_one_check_scope",
            ),
            models.UniqueConstraint(
                fields=["category", "target_check_category"],
                condition=models.Q(target_check_category__isnull=False),
                name="unique_modifier_target_category_check_category",
            ),
            models.UniqueConstraint(
                fields=["category", "target_scope_check_type"],
                condition=models.Q(target_scope_check_type__isnull=False),
                name="unique_modifier_target_category_scope_check_type",
            ),
            # One target per (condition percent category, condition) (#5381). "Only in
            # the four condition percent categories" is held by clean(): a constraint
            # cannot read the category's name.
            models.UniqueConstraint(
                fields=["category", "target_condition"],
                condition=models.Q(target_condition__isnull=False),
                name="unique_modifier_target_category_condition",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["category", "name"]
        dependencies = [
            "arxii.ModifierCategory",
            "arxii.ManeuverEffect",
            "arxii.Technique",
            "arxii.Gift",
            "arxii.DamageType",
            "arxii.Resonance",
            "arxii.Property",
            "arxii.ConditionTemplate",
            "arxii.CheckCategory",
            "arxii.CheckType",
        ]

    def __str__(self):
        return f"{self.name} ({self.category.name})"

    def clean(self) -> None:
        """A favor target's being (#4333): only in the two favor categories, and one
        "any being" target (no being) per favor category. The patron target (#4341):
        favor categories only, never with a being, one per favor category."""
        super().clean()
        if not self.category_id:
            return
        self._clean_maneuver_effect_scope()
        self._clean_botch_immunity_scope()
        self._clean_condition_percent_target()
        is_favor = self.category.name in FAVOR_CATEGORY_NAMES
        if self.target_being_id and not is_favor:
            msg = "Only a favor invocation or favor earning target names a being."
            raise ValidationError({"target_being": msg})
        if self.targets_patron:
            self._clean_patron_target(is_favor=is_favor)
            return
        if is_favor and not self.target_being_id:
            others = (
                type(self)
                .objects.filter(
                    category_id=self.category_id, target_being__isnull=True, targets_patron=False
                )
                .exclude(pk=self.pk)
            )
            if others.exists():
                msg = "This favor category already has its any-being target; name a being."
                raise ValidationError({"target_being": msg})

    def _clean_patron_target(self, *, is_favor: bool) -> None:
        """The patron target (#4341): a favor category, no being, one per category."""
        if not is_favor:
            msg = "Only a favor invocation or favor earning target can mean your patron."
            raise ValidationError({"targets_patron": msg})
        if self.target_being_id:
            msg = "A patron target means whoever her patron is; it names no being."
            raise ValidationError({"target_being": msg})
        others = (
            type(self)
            .objects.filter(category_id=self.category_id, targets_patron=True)
            .exclude(pk=self.pk)
        )
        if others.exists():
            msg = "This favor category already has its patron target."
            raise ValidationError({"targets_patron": msg})

    @property
    def has_technique_scope(self) -> bool:
        """Whether any narrowing scope is set: the five technique-side scopes (#4822) or
        the two opponent-side ones (#4823)."""
        return bool(self._set_technique_scope_fields())

    @property
    def has_opponent_scope(self) -> bool:
        """Whether the opponent property or opponent condition scope is set (#4823)."""
        return self.scope_opponent_property_id is not None or (
            self.scope_opponent_condition_id is not None
        )

    @property
    def effect_kind(self) -> str:
        """The ``EffectKind`` a maneuver-effect target names: its kind scope, else its one
        effect's kind; blank for a target that names neither (every other category)."""
        if self.scope_effect_kind:
            return self.scope_effect_kind
        if self.scope_maneuver_effect_id is not None:
            return self.scope_maneuver_effect.kind
        return ""

    @property
    def value_lane(self) -> str | None:
        """The ``ModifierLane`` a sized modifier on this target is valued in (#4876), or
        None when its kind takes flat amounts only (``EFFECT_KIND_LANE``)."""
        return EFFECT_KIND_LANE.get(self.effect_kind)

    @property
    def roll_lane(self) -> str | None:
        """The ``ModifierLane`` a roll prices a sized modifier on this target in (#5206).

        The one answer to "which lane is this target read in": a maneuver-effect kind's
        ``value_lane`` (the effect readers, #4876); the CHECK lane for a target a check
        reads, one bound to a check type, an Aspect or a botch-immunity scope (the check
        seam, #4638, #4827, #4386); the STAT lane for a stat or skill target (the trait
        handler's read, #4726, #4820). None for every other target, which every reader
        sums flat. The sheet's Bonuses band reads it; the check seam prices its targets in
        the CHECK lane directly.
        """
        from world.checks.constants import ModifierLane  # noqa: PLC0415
        from world.traits.handlers import MODIFIABLE_TRAIT_TYPES  # noqa: PLC0415

        lane = self.value_lane
        if lane is not None:
            return lane
        if (
            self.target_check_type_id is not None
            or self.target_aspect_id is not None
            or self.target_check_category_id is not None
            or self.target_scope_check_type_id is not None
        ):
            return ModifierLane.CHECK
        if (
            self.target_trait_id is not None
            and self.target_trait.trait_type in MODIFIABLE_TRAIT_TYPES
        ):
            return ModifierLane.STAT
        return None

    def _set_technique_scope_fields(self) -> list[str]:
        """The narrowing scope fields that are set (technique side, then opponent side), in
        the order they are reported."""
        return [
            field
            for field, is_set in (
                ("scope_technique", self.scope_technique_id is not None),
                ("scope_gift", self.scope_gift_id is not None),
                ("scope_technique_function", bool(self.scope_technique_function)),
                ("scope_damage_type", self.scope_damage_type_id is not None),
                ("scope_resonance", self.scope_resonance_id is not None),
                ("scope_opponent_property", self.scope_opponent_property_id is not None),
                ("scope_opponent_condition", self.scope_opponent_condition_id is not None),
            )
            if is_set
        ]

    def _clean_maneuver_effect_scope(self) -> None:
        """A maneuver-effect target names exactly one scope; no other category names any."""
        has_effect = self.scope_maneuver_effect_id is not None
        has_kind = bool(self.scope_effect_kind)
        technique_scope = self._set_technique_scope_fields()
        if self.category.name != MANEUVER_EFFECT_CATEGORY_NAME:
            if technique_scope:
                msg = "Only a maneuver effect target names a technique or opponent scope."
                raise ValidationError({technique_scope[0]: msg})
            if has_effect or has_kind:
                msg = "Only a maneuver effect target names an effect or a kind of effect."
                field = "scope_maneuver_effect" if has_effect else "scope_effect_kind"
                raise ValidationError({field: msg})
            return
        if technique_scope:
            self._clean_technique_scope(has_effect=has_effect, has_kind=has_kind)
            return
        if has_effect and has_kind:
            msg = "Set the effect or the kind of effect, not both."
            raise ValidationError({"scope_effect_kind": msg})
        if not has_effect and not has_kind:
            msg = "A maneuver effect target needs the effect or the kind of effect it scopes to."
            raise ValidationError({"scope_maneuver_effect": msg})

    def _clean_botch_immunity_scope(self) -> None:
        """A botch-immunity target (#4386) names exactly one of a check category or a check
        type; no other category names either."""
        has_category = self.target_check_category_id is not None
        has_type = self.target_scope_check_type_id is not None
        if self.category.name != BOTCH_IMMUNITY_CATEGORY_NAME:
            self._refuse_botch_scope_fields(has_category=has_category, has_type=has_type)
            return
        self._require_one_botch_scope(has_category=has_category, has_type=has_type)
        stray = self._set_fields_outside_botch_scope()
        if stray:
            # One authored value would otherwise move a stat, an aspect or a maneuver as
            # well as granting the guarantee.
            msg = "A botch immunity target names only its check category or check type."
            raise ValidationError(dict.fromkeys(stray, msg))

    def _refuse_botch_scope_fields(self, *, has_category: bool, has_type: bool) -> None:
        """Refuse a check category, a check type or the all-checks scope on a target that is
        not a botch-immunity target (#4386)."""
        if has_category or has_type:
            msg = "Only a botch immunity target names a check category or check type."
            field = "target_check_category" if has_category else "target_scope_check_type"
            raise ValidationError({field: msg})
        if self.scope_all_checks:
            msg = "Only a botch immunity target covers all checks."
            raise ValidationError({"scope_all_checks": msg})

    def _require_one_botch_scope(self, *, has_category: bool, has_type: bool) -> None:
        """A botch-immunity target covers every check, or names exactly one of a check
        category or a check type (#4386, #5424)."""
        if self.scope_all_checks and (has_category or has_type):
            msg = "A target that covers every check names no check category or check type."
            raise ValidationError({"scope_all_checks": msg})
        if has_category and has_type:
            msg = "Set the check category or the check type, not both."
            raise ValidationError({"target_scope_check_type": msg})
        if not has_category and not has_type and not self.scope_all_checks:
            msg = "A botch immunity target needs the check category or check type it covers."
            raise ValidationError({"target_check_category": msg})

    def _clean_condition_percent_target(self) -> None:
        """A condition percent target (#5381) names the condition it is for; no other
        category names one. The readers find a target by this link alone, so a target
        without it changes nothing for anyone."""
        if self.category.name not in CONDITION_PERCENT_CATEGORY_NAMES:
            if self.target_condition_id is not None:
                msg = (
                    "Only a condition build rate, control, fade or penalty target names a "
                    "condition."
                )
                raise ValidationError({"target_condition": msg})
            return
        if self.target_condition_id is None:
            msg = "A condition percent target needs the condition it applies to."
            raise ValidationError({"target_condition": msg})

    def _set_fields_outside_botch_scope(self) -> list[str]:
        """Every set ``target_*``/``scope_*`` field other than the two botch-immunity scopes
        (#4386), in field order."""
        botch_scopes = {"target_check_category", "target_scope_check_type", "scope_all_checks"}
        return [
            field.name
            for field in self._meta.concrete_fields
            if field.name.startswith(("target_", "scope_"))
            and field.name not in botch_scopes
            and getattr(self, field.attname) not in (None, "")
        ]

    def _clean_technique_scope(self, *, has_effect: bool, has_kind: bool) -> None:
        """A technique scope narrows a kind of effect (#4822), never one maneuver's effect."""
        if has_effect:
            msg = (
                "A technique or opponent scope narrows a kind of effect, not one maneuver's effect."
            )
            raise ValidationError({"scope_maneuver_effect": msg})
        if not has_kind:
            msg = "A technique or opponent scope needs the kind of effect it narrows."
            raise ValidationError({"scope_effect_kind": msg})
        if self.scope_effect_kind not in TECHNIQUE_SCOPE_KINDS:
            msg = (
                "A technique or opponent scope narrows damage, condition severity or "
                "condition duration."
            )
            raise ValidationError({"scope_effect_kind": msg})
        if self.scope_damage_type_id is not None and self.scope_effect_kind != EffectKind.DAMAGE:
            msg = "A damage type scope is for damage only."
            raise ValidationError({"scope_damage_type": msg})

    @classmethod
    def get_for_trait(cls, trait: "Trait") -> "ModifierTarget | None":
        """Return the ModifierTarget whose ``target_trait`` is ``trait`` (cached).

        Keyed by ``target_trait_id`` so repeated stat-modifier lookups don't
        re-query. Returns ``None`` when no target points at the trait.
        """
        if not cls._trait_cache_built:
            cls._build_trait_cache()
        return cls._trait_to_target_map.get(trait.pk)

    @classmethod
    def _build_trait_cache(cls) -> None:
        """Build the target_trait_id and target_aspect_id -> ModifierTarget maps, the
        botch-immunity maps (#4386) and the condition percent map (#5381), one query."""
        trait_map: dict[int, ModifierTarget] = {}
        aspect_map: dict[int, ModifierTarget] = {}
        botch_by_type: dict[int, list[ModifierTarget]] = {}
        botch_by_category: dict[int, list[ModifierTarget]] = {}
        botch_all_checks: list[ModifierTarget] = []
        condition_percent_map: dict[tuple[str, int], ModifierTarget] = {}
        for target in cls.objects.filter(
            models.Q(target_trait__isnull=False)
            | models.Q(target_aspect__isnull=False)
            | models.Q(target_check_category__isnull=False)
            | models.Q(target_scope_check_type__isnull=False)
            | models.Q(scope_all_checks=True)
            | models.Q(target_condition__isnull=False)
        ).select_related("category"):
            if target.target_trait_id is not None:
                trait_map[target.target_trait_id] = target
            if target.target_aspect_id is not None:
                aspect_map[target.target_aspect_id] = target
            if (
                target.target_condition_id is not None
                and target.category.name in CONDITION_PERCENT_CATEGORY_NAMES
            ):
                key = (target.category.name, target.target_condition_id)
                condition_percent_map[key] = target
            if target.is_active and target.category.name == BOTCH_IMMUNITY_CATEGORY_NAME:
                cls._index_botch_target(target, botch_by_type, botch_by_category, botch_all_checks)
        cls._trait_to_target_map = trait_map
        cls._aspect_to_target_map = aspect_map
        cls._botch_immunity_by_check_type = botch_by_type
        cls._botch_immunity_by_check_category = botch_by_category
        cls._botch_immunity_all_checks = botch_all_checks
        cls._condition_percent_map = condition_percent_map
        cls._trait_cache_built = True

    @staticmethod
    def _index_botch_target(
        target: "ModifierTarget",
        by_check_type: "dict[int, list[ModifierTarget]]",
        by_check_category: "dict[int, list[ModifierTarget]]",
        all_checks: "list[ModifierTarget]",
    ) -> None:
        """File a botch-immunity target (#4386) under each scope it names: its check type,
        its check category, and the list of targets that cover every check."""
        if target.target_scope_check_type_id is not None:
            by_check_type.setdefault(target.target_scope_check_type_id, []).append(target)
        if target.target_check_category_id is not None:
            by_check_category.setdefault(target.target_check_category_id, []).append(target)
        if target.scope_all_checks:
            all_checks.append(target)

    @classmethod
    def clear_trait_cache(cls) -> None:
        """Clear the target_trait, target_aspect, botch-immunity and condition percent
        caches (call when targets change)."""
        cls._trait_cache_built = False
        cls._trait_to_target_map = {}
        cls._aspect_to_target_map = {}
        cls._botch_immunity_by_check_type = {}
        cls._botch_immunity_by_check_category = {}
        cls._botch_immunity_all_checks = []
        cls._condition_percent_map = {}

    @classmethod
    def botch_immunity_targets_for(cls, check_type: "CheckType") -> list["ModifierTarget"]:
        """The active botch_immunity targets (#4386) scoped to ``check_type`` or to its
        check category, type-scoped first, then the targets that cover every check (#5424).

        Served from the same map build as ``get_for_trait``, so a roll on a game with no
        botch-immunity target authored runs no query here.
        """
        if not cls._trait_cache_built:
            cls._build_trait_cache()
        return [
            *cls._botch_immunity_by_check_type.get(check_type.pk, ()),
            *cls._botch_immunity_by_check_category.get(check_type.category_id, ()),
            *cls._botch_immunity_all_checks,
        ]

    @classmethod
    def get_for_aspect(cls, aspect_id: int) -> "ModifierTarget | None":
        """The target whose ``target_aspect`` is the Aspect with ``aspect_id`` (#4827).

        Served from the same map build as ``get_for_trait``; ``None`` when no target
        points at the Aspect.
        """
        if not cls._trait_cache_built:
            cls._build_trait_cache()
        return cls._aspect_to_target_map.get(aspect_id)

    @classmethod
    def aspect_targets_exist(cls) -> bool:
        """Whether any target points at an Aspect (#4827), so the check seam can skip
        the aspect walk entirely on a game that has authored none."""
        if not cls._trait_cache_built:
            cls._build_trait_cache()
        return bool(cls._aspect_to_target_map)

    @classmethod
    def get_for_condition(cls, category_name: str, condition_id: int) -> "ModifierTarget | None":
        """The target in the condition percent category ``category_name`` whose
        ``target_condition`` is the condition with ``condition_id`` (#5381).

        Served from the same map build as ``get_for_trait``, so applying a condition, or
        rolling under one, on a game with no such target authored runs no query here.
        ``None`` when no target in that category names the condition.
        """
        if not cls._trait_cache_built:
            cls._build_trait_cache()
        return cls._condition_percent_map.get((category_name, condition_id))

    def _points_at_cached_field(self) -> bool:
        """Whether this row sets a field one of the cached maps is keyed by: a trait, an
        Aspect, a botch-immunity check category or check type (#4386), or a condition
        (#5381)."""
        return (
            self.target_trait_id is not None
            or self.target_aspect_id is not None
            or self.target_check_category_id is not None
            or self.target_scope_check_type_id is not None
            or self.scope_all_checks
            or self.target_condition_id is not None
        )

    def _touches_target_caches(self) -> bool:
        """Whether saving or deleting this row can change the trait, aspect,
        botch-immunity or condition percent maps: it points at a trait, an Aspect, a check
        category, a check type or a condition now, or the built maps still hold it from
        before. A resonance, affinity or favor target saved mid-roll (#4827: the check seam
        reads the aspect map on every roll) must not throw the maps away for nothing.
        """
        if self._points_at_cached_field():
            return True
        cls = type(self)
        if not cls._trait_cache_built:
            return False
        held_botch = (
            target
            for targets in (
                *cls._botch_immunity_by_check_type.values(),
                *cls._botch_immunity_by_check_category.values(),
                cls._botch_immunity_all_checks,
            )
            for target in targets
        )
        return any(
            held.pk == self.pk
            for held in (
                *cls._trait_to_target_map.values(),
                *cls._aspect_to_target_map.values(),
                *cls._condition_percent_map.values(),
                *held_botch,
            )
        )

    def save(self, *args: object, **kwargs: object) -> None:
        """Keep the texts this save replaces, and invalidate the target caches.

        The player words and the description are kept here (#5654) so that every writer is
        covered: the card editor on the web, the admin page and a shell. The editor records
        the replaced text itself first, with the account that saved.
        """
        keep_replaced_texts(
            self,
            ModifierTargetTextVersion,
            TargetTextField.values,
            kwargs.get("update_fields"),
        )
        touches = self._touches_target_caches()
        super().save(*args, **kwargs)
        if touches or self._points_at_cached_field():
            type(self).clear_trait_cache()

    def delete(self, *args: object, **kwargs: object) -> object:
        """Invalidate the target caches when a mapped target is removed."""
        if self._touches_target_caches():
            type(self).clear_trait_cache()
        return super().delete(*args, **kwargs)


# A test that authors a botch-immunity target would otherwise leave it in these class-level
# caches after its rows roll back, and every later roll in that worker reads the stale target.
register_test_cache_flusher(ModifierTarget.clear_trait_cache)


class ModifierTargetTextVersion(KeptTextVersion, SharedMemoryModel):
    """A text a modifier target held before a save replaced it (#5654).

    Kept for the player words and the description, the two texts staff reword from a card
    on the web. Written by ``ModifierTarget.save``, and first by
    ``world.mechanics.target_words.save_target_words`` so the row names the account.
    """

    PARENT = "target"

    target = models.ForeignKey(
        ModifierTarget,
        on_delete=models.CASCADE,
        related_name="text_versions",
    )
    field = models.CharField(
        max_length=20,
        choices=TargetTextField.choices,
        help_text="Which of the target's texts this was.",
    )

    class Meta(KeptTextVersion.Meta):
        verbose_name = "Modifier target text version"
        verbose_name_plural = "Modifier target text versions"

    def __str__(self) -> str:
        return f"{self.get_field_display()} of {self.target.name} @ {self.created_at:%Y-%m-%d}"


class ModifierSource(SharedMemoryModel):
    """
    Encapsulates where a character modifier originated from.

    For distinctions, we need BOTH the effect template AND the character instance:
    - distinction_effect: Tells us WHICH modifier target this grants (effect.target)
      and the base value. A Distinction can have multiple effects, so we need
      to know which specific one this source represents.
    - character_distinction: For CASCADE deletion when the character loses the
      distinction. All modifiers from that distinction get cleaned up.

    Future source types (equipment, spells) will follow the same pattern:
    effect template + character instance.
    """

    # === Distinction Source ===
    # Effect template - tells us the modifier_target (via effect.target) and base value
    distinction_effect = models.ForeignKey(
        "arxii.DistinctionEffect",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="modifier_sources",
        help_text="The effect template (defines modifier_target via effect.target)",
    )
    # Instance - for cascade deletion when character loses distinction
    character_distinction = models.ForeignKey(
        "arxii.CharacterDistinction",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="modifier_sources",
        help_text="The character's distinction instance (for cascade deletion)",
    )

    # Future: equipment_effect, equipment_instance, spell_effect, etc.

    # === Residence Comfort Source (#1514) ===
    # Marks the single shared source for residence-comfort AP-regen modifiers. Comfort has no
    # effect template (it's a computed per-character value), so it's a flag, not an FK pair;
    # ``modifier_target`` stays None (it spans both ap-regen targets) so the target-match
    # validation is skipped. Per-character comfort modifiers cascade-delete via their own
    # ``character`` FK, so this source needs no per-character instance.
    residence_comfort = models.BooleanField(
        default=False,
        help_text="Marks the shared source for residence-comfort AP-regen modifiers (#1514).",
    )

    # === Form Combat Profile Source (slice 4 — alternate self) ===
    form_combat_profile = models.ForeignKey(
        "arxii.FormCombatProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="modifier_sources",
        help_text=(
            "The form combat profile this source's modifiers come from (alt-self stat-suite)."
        ),
    )

    # === Achievement Reward Source (#1522) ===
    # Marks the shared source for BONUS rewards granted by achievements (e.g. a +5 allure title).
    # Like residence comfort it carries no effect template — the granted ``CharacterModifier``
    # holds its own ``target``/``value``, and ``modifier_target`` stays None so the target-match
    # validation is skipped. Per-character cleanup is via the modifier's own ``character`` FK.
    achievement_reward = models.BooleanField(
        default=False,
        help_text="Marks the shared source for achievement-granted bonus modifiers.",
    )

    # === Striking Feature Source (#5283) ===
    # A striking feature is a ``CharacterModifier`` on allure, menace or majesty whose
    # source names the feature it sits on. Like an achievement reward it carries no effect
    # template: the modifier holds its own target and value, and ``modifier_target`` stays
    # None. One source row per trait is shared by every character with a striking feature
    # on that trait (the modifier's ``character`` scopes it); a marking belongs to one
    # character, and its source and modifiers go with it by CASCADE.
    feature_trait = models.ForeignKey(
        "arxii.FormTrait",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="modifier_sources",
        help_text="The form trait (hair color, eye color) a striking feature sits on.",
    )
    feature_marking = models.ForeignKey(
        "arxii.FormMarking",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="modifier_sources",
        help_text=(
            "The marking a striking feature sits on. Its bonus is not counted while the "
            "marking's region is covered."
        ),
    )

    class Meta:
        verbose_name = "Modifier source"
        verbose_name_plural = "Modifier sources"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(feature_trait__isnull=True) | models.Q(feature_marking__isnull=True)
                ),
                name="modifiersource_at_most_one_feature",
            ),
            models.UniqueConstraint(
                fields=["feature_trait"],
                condition=models.Q(feature_trait__isnull=False),
                name="modifiersource_one_per_feature_trait",
            ),
            models.UniqueConstraint(
                fields=["feature_marking"],
                condition=models.Q(feature_marking__isnull=False),
                name="modifiersource_one_per_feature_marking",
            ),
        ]

    def clean(self) -> None:
        """A feature source is only a feature source (#5283).

        ``source_type`` resolves by precedence, so a row that named a feature and also
        a distinction, a form profile, residence comfort or an achievement would stop
        counting as a striking feature's flat bonus. The services never write such a
        row; this refuses one typed into the admin.
        """
        super().clean()
        if not (self.feature_trait_id or self.feature_marking_id):
            return
        if (
            self.distinction_effect_id
            or self.character_distinction_id
            or self.form_combat_profile_id
            or self.residence_comfort
            or self.achievement_reward
        ):
            msg = "A source that names a feature can name nothing else."
            raise ValidationError(msg)

    @property
    def source_type(self) -> str:
        """Get the type of source (distinction, equipment, etc.)."""
        if self.distinction_effect_id or self.character_distinction_id:
            return SOURCE_TYPE_DISTINCTION
        if self.residence_comfort:
            return SOURCE_TYPE_RESIDENCE_COMFORT
        if self.form_combat_profile_id:
            return SOURCE_TYPE_FORM
        if self.achievement_reward:
            return SOURCE_TYPE_ACHIEVEMENT_REWARD
        if self.feature_trait_id or self.feature_marking_id:
            return SOURCE_TYPE_FEATURE
        return SOURCE_TYPE_UNKNOWN

    @property
    def is_path_aspect_grant(self) -> bool:
        """The source of a path aspect grant's bonus (#4852, #5316): it names the pick and
        no effect template, and the pick's card carries a ``DistinctionPathAspectGrant``.

        A card row whose effect was deleted has the same shape and counts for nothing
        (#909); the grant on the card is what tells the two apart. Select
        ``source__character_distinction__distinction__path_aspect_grant`` when reading rows
        in a loop.
        """
        if self.distinction_effect_id or not self.character_distinction_id:
            return False
        from world.classes.models import DistinctionPathAspectGrant  # noqa: PLC0415

        try:
            return self.character_distinction.distinction.path_aspect_grant is not None
        except DistinctionPathAspectGrant.DoesNotExist:
            return False

    @property
    def modifier_target(self) -> ModifierTarget | None:
        """Get the modifier target from the effect template."""
        if self.distinction_effect:
            return self.distinction_effect.target
        return None

    @property
    def source_display(self) -> str:
        """Human-readable source description."""
        if self.distinction_effect:
            return f"Distinction: {self.distinction_effect.distinction.name}"
        if self.character_distinction_id:
            # A card's finalize-time grant with no effect template (#4852): Capable
            # Mentor's bonus lands on the Path's stronger Aspect, which no authored
            # effect row can name.
            return f"Distinction: {self.character_distinction.distinction.name}"
        if self.residence_comfort:
            return "Residence comfort"
        if self.form_combat_profile:
            return f"Form: {self.form_combat_profile}"
        if self.achievement_reward:
            return "Achievement reward"
        if self.feature_trait_id:
            # A striking feature names the feature itself (#5283): "Eye Color".
            return self.feature_trait.display_name
        if self.feature_marking_id:
            return self.feature_marking.name
        return SOURCE_TYPE_UNKNOWN.capitalize()

    def __str__(self) -> str:
        return self.source_display


class CharacterModifierQuerySet(ArxSharedMemoryQuerySet):
    """Custom queryset for CharacterModifier with batch aggregation methods."""

    def active(self) -> "CharacterModifierQuerySet":
        """Rows still in force: permanent (``expires_at`` null) or not yet expired (#4663).

        The one expiry rule for capability reads: the agency oracle
        (``get_effective_capability_value``) and the availability oracle
        (``_get_modifier_sources``) both filter through this, so they agree on whether a
        capability raised by a temporary modifier is present.
        """
        return self.filter(
            models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=timezone.now())
        )

    def totals_by_character_for_targets(
        self,
        targets: list["ModifierTarget"],
    ) -> dict[int, dict[int, int]]:
        """Aggregate modifier totals grouped by character's ObjectDB id and target pk.

        Single query regardless of character count. Returns:
            {object_db_id: {modifier_target_pk: total_value}}
        """
        if not targets:
            return {}

        target_pks = [t.pk for t in targets]
        rows = (
            self.filter(target__pk__in=target_pks)
            .values("character__character_id", "target__pk")
            .annotate(total=models.Sum("value"))
        )

        lookup: dict[int, dict[int, int]] = {}
        for row in rows:
            obj_id = row["character__character_id"]
            target_pk = row["target__pk"]
            lookup.setdefault(obj_id, {})[target_pk] = row["total"]
        return lookup


class CharacterModifier(PopsParentRowsMixin, SharedMemoryModel):
    """Actual modifier value on a character, with source tracking.

    Modifiers from various sources (distinctions, equipment, conditions) are
    materialized as records for fast lookup during roll resolution.
    Sources are responsible for creating/deleting their modifier records.

    Each modifier has a direct ``target`` FK to ModifierTarget (what it modifies)
    and a ``source`` FK to ModifierSource (where it came from). The target is set
    once at creation and never changes.

    Stacking: All modifiers stack (sum values for a given target).
    Display: Hide modifiers with value 0.
    """

    character = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="modifiers",
        help_text="Character who has this modifier",
    )
    target = models.ForeignKey(
        ModifierTarget,
        on_delete=models.CASCADE,
        related_name="character_modifiers",
        help_text="What this modifier affects (e.g., strength, ap_daily_regen).",
    )
    value = models.IntegerField(help_text="Modifier value (can be negative)")

    # Source tracking — provenance and cascade deletion
    source = models.ForeignKey(
        ModifierSource,
        on_delete=models.CASCADE,
        related_name="modifiers",
        help_text="Where this modifier came from (for cascade deletion and display).",
    )

    # For temporary modifiers (cologne, spell effects, etc.)
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this modifier expires (null = permanent)",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    objects = CharacterModifierQuerySet.as_manager()  # type: ignore[assignment]

    # The sheet's ``cached_modifiers`` list (#5350): this row's save and delete, a queryset or
    # cascade delete (a ``ModifierSource`` delete reaches it) and a bulk write all drop it.
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("character", "cached_modifiers")]

    class Meta:
        verbose_name = "Character modifier"
        verbose_name_plural = "Character modifiers"

    def clean(self) -> None:
        """Validate that target matches the source's modifier target."""
        source_target = self.source.modifier_target if self.source_id else None
        if source_target and self.target_id and self.target != source_target:
            raise ValidationError({"target": "Target must match the source's modifier target."})

    @property
    def modifier_target(self) -> ModifierTarget:
        """Get the modifier target. Uses the direct FK."""
        return self.target

    def __str__(self) -> str:
        type_name = self.target.name if self.target_id else "Unknown"
        return f"{self.character} {type_name}: {self.value:+d} ({self.source})"


# ---------------------------------------------------------------------------
# Property / Application layer
# ---------------------------------------------------------------------------


class Prerequisite(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Data-driven property check that gates Capability availability.

    Evaluates whether the property_holder entity has the required Property
    at or above minimum_value. Used at two levels:
    - Capability-level (CapabilityType.prerequisite): checked for ALL sources
    - Source-level (TechniqueCapabilityGrant.prerequisite): per-source check
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    property = models.ForeignKey(
        "arxii.Property",
        on_delete=models.CASCADE,
        related_name="prerequisites",
        help_text="The property to check for on the target entity.",
    )
    property_holder = models.CharField(
        max_length=20,
        choices=PropertyHolder.choices,
        help_text="Which entity to check: character, target object, or location.",
    )
    minimum_value = models.PositiveIntegerField(
        default=1,
        help_text="Minimum property value required. 1 = property must be present.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name

    def evaluate(
        self,
        character: "ObjectDB",  # noqa: OBJECTDB_PARAM — prerequisites read any actor
        target_object: "ObjectDB",  # noqa: OBJECTDB_PARAM — the prop, per ChallengeInstance
        location: "ObjectDB",  # noqa: OBJECTDB_PARAM — may be a bare object, per the field
    ) -> "PrerequisiteEvaluation":
        """Evaluate this prerequisite against the current game state.

        The holder's value is what the one property reader reports
        (``world.mechanics.property_reader``): its stored ``ObjectProperty`` value, a tag on
        its active persona, or an active condition that grants the property (#4811), whichever
        is highest. A granted property carries no magnitude, so it meets a presence check
        (minimum 1) and nothing above it.
        """
        from actions.errors import REASON_TEMPLATES, property_refusal  # noqa: PLC0415
        from actions.inputs.shapes import label_of  # noqa: PLC0415
        from world.mechanics.property_reader import NO_PROPERTY, read_property  # noqa: PLC0415
        from world.mechanics.types import PrerequisiteEvaluation  # noqa: PLC0415

        entity_map = {
            PropertyHolder.SELF: character,
            PropertyHolder.TARGET: target_object,
            PropertyHolder.LOCATION: location,
        }
        entity = entity_map[self.property_holder]

        reading = read_property(entity, self.property) if entity is not None else NO_PROPERTY
        if reading.value >= max(self.minimum_value, 1):
            return PrerequisiteEvaluation(met=True)

        # The words the picker and the typed refusal use for the same miss (#5350).
        reason, values = property_refusal(
            label_of(entity) if entity is not None else self.get_property_holder_display(),
            self.property.name,
            self.minimum_value,
            reading.value,
            shows=reading.shows,
        )
        return PrerequisiteEvaluation(met=False, reason=REASON_TEMPLATES[reason].format(**values))


class PropertyCategory(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Broad groupings for Properties (e.g., elemental, physical, social)."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)

    objects = NaturalKeyManager()

    class Meta:
        verbose_name_plural = "Property categories"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class Property(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A neutral descriptive tag on targets or environments.

    Properties describe what something IS, not what can be done to it.
    Examples: flammable, locked, magical, frozen.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    category = models.ForeignKey(
        PropertyCategory,
        on_delete=models.CASCADE,
        related_name="properties",
    )

    objects = NaturalKeyManager()

    class Meta:
        verbose_name_plural = "Properties"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class ChallengeTemplateProperty(RelatedCacheClearingMixin, SharedMemoryModel):
    """Through model for ChallengeTemplate → Property M2M with value.

    Saving or deleting a row clears its template's cached lists (#4154), so a template a
    long-lived process holds sees a property linked by the builder or an admin inline.
    """

    related_cache_fields: ClassVar[list[str]] = ["challenge_template"]

    challenge_template = models.ForeignKey(
        "ChallengeTemplate",
        on_delete=models.CASCADE,
        related_name="challenge_template_properties",
    )
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="challenge_template_properties",
    )
    value = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["challenge_template", "property"],
                name="challenge_template_property_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.challenge_template.name}: {self.property.name} ({self.value})"


class ObjectProperty(PopsParentRowsMixin, SharedMemoryModel):
    """Runtime property attachment on any game object."""

    # The object's ``cached_object_properties`` list (#5350): its save and delete, a queryset
    # or cascade delete and a bulk write all drop it.
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("object", "cached_object_properties"),
    ]

    # ObjectDB by design (#2608)  noqa: OBJECTDB_FIELD
    # Affordances (flammable, volatile, aerial) attach to any physical object —
    # that breadth is the model's whole point.
    object = models.ForeignKey(
        OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        related_name="object_properties",
    )
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="object_properties",
    )
    value = models.PositiveIntegerField(default=1)
    source_condition = models.ForeignKey(
        "arxii.ConditionInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_properties",
    )
    source_challenge = models.ForeignKey(
        "ChallengeInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_properties",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["object", "property"],
                name="object_property_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.object.db_key}: {self.property.name} ({self.value})"


class PropertyDamageModifier(NaturalKeyMixin, SharedMemoryModel):
    """
    Defines how a target's Property modifies damage of a given type.

    Examples:
      - Flammable gives +10 to fire damage
      - Waterlogged gives -20 to lightning damage
    """

    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="damage_modifiers",
    )
    damage_type = models.ForeignKey(
        _DAMAGE_TYPE_MODEL_PATH,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="property_damage_modifiers",
        help_text="Specific damage type, or null for ALL damage types",
    )
    modifier_value = models.IntegerField(
        help_text="Modifier to damage (positive = bonus, negative = reduction)",
    )

    objects = NaturalKeyManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["property", "damage_type"],
                name="property_damage_modifier_unique",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["property", "damage_type"]
        dependencies = ["arxii.Property", _DAMAGE_TYPE_MODEL_PATH]

    def __str__(self) -> str:
        dt_name = self.damage_type.name if self.damage_type else "ALL"
        return f"{self.property.name} -> {self.modifier_value:+d} {dt_name}"


class PropertyDetonation(SharedMemoryModel):
    """Marks a Property as "volatile" — carrying a one-shot detonation payload.

    An object is volatile when it holds an ``ObjectProperty`` whose ``property``
    has a ``PropertyDetonation`` row (see ``Property.detonation``, the OneToOne
    reverse accessor). When the object goes off, ``consequence_pool`` catches the
    enemy opponents positioned at the volatile object's Position, for every
    trigger (a guardian's redirect of saved damage, a technique cast, a capability
    attempt), then the triggering ``ObjectProperty`` row is deleted: the volatility
    is spent, not reusable.
    """

    property = models.OneToOneField(
        Property,
        on_delete=models.CASCADE,
        related_name="detonation",
    )
    consequence_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        related_name="property_detonations",
        help_text="Graded/deterministic payload caught by the enemies at the object's position.",
    )
    amplify_percent = models.PositiveSmallIntegerField(
        default=100,
        help_text=(
            "For a technique trigger only: the multiplier on each enemy's cast damage. "
            "100 is the cast's own damage; 150 is one and a half times."
        ),
    )
    description = models.TextField(blank=True)

    def __str__(self) -> str:
        return f"{self.property.name} (volatile)"


class PropertyDurability(SharedMemoryModel):
    """Marks a Property as "tough": a thing holding it can be struck and broken (#5350).

    A thing is tough when it holds an ``ObjectProperty`` whose ``property`` has this row.
    The ``ObjectProperty.value`` is its toughness level; its pool is that level's HEALTH
    lane value. ``resistance_profile`` adds levels against a damage type, or against area
    strikes, the way a creature's profile does.
    """

    property = models.OneToOneField(
        Property,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="durability",
    )
    resistance_profile = models.ForeignKey(
        "arxii.ResistanceProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="durable_properties",
        help_text="Levels this kind of thing adds or loses against a damage type.",
    )
    default_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Set only on the one default property: the toughness level of a thing that holds "
            "no durable property of its own."
        ),
    )
    repair_threshold = models.PositiveIntegerField(
        default=500,
        validators=[MinValueValidator(1)],
        help_text="Progress a project to repair damage to a thing of this kind must be funded to.",
    )
    repair_days = models.PositiveSmallIntegerField(
        default=14,
        validators=[MinValueValidator(1)],
        help_text="Days a repair project of this kind has before it lapses unfinished.",
    )

    def __str__(self) -> str:
        return f"{self.property.name} (durable)"


class ObjectDamage(SharedMemoryModel):
    """The damage a struck thing has taken into its pool (#5350).

    One row per struck object, made on its first blow. ``broken_at`` is set when the pool
    empties; a repair project clears both.
    """

    # Any object can be struck: a door, a wall, a vase.  noqa: OBJECTDB_FIELD
    objectdb = models.OneToOneField(
        OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="object_damage",
    )
    damage_taken = models.PositiveIntegerField(default=0)
    broken_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.damage_taken} damage on object {self.objectdb_id}"


class Application(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Pure eligibility record: Capability + Property = 'you can attempt this'.

    Applications carry no check type, narrative, or difficulty — those come
    from the delivery mechanism (Technique/tool/trait) and the Situation.

    An application also says what a capability means for moving (#5066): a source that
    matches it (``source_matches_application``) moves this way on her turn
    (``way_of_moving``), or dodges attacks automatically (``dodges``), landing by
    ``way_of_moving``. A null ``target_property`` means anywhere she moves; challenge
    matching never offers such an application (it has nothing to aim at).

    It also says what a capability means for perceiving (#5350): a source that matches it
    perceives this way (``way_of_perceiving``), by sight or by following speech.
    """

    name = models.CharField(max_length=100)
    capability = models.ForeignKey(
        CAPABILITY_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="applications",
    )
    target_property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="applications",
        help_text=(
            "The Property on a Challenge or target that this Application addresses. Blank: "
            "anywhere she moves (a dodge or a turn move); a blank one is never offered "
            "against a challenge. For Phases, the property a wall's challenge must carry "
            "for her to pass through it."
        ),
    )
    required_effect_property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="required_by_applications",
        help_text="Effect Property the source must carry to use this Application.",
    )
    default_template = models.ForeignKey(
        _CHALLENGE_TEMPLATE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="default_for_applications",
        help_text=(
            "Authored world-interaction template minted when this Application fires "
            "against a bare object; null = no bare-object affordance"
        ),
    )
    way_of_moving = models.CharField(
        max_length=20,
        choices=CreatureTraversal.choices,
        blank=True,
        default="",
        help_text=(
            "How a source matching this moves (#5066). Without Dodges: on her turn she can "
            "move this way (Climbs, Leaps, Flies, Blinks, Phases). With Dodges: how she lands "
            "when she dodges (blank = in place or by walking). Blank and no Dodges: not about "
            "moving."
        ),
    )
    way_of_perceiving = models.CharField(
        max_length=20,
        choices=WayOfPerceiving.choices,
        blank=True,
        default="",
        db_default="",
        help_text=(
            "How a source matching this perceives (#5350). Sees: it sees the room, so it "
            "satisfies look as sight does. Follows speech: it stands in for hearing, so a "
            "listener who cannot hear still follows what is said (lip reading, mind reading). "
            "Blank: not about perceiving."
        ),
    )
    dodges = models.BooleanField(
        default=False,
        help_text=(
            "A source matching this dodges attacks automatically (#5066). Each dodge with a "
            "technique is a cast of it; any other source pays physical fatigue."
        ),
    )
    description = models.TextField(blank=True)

    objects = NaturalKeyManager()

    class Meta:
        verbose_name_plural = "Applications"
        constraints = [
            models.UniqueConstraint(
                fields=["capability", "target_property", "name"],
                name="application_unique_cap_prop_name",
            ),
            # The constraint above treats a null target as distinct; an "anywhere"
            # application is unique by capability and name (#5066).
            models.UniqueConstraint(
                fields=["capability", "name"],
                condition=models.Q(target_property__isnull=True),
                name="application_unique_cap_name_anywhere",
            ),
            # A null target means "anywhere she moves", so it is only meaningful for an
            # application about moving (#5066), or about perceiving (#5350).
            models.CheckConstraint(
                condition=models.Q(target_property__isnull=False)
                | ~models.Q(way_of_moving="")
                | ~models.Q(way_of_perceiving="")
                | models.Q(dodges=True),
                name="application_anywhere_only_for_moving_or_perceiving",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        where = self.target_property.name if self.target_property_id else "anywhere"
        return f"{self.name} ({self.capability.name} + {where})"

    @property
    def is_movement(self) -> bool:
        """Whether this application is about moving: a way of moving, or a dodge."""
        return bool(self.way_of_moving) or self.dodges


# ---------------------------------------------------------------------------
# Maneuver effect catalog (#4783)
# ---------------------------------------------------------------------------


class ManeuverEffect(NaturalKeyMixin, SharedMemoryModel):
    """One named part of a combat maneuver and the number it has with no modifier.

    A fixed catalog, one row per ``ManeuverEffectKey``: maneuvers stay verbs that code
    fires at set moments, and their numbers live here so staff can see and change them.
    A ``ModifierTarget`` scopes to one row, or to every row of one ``EffectKind``.
    Code finds a row by ``key``, never by name. The kind is derived from the key.
    """

    key = models.CharField(
        max_length=40,
        choices=ManeuverEffectKey.choices,
        unique=True,
        help_text="Which maneuver effect this row is. Fixed; code reads it by this key.",
    )
    base_value = models.IntegerField(
        help_text="Used when no modifier applies. The unit is the effect kind's.",
    )
    size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big this effect is with no modifier, as a share of a level (#5424). "
            "Blank keeps the base value."
        ),
    )
    notes = models.TextField(blank=True, help_text="Staff notes. Never shown to players.")

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["key"]

    def __str__(self) -> str:
        return self.get_key_display()

    @property
    def kind(self) -> str:
        """The effect kind, derived from the key."""
        return MANEUVER_EFFECT_KIND[self.key]


# ---------------------------------------------------------------------------
# Trait → Capability derivation
# ---------------------------------------------------------------------------


class TraitCapabilityDerivation(NaturalKeyMixin, SharedMemoryModel):
    """
    Maps a Trait value to a derived Capability value.

    Allows the system to calculate capability levels from character traits
    using a simple linear formula: base_value + (trait_multiplier * trait_value).
    """

    trait = models.ForeignKey(
        TRAIT_MODEL,
        on_delete=models.CASCADE,
        related_name="capability_derivations",
    )
    capability = models.ForeignKey(
        CAPABILITY_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="trait_derivations",
    )
    base_value = models.IntegerField(default=0)
    trait_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
    )

    objects = NaturalKeyManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["trait", "capability"],
                name="trait_capability_derivation_unique",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["trait", "capability"]
        dependencies = [TRAIT_MODEL, CAPABILITY_TYPE_MODEL]

    def __str__(self) -> str:
        return f"{self.trait.name} → {self.capability.name}"

    def calculate_value(self, trait_value: int) -> int:
        """Calculate derived capability value from a trait value."""
        return int(self.base_value + (self.trait_multiplier * Decimal(trait_value)))


# ---------------------------------------------------------------------------
# Challenge system
# ---------------------------------------------------------------------------


class ChallengeCategory(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Broad groupings for Challenges (e.g., environmental, social, combat)."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)

    objects = NaturalKeyManager()

    class Meta:
        verbose_name_plural = "Challenge categories"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class ChallengeTemplate(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Reusable blueprint for a Challenge that can be placed in Situations.

    Templates define the structure: what Properties the challenge has,
    how severe it is, what approaches can resolve it, and what consequences
    follow from success or failure.
    """

    name = models.CharField(max_length=100, unique=True)
    description_template = models.TextField(
        blank=True,
        help_text="Template string with {variables} for instance-specific text.",
    )
    properties = models.ManyToManyField(
        Property,
        through="ChallengeTemplateProperty",
        related_name="challenge_templates",
        blank=True,
    )
    severity_level = models.PositiveSmallIntegerField(
        default=2,
        help_text=(
            "Authored difficulty as a level (0 = no difficulty): the roll meets that level's "
            "baseline, passed to perform_check as its target_difficulty. NOT a 1-5 rating."
        ),
    )
    goal = models.TextField(blank=True)
    category = models.ForeignKey(
        ChallengeCategory,
        on_delete=models.CASCADE,
        related_name="challenge_templates",
    )
    challenge_type = models.CharField(
        max_length=20,
        choices=ChallengeType.choices,
        default=ChallengeType.INHIBITOR,
    )
    blocked_capability = models.ForeignKey(
        CAPABILITY_TYPE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blocking_challenges",
    )
    discovery_type = models.CharField(
        max_length=20,
        choices=DiscoveryType.choices,
        default=DiscoveryType.OBVIOUS,
    )
    consequences = models.ManyToManyField(
        CONSEQUENCE_MODEL,
        through="ChallengeTemplateConsequence",
        related_name="challenge_templates",
        blank=True,
    )
    once_per_scene = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "A character may attempt this challenge once a scene: a second attempt in the same "
            "scene is refused, and the next scene allows one again. Set it where a second try "
            "would let a player fish for what the roll reveals or changes. The limit is each "
            "character's own, never shared, and is kept in memory like a cooldown."
        ),
    )
    once_ever = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "A character may attempt this challenge once: any later attempt by the same "
            "character is refused. The limit is each character's own, never shared."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name

    @cached_property
    def cached_properties(self) -> list[Property]:
        """Properties on this challenge. Supports Prefetch(to_attr=)."""
        return list(self.properties.all())

    @cached_property
    def cached_approaches(self) -> list["ChallengeApproach"]:
        """Approaches for this challenge. Supports Prefetch(to_attr=)."""
        return list(
            self.approaches.select_related(
                "application__capability",
                "application__target_property",
                "application__required_effect_property",
                "check_type",
                "required_effect_property",
            )
        )

    @PrunedCachedProperty
    def cached_template_properties(self) -> list["ChallengeTemplateProperty"]:
        """Through-model properties. Supports Prefetch(to_attr=). A row's save or delete
        clears it (``ChallengeTemplateProperty.related_cache_fields``)."""
        return list(self.challenge_template_properties.select_related("property"))

    @cached_property
    def cached_consequences(self) -> list["ChallengeTemplateConsequence"]:
        """Through-model consequences. Supports Prefetch(to_attr=)."""
        return list(self.challenge_consequences.select_related("consequence"))


class ChallengeTemplateConsequence(SharedMemoryModel):
    """Through model linking ChallengeTemplate to Consequence with challenge-specific fields."""

    challenge_template = models.ForeignKey(
        ChallengeTemplate,
        on_delete=models.CASCADE,
        related_name="challenge_consequences",
    )
    consequence = models.ForeignKey(
        CONSEQUENCE_MODEL,
        on_delete=models.CASCADE,
        related_name="challenge_template_consequences",
    )
    resolution_type = models.CharField(
        max_length=20,
        choices=ResolutionType.choices,
        default=ResolutionType.DESTROY,
    )
    resolution_duration_rounds = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["challenge_template", "consequence"],
                name="challenge_template_consequence_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.challenge_template.name}: {self.consequence.label}"


class ChallengeApproach(
    RelatedCacheClearingMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel
):
    """
    A way to resolve a Challenge, linking an Application to a check type.

    This is where the system connects 'what you can do' (Application) with
    'how to resolve it' (CheckType) for a specific Challenge.

    NK is (challenge_template, application) — the existing
    ``challenge_approach_unique_per_template`` constraint already enforces this
    as the true minimal uniqueness (a Challenge offers at most one approach per
    Application), so no new DB constraint was needed to add the natural key.

    Saving or deleting one clears its template's cached lists (#4154), as
    ``ChallengeTemplateProperty`` does.
    """

    related_cache_fields: ClassVar[list[str]] = ["challenge_template"]

    challenge_template = models.ForeignKey(
        ChallengeTemplate,
        on_delete=models.CASCADE,
        related_name="approaches",
    )
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="challenge_approaches",
    )
    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="challenge_approaches",
    )
    required_effect_property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="required_by_approaches",
    )
    display_name = models.CharField(max_length=100, blank=True)
    custom_description = models.TextField(blank=True)
    action_template = models.ForeignKey(
        "arxii.ActionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="challenge_approaches",
        help_text="When set, resolution uses this template's check_type and pool.",
    )
    auto_succeeds = models.BooleanField(
        default=False,
        help_text=(
            "When true, this approach skips the roll and lands in the top "
            "outcome tier — the capability trivializes the obstacle."
        ),
    )
    is_default = models.BooleanField(
        default=False,
        help_text=(
            "When true, this approach is offered to every character "
            "regardless of capabilities — the fallback anyone can attempt."
        ),
    )

    objects = NaturalKeyManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["challenge_template", "application"],
                name="challenge_approach_unique_per_template",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["challenge_template", "application"]
        dependencies = [_CHALLENGE_TEMPLATE_MODEL, "arxii.Application"]

    def __str__(self) -> str:
        return self.display_name or self.application.name

    def clean(self) -> None:
        """An approach needs an application with a target: one with none has nothing to
        aim at on a challenge (#5066)."""
        super().clean()
        if self.application_id and self.application.target_property_id is None:
            raise ValidationError(
                {
                    "application": (
                        "This application has no target property (it applies anywhere she "
                        "moves), so it cannot be an approach to a challenge."
                    )
                }
            )


class ApproachConsequence(SharedMemoryModel):
    """
    Approach-specific consequence override.

    When an approach has unique outcomes that differ from the template-level
    consequences, they are defined here. Links to a generic Consequence and
    optionally adds challenge-specific resolution_type.
    """

    approach = models.ForeignKey(
        ChallengeApproach,
        on_delete=models.CASCADE,
        related_name="consequences",
    )
    consequence = models.ForeignKey(
        CONSEQUENCE_MODEL,
        on_delete=models.CASCADE,
        related_name="approach_consequences",
    )
    resolution_type = models.CharField(
        max_length=20,
        choices=ResolutionType.choices,
        blank=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["approach", "consequence"],
                name="approach_consequence_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.approach}: {self.consequence.label}"


# ---------------------------------------------------------------------------
# Situation system
# ---------------------------------------------------------------------------


class SituationTemplate(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A reusable collection of Challenges that form a coherent scenario.

    GMs place Situations; the system generates player options automatically
    based on the Challenges' Properties and the characters' Capabilities.
    """

    name = models.CharField(max_length=100, unique=True)
    description_template = models.TextField(blank=True)
    challenges = models.ManyToManyField(
        ChallengeTemplate,
        through="SituationChallengeLink",
        related_name="situation_templates",
    )
    category = models.ForeignKey(
        ChallengeCategory,
        on_delete=models.CASCADE,
        related_name="situation_templates",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name

    @cached_property
    def cached_challenge_links(self) -> list["SituationChallengeLink"]:
        """Challenge links. Supports Prefetch(to_attr=)."""
        return list(self.challenge_links.select_related("challenge_template"))


class SituationChallengeLink(NaturalKeyMixin, SharedMemoryModel):
    """Through-table linking Challenges to Situations with ordering.

    NK is (situation_template, challenge_template) — the pre-existing
    ``situation_challenge_unique`` constraint already enforces exactly that, so
    registering the link in ``CONTENT_MODELS`` (#2865) needed no new DB constraint.
    """

    situation_template = models.ForeignKey(
        SituationTemplate,
        on_delete=models.CASCADE,
        related_name="challenge_links",
    )
    challenge_template = models.ForeignKey(
        ChallengeTemplate,
        on_delete=models.CASCADE,
        related_name="situation_links",
    )
    target_object_name = models.CharField(
        max_length=100,
        help_text=(
            "Display name for the ObjectDB instantiate_situation creates to embody "
            "this challenge (e.g. 'the locked door'). Player-visible via "
            "ChallengeInstanceSerializer.target_object_name."
        ),
    )
    display_order = models.PositiveIntegerField(default=0)

    objects = NaturalKeyManager()

    class Meta:
        ordering = ["display_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["situation_template", "challenge_template"],
                name="situation_challenge_unique",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["situation_template", "challenge_template"]
        dependencies = ["arxii.SituationTemplate", _CHALLENGE_TEMPLATE_MODEL]

    def __str__(self) -> str:
        return f"{self.situation_template.name} → {self.challenge_template.name}"


class SituationTrapLink(NaturalKeyMixin, SharedMemoryModel):
    """Authored trap blueprint carried by a SituationTemplate.

    Instantiated into a real ``room_features.Trap`` row by
    ``instantiate_situation``. Carries only authorable fields — no
    ``is_armed``/``detected_by`` (always fresh per instantiated Trap), no
    ``position`` (traps minted from a link are always room-wide): traps are
    independent hazards, not a sequenced chain.

    NK is (situation_template, name). Unlike its challenge sibling this link had
    no uniqueness of its own, so registering it in ``CONTENT_MODELS`` (#2865)
    added the ``situation_trap_link_unique_name`` constraint the natural key
    needs — two identically-named traps on one situation were never meaningful
    (``instantiate_situation`` would mint two indistinguishable Trap rows).
    """

    situation_template = models.ForeignKey(
        SituationTemplate,
        on_delete=models.CASCADE,
        related_name="trap_links",
    )
    name = models.CharField(max_length=100)
    consequence_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        related_name="situation_trap_links",
    )
    detect_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        related_name="detect_situation_traps",
    )
    disarm_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        related_name="disarm_situation_traps",
    )
    detect_difficulty_level = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Authored as a level (0 = no difficulty): the roll meets that level's baseline."
        ),
    )
    disarm_difficulty_level = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Authored as a level (0 = no difficulty): the roll meets that level's baseline."
        ),
    )
    is_hidden = models.BooleanField(default=True)

    objects = NaturalKeyManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["situation_template", "name"],
                name="situation_trap_link_unique_name",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["situation_template", "name"]
        dependencies = ["arxii.SituationTemplate"]

    def __str__(self) -> str:
        return f"{self.situation_template.name} — trap: {self.name}"


class SituationInstance(SharedMemoryModel):
    """A live Situation placed at a location, possibly tied to a scene."""

    template = models.ForeignKey(
        SituationTemplate,
        on_delete=models.CASCADE,
        related_name="instances",
    )
    # ObjectDB by design (#2608)  noqa: OBJECTDB_FIELD
    # A Situation may be placed at any object, not only a profiled Room.
    # `instantiate_situation` requires a RoomProfile ONLY
    # when the template carries trap links (Trap.room_profile needs one); a
    # challenge-only situation at a bare object is supported and test-pinned
    # (test_location_without_room_profile_is_fine_when_only_challenges).
    location = models.ForeignKey(
        OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        related_name="situation_instances",
    )
    template_variables = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        "accounts.AccountDB",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_situations",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="situation_instances",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.template.name} at {self.location.db_key}"


class ChallengeInstance(PopsParentRowsMixin, SharedMemoryModel):
    """A live Challenge at a location, optionally part of a SituationInstance."""

    # The ``cached_challenge_instances`` list of the object it stands at (#5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("location", "cached_challenge_instances")
    ]

    situation_instance = models.ForeignKey(
        SituationInstance,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="challenge_instances",
    )
    template = models.ForeignKey(
        ChallengeTemplate,
        on_delete=models.CASCADE,
        related_name="instances",
    )
    # ObjectDB by design (#2608)  noqa: OBJECTDB_FIELD
    # Sibling of SituationInstance.location — a
    # ChallengeInstance explicitly does NOT require a RoomProfile (see
    # `instantiate_situation`'s docstring), so it can sit at a bare object.
    location = models.ForeignKey(
        OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        related_name="challenge_instances",
    )
    # ObjectDB by design (#2608)  noqa: OBJECTDB_FIELD
    # The authored prop embodying the challenge — a door, a rope, a rockfall.
    target_object = models.ForeignKey(
        OBJECTDB_MODEL,
        on_delete=models.CASCADE,
        related_name="challenge_target_instances",
        help_text="The object embodying this challenge in the world.",
    )
    is_active = models.BooleanField(default=True)
    is_revealed = models.BooleanField(default=True)
    severity_adjustment_tenths = models.SmallIntegerField(
        default=0,
        help_text=(
            "Signed one-band shift a GM applied when placing this challenge (#2865), in "
            "tenths of one level's width at the template's level. Folded into the template's "
            "severity level at resolution. Constrained to exactly one band either way, never "
            "an arbitrary offset."
        ),
    )
    adjustment_reason = models.CharField(
        max_length=200,
        blank=True,
        help_text=(
            "Why the GM shifted the band. Required whenever severity_adjustment_tenths is "
            "non-zero, and GM-facing only — never surfaced to players."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    severity_adjustment_tenths__in=[
                        -DIFFICULTY_BAND_SHIFT_TENTHS,
                        0,
                        DIFFICULTY_BAND_SHIFT_TENTHS,
                    ]
                ),
                name="challenge_instance_adjustment_one_band",
            ),
            models.CheckConstraint(
                condition=models.Q(severity_adjustment_tenths=0) | ~models.Q(adjustment_reason=""),
                name="challenge_instance_adjustment_needs_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.template.name} at {self.location.db_key}"

    @property
    def effective_severity(self) -> int:
        """Authored severity level's baseline plus this instance's GM band shift, in points.

        The single reader of ``severity_adjustment_tenths`` — every resolution path takes its
        ``target_difficulty`` from here so a placed challenge and a situation-minted one
        cannot drift apart. The shift is tenths of one level's width at the template's level.
        A caller reading many instances uses :meth:`severity_points` with one loaded
        ``DifficultyTables`` instead.
        """
        return self.severity_points()

    def severity_points(self, tables: "DifficultyTables | None" = None) -> int:
        """``effective_severity`` reading the baseline and tier rows from ``tables`` (#5093)."""
        from world.checks.services import (  # noqa: PLC0415
            difficulty_points,
            difficulty_step_points,
        )

        level = self.template.severity_level
        return difficulty_points(level, tables) + difficulty_step_points(
            self.severity_adjustment_tenths, level, tables
        )


class CharacterChallengeRecord(SharedMemoryModel):
    """Records a character's resolution of a specific Challenge instance."""

    character = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="challenge_records",
    )
    challenge_instance = models.ForeignKey(
        ChallengeInstance,
        on_delete=models.CASCADE,
        related_name="character_records",
    )
    approach = models.ForeignKey(
        ChallengeApproach,
        on_delete=models.CASCADE,
        related_name="character_records",
    )
    outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="challenge_records",
    )
    consequence = models.ForeignKey(
        CONSEQUENCE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="challenge_records",
    )
    resolved_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.character.db_key} resolved {self.challenge_instance}"


class ContextConsequencePool(SharedMemoryModel):
    """Links a ConsequencePool to a Property for environmental consequences.

    Rider mode (check_type=null): fires alongside player-initiated actions,
    sharing the action's check result.
    Reactive mode (check_type set): fires without player action using its
    own check type (traps, hazards, environmental effects).
    """

    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="context_consequence_pools",
    )
    consequence_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_MODEL,
        on_delete=models.PROTECT,
        related_name="context_attachments",
    )
    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="context_consequence_pools",
        help_text="If set, pool can fire reactively without player action.",
    )
    description = models.TextField(
        blank=True,
        help_text="GM-facing note about this context pool.",
    )

    class Meta:
        verbose_name = "Context Consequence Pool"
        verbose_name_plural = "Context Consequence Pools"
        constraints = [
            models.UniqueConstraint(
                fields=["property", "consequence_pool"],
                name="unique_property_consequence_pool",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.property.name} → {self.consequence_pool.name}"


class AestheticAxisConfig(SharedMemoryModel):
    """Singleton (pk=1) tuning the aesthetic-axis coherence walk (#546).

    Real columns, no JSON. Lazy-created by ``get_aesthetic_config()``; consume
    via that getter rather than direct ORM access.
    """

    objects = ArxSharedMemoryManager()

    base_magnitude = models.PositiveIntegerField(
        default=5,
        help_text="Base bonus (integer) awarded per matched style facet during the coherence walk.",
    )
    full_combination_bonus = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.50"),
        help_text=(
            "Multiplier applied when a resonance's FULL bound style-set is worn. "
            "e.g. 1.50 = 50 %% bonus on top of the summed base magnitudes."
        ),
    )
    perception_multiplier = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("2.00"),
        help_text="Max coherence amplification at full perception breadth.",
    )
    perception_breadth_cap = models.PositiveSmallIntegerField(
        default=5,
        help_text=(
            "Distinct STYLE_PRESENTATION endorsers at which perception amplification saturates."
        ),
    )

    def __str__(self) -> str:
        return "AestheticAxisConfig"  # noqa: STRING_LITERAL - display literal, not an identifier


from world.mechanics.engagement import CharacterEngagement  # noqa: F401, E402
