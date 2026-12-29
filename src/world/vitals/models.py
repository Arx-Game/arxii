"""Models for the vitals system."""

from decimal import Decimal
from typing import ClassVar

from django.core.validators import MinValueValidator
from django.db import models

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.table_cache import TableCachedModel
from evennia_extensions.cached_property import PopsParentRowsMixin
from world.vitals.constants import (
    AGING_DEATH_WINDOW_IC_DAYS,
    AGING_DIFFICULTY_PER_YEAR_TENTHS,
    AGING_FLOOR_FRACTION,
    AUTO_RETIRE_DAYS,
    DEATH_BASE_DIFFICULTY_LEVEL,
    DEATH_SCALING_PER_PERCENT_TENTHS,
    FRAILTY_FAIL_SEVERITY,
    FRAILTY_PARTIAL_SEVERITY,
    KNOCKOUT_BASE_DIFFICULTY_LEVEL,
    KNOCKOUT_SCALING_PER_PERCENT_TENTHS,
    WAKE_BASE_DIFFICULTY_LEVEL,
    WAKE_EASE_PER_ROUND_TENTHS,
    WAKE_GUARANTEED_ROUNDS,
    WAKE_SCALING_PER_PERCENT_TENTHS,
    WOUND_BASE_DIFFICULTY_LEVEL,
    WOUND_DESCRIPTIONS,
    WOUND_SCALING_PER_PERCENT_TENTHS,
    CharacterLifeState,
    WoundKind,
)

# Cross-app FK string for the consequence pool model, referenced by several
# fields below. Centralized to avoid the duplicated-literal SonarCloud smell
# (python:S1192).
_CONSEQUENCE_POOL_FK = "arxii.ConsequencePool"
_CHARACTER_SHEET_FK = "arxii.CharacterSheet"

_ENEMY_HEALTH_HELP = (
    "Health of an enemy of this tier at this level, before the scene's risk and a large party "
    "change it. Blank uses the tier's base health."
)


class CharacterVitals(PopsParentRowsMixin, SharedMemoryModel):
    """Persistent character mortality and health tracking.

    Tracks the character's mortality marker (life_state: alive/dead) and health
    independently of any specific combat encounter. Consciousness and dying are
    modeled as conditions (Unconscious, Bleeding Out), not vitals fields. Combat
    reads and writes health directly on this model.
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("character_sheet", "cached_vitals")]

    character_sheet = models.OneToOneField(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="vitals",
    )
    died_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the character died (permanent death).",
    )
    died_in_scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deaths",
        help_text=(
            "Scene active at the body's location when the character died; bounds the "
            "ghost emit window and death-kudos eligibility. Null for offscreen deaths."
        ),
    )
    retired_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When the dead character was released (player retire, staff force, or "
            "auto-retire). Set = the character can no longer be puppeted."
        ),
    )
    health = models.IntegerField(
        default=0,
        help_text="Current health points.",
    )
    max_health = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Maximum health points. Derived as base_max_health + thread-derived "
            "VITAL_BONUS MAX_HEALTH addend by recompute_max_health."
        ),
    )
    base_max_health = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Authored fixed base override; null = derive from level/stamina/role (see services).",  # noqa: E501
    )
    life_state = models.CharField(
        max_length=10,
        choices=CharacterLifeState.choices,
        default=CharacterLifeState.ALIVE,
        help_text="Mortality axis. Consciousness/dying are conditions, not vitals.",
    )
    aging_death_ic_deadline = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "IC datetime at which old-age death resolves (#2756). Stamped when "
            "Frailty drives max health through the aging floor; the death sweep "
            "resolves it via _mark_dead once get_ic_now() passes it. Null = not "
            "in the dying window."
        ),
    )
    death_deferred_pending = models.BooleanField(
        default=False,
        help_text=(
            "Set when CHARACTER_KILLED is suppressed by an active death_deferred condition. "
            "Cleared and CHARACTER_KILLED is emitted when that condition expires."
        ),
    )
    death_certain_pending = models.BooleanField(
        default=False,
        help_text=(
            "#4098: Soulfray made this character's death certain while a death_deferred "
            "condition (Audere, Audere Majora) held. The death applies when the last such "
            "condition ends at encounter cleanup. Distinct from death_deferred_pending, "
            "which only defers a CHARACTER_KILLED event."
        ),
    )

    def __str__(self) -> str:
        return f"{self.character_sheet} ({self.get_life_state_display()})"

    @property
    def health_percentage(self) -> float:
        """Return health as a fraction of max_health, clamped to [0.0, 1.0]."""
        if self.max_health == 0:
            return 0.0
        return max(0.0, self.health / self.max_health)

    @property
    def wound_description(self) -> str:
        """Human-readable wound severity based on current health percentage."""
        pct = self.health_percentage
        for threshold, description in WOUND_DESCRIPTIONS:
            if pct >= threshold:
                return description
        return WOUND_DESCRIPTIONS[-1][1]


class LevelHealth(TableCachedModel, SharedMemoryModel):
    """The health staff set by hand for one level: a character's and an enemy's by tier (#6078).

    A blank cell, or a level with no row, leaves that health to the older calculation: a
    character's ``ClassStageHealthRate`` rows, an enemy's ``OpponentTierTemplate.base_health``
    grown by the party's average level. Read through ``health_at_level``.
    """

    level = models.PositiveSmallIntegerField(unique=True, validators=[MinValueValidator(1)])
    character = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Health a character has from her level. Stamina, vows and threads add to it. "
        "Blank uses the class health rates.",
    )
    mook = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], help_text=_ENEMY_HEALTH_HELP
    )
    elite = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], help_text=_ENEMY_HEALTH_HELP
    )
    boss = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], help_text=_ENEMY_HEALTH_HELP
    )

    class Meta:
        ordering = ["level"]
        verbose_name = "Health by level"
        verbose_name_plural = "Health by level"

    def __str__(self) -> str:
        return f"Health at level {self.level}"


class VitalsConsequenceConfig(SharedMemoryModel):
    """Singleton (pk=1): global knockout pool + default wound/death pools used
    when a DamageType doesn't specify its own. Authored via admin."""

    objects = ArxSharedMemoryManager()

    knockout_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Global knockout consequence pool (damage-type-agnostic).",
    )
    default_wound_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Fallback permanent-wound pool when DamageType.wound_pool is null.",
    )
    default_death_pool = models.ForeignKey(
        _CONSEQUENCE_POOL_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Fallback death pool when DamageType.death_pool is null.",
    )
    physical_damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The damage type that untyped damage is (#4742). Set to Physical. "
            "Code finds the Physical row through this field, never by its name."
        ),
    )
    # ------------------------------------------------------------------
    # Acute-peril conditions (#4739): code finds these rows here, never by name.
    # ------------------------------------------------------------------

    bleed_out_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The condition template that IS Bleeding Out. A downed character bleeds out "
            "through this row, and the hold and rescue rules find it here. The Required "
            "content dashboard flags it unset."
        ),
    )
    plummeting_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The condition template that IS Plummeting. A falling character carries it "
            "until impact. The Required content dashboard flags it unset."
        ),
    )
    surrounded_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The condition template that IS Surrounded. A battle participant cut off "
            "from their allies gets it. The Required content dashboard flags it unset."
        ),
    )

    # ------------------------------------------------------------------
    # Survivability difficulty tuning — authored here, read by services.py
    # ------------------------------------------------------------------

    knockout_base_difficulty_level = models.PositiveSmallIntegerField(
        default=KNOCKOUT_BASE_DIFFICULTY_LEVEL,
        verbose_name="Knockout: levels above the scene",
    )
    knockout_scaling_per_percent_tenths = models.PositiveIntegerField(
        default=KNOCKOUT_SCALING_PER_PERCENT_TENTHS,
        help_text=(
            "Additional difficulty added per percentage point health falls below the "
            "20% threshold. Authored in tenths of one level's width."
        ),
    )
    death_base_difficulty_level = models.PositiveSmallIntegerField(
        default=DEATH_BASE_DIFFICULTY_LEVEL,
        verbose_name="Death: levels above the scene",
        help_text="0 means the scene's level. The same holds on the three rows below.",
    )
    death_scaling_per_percent_tenths = models.PositiveIntegerField(
        default=DEATH_SCALING_PER_PERCENT_TENTHS,
        help_text=(
            "Additional difficulty added per percentage point health is below 0%. "
            "Authored in tenths of one level's width."
        ),
    )
    wound_base_difficulty_level = models.PositiveSmallIntegerField(
        default=WOUND_BASE_DIFFICULTY_LEVEL,
        verbose_name="Wound: levels above the scene",
    )
    wound_scaling_per_percent_tenths = models.PositiveIntegerField(
        default=WOUND_SCALING_PER_PERCENT_TENTHS,
        help_text=(
            "Additional difficulty added per percentage point damage exceeds the 50% "
            "threshold. Authored in tenths of one level's width."
        ),
    )

    stamina_to_health_weight = models.PositiveSmallIntegerField(
        default=3,
        help_text="Health per point of Stamina contributed to base_max_health.",
    )

    # ------------------------------------------------------------------
    # Old-age decline tuning (#2756) — all PLACEHOLDER values
    # ------------------------------------------------------------------

    aging_difficulty_per_year_tenths = models.PositiveIntegerField(
        default=AGING_DIFFICULTY_PER_YEAR_TENTHS,
        help_text=(
            "Aging-check difficulty points per year of biological age past the species "
            "decline_start_age. Authored in tenths of one level's width."
        ),
    )
    frailty_fail_severity = models.PositiveSmallIntegerField(
        default=FRAILTY_FAIL_SEVERITY,
        help_text="Frailty severity gained on a failed aging check.",
    )
    frailty_partial_severity = models.PositiveSmallIntegerField(
        default=FRAILTY_PARTIAL_SEVERITY,
        help_text="Frailty severity gained on a partial-success aging check.",
    )
    aging_floor_fraction = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        default=Decimal(AGING_FLOOR_FRACTION),
        help_text=(
            "Fraction of base max health at which age-bled max health tips the "
            "character into the dying window."
        ),
    )
    aging_death_window_ic_days = models.PositiveIntegerField(
        default=AGING_DEATH_WINDOW_IC_DAYS,
        help_text=(
            "IC days between the dying-window notification and death resolving "
            "— the deathbed-scene grace period."
        ),
    )

    # ------------------------------------------------------------------
    # Wake arc (unconscious recovery) tuning (#2287)
    # ------------------------------------------------------------------

    wake_base_difficulty_level = models.PositiveSmallIntegerField(
        default=WAKE_BASE_DIFFICULTY_LEVEL,
        verbose_name="Waking: levels above the scene",
    )
    wake_scaling_per_percent_tenths = models.PositiveIntegerField(
        default=WAKE_SCALING_PER_PERCENT_TENTHS,
        help_text=(
            "Additional wake difficulty per percentage point of missing health. "
            "Authored in tenths of one level's width."
        ),
    )
    wake_ease_per_round_tenths = models.PositiveIntegerField(
        default=WAKE_EASE_PER_ROUND_TENTHS,
        help_text=(
            "Wake difficulty eased per round spent unconscious. Authored in tenths of "
            "one level's width."
        ),
    )
    wake_guaranteed_rounds = models.PositiveIntegerField(
        default=WAKE_GUARANTEED_ROUNDS,
        help_text=(
            "Rounds until an unconscious character is guaranteed to wake "
            "(converted to a wall-clock deadline out of combat)."
        ),
    )

    # ------------------------------------------------------------------
    # Death off-ramp tuning (#2287)
    # ------------------------------------------------------------------

    auto_retire_days = models.PositiveIntegerField(
        default=AUTO_RETIRE_DAYS,
        help_text="Days after death before a dead character is auto-retired.",
    )
    death_condolence_body = models.TextField(
        blank=True,
        default="",
        help_text=(
            "OOC message delivered to the player at the moment of death. "
            "Admin-editable; seeded with a PLACEHOLDER paragraph."
        ),
    )

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"VitalsConsequenceConfig(pk={self.pk})"


class Wound(SharedMemoryModel):
    """One injury a heal can mend: a major wound or one round's minor wound (#5436).

    A wound is its own record (ADR-5436), not a property of a condition. A major
    wound is one blow that reached the major-wound threshold; it links to the
    wound condition the wound check applied, or to nothing when the check passed.
    A minor wound holds one character's damage below that threshold in one round of
    one fight, and never has a condition. FK direction is specific->general
    (ADR-0010): this is vitals bookkeeping pointing at the conditions primitive.

    ``damage_taken`` is the size of the wound. ``health_mended_total`` is the running
    sum every ``mend_wound()`` call has ever restored on this wound, across every
    healer. Each mend may raise it to at most its own fraction of ``damage_taken``
    (a technique's authored ``mend_cap_fraction``, or first aid's
    ``FIRST_AID_MEND_FRACTION``, #4600), so it never passes the highest fraction any
    mend used, and never ``NEVER_TO_FULL_FRACTION * damage_taken`` (the attrition
    invariant, ADR-0156). The per-healer "one tending each" bound lives one layer up,
    on ``TreatmentAttempt``'s partial UniqueConstraint.
    """

    character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="wounds",
        help_text="The wounded character.",
    )
    kind = models.CharField(
        max_length=10,
        choices=WoundKind.choices,
        help_text=(
            "Major: one blow at or past the major-wound threshold. Minor: one round's "
            "damage below that threshold."
        ),
    )
    condition_instance = models.ForeignKey(
        "arxii.ConditionInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="wounds",
        help_text=(
            "The wound condition the wound check applied. Blank for a minor wound, for a "
            "major wound whose check passed, and after the condition is cured or expires."
        ),
    )
    damage_taken = models.PositiveIntegerField(
        help_text="The size of the wound (the mend-cap basis).",
    )
    health_mended_total = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Running total ever mended on this wound across every healer. "
            "Capped at NEVER_TO_FULL_FRACTION x damage_taken by mend_wound()."
        ),
    )
    created_encounter = models.ForeignKey(
        "arxii.CombatEncounter",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The fight this wound landed in, if it landed in one. A mend in the same fight "
            "can close less of it the more rounds have passed."
        ),
    )
    created_round = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The round of that fight the wound landed in. Blank means the wound did not "
            "land in a fight, so its healable limit never shrinks."
        ),
    )
    source_affinity = models.ForeignKey(
        "arxii.Affinity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The affinity of what caused this wound: the damage type's resonance affinity, "
            "else the attacker's. Blank when nothing named one."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # The table keeps the name it had as Wound, so the rename moves no rows.
        db_table = "arxii_wounddetails"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["character_sheet", "created_encounter", "created_round"],
                condition=models.Q(kind=WoundKind.MINOR),
                name="unique_minor_wound_per_sheet_fight_round",
            ),
        ]

    def __str__(self) -> str:
        return f"Wound({self.kind}, damage={self.damage_taken}, round={self.created_round})"


class CarriedBody(PopsParentRowsMixin, SharedMemoryModel):
    """One character carrying another's unconscious (or dead) body (#2852).

    Exists only while the carry holds: created by ``pick_up_body``, deleted by
    ``set_down_body`` or automatically when the carried character can act
    again. The carrier's movement brings the carried along (see the
    ``at_post_move`` hook on the character typeclass — companion-follow
    precedent). One carry per carrier and per carried at a time.

    Every write drops the carrier sheet's ``cached_carried_bodies`` list, which every
    step reads (#5557).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("carrier", "cached_carried_bodies")]

    carrier = models.OneToOneField(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="carrying_body",
        help_text="The character doing the carrying.",
    )
    carried = models.OneToOneField(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="carried_by",
        help_text="The character being carried.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ArxSharedMemoryManager()

    class Meta:
        verbose_name = "Carried Body"
        verbose_name_plural = "Carried Bodies"

    def __str__(self) -> str:
        return f"{self.carrier} carrying {self.carried}"
