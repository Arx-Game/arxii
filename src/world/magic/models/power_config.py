"""Power derivation tuning config singleton (#637)."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.magic.constants import StandingCapMode

_COVENANT_ROLE_BLEND_CONFIG_LABEL = "Covenant Role Blend Config"


class LevelPowerConfig(SharedMemoryModel):
    """Staff-tunable singleton controlling how character and technique level feed into power.

    Zero values (the default) disable the term entirely. Access via
    ``get_level_power_config()`` in ``services/power_terms.py``.
    """

    character_level_bonus = models.IntegerField(
        default=0,
        help_text="Flat power added per point of the caster's current character level.",
    )
    technique_level_bonus = models.IntegerField(
        default=0,
        help_text="Flat power added per point of the technique's level.",
    )

    class Meta:
        verbose_name = "Level Power Config"
        verbose_name_plural = "Level Power Configs"

    def __str__(self) -> str:
        return (
            f"LevelPowerConfig(char×{self.character_level_bonus},"
            f" tech×{self.technique_level_bonus})"
        )


class AuraPowerConfig(SharedMemoryModel):
    """Staff-tunable singleton controlling how aura feeds into power (#768).

    Two axes; zero values (the default) disable each axis. Access via
    ``get_aura_power_config()`` in ``services/power_terms.py``.
    """

    affinity_alignment_bonus = models.IntegerField(
        default=0,
        help_text=(
            "Power granted at 100% aura in the affinity matching the technique's "
            "resonance(s); contributes proportionally (aura_pct/100 x this)."
        ),
    )
    resonance_standing_bonus = models.IntegerField(
        default=0,
        help_text=(
            "Power per point of CharacterResonance.lifetime_earned in the "
            "technique's resonance(s) ('aura farming' - standing earned from "
            "scene reactions). Uses lifetime_earned, not spendable balance."
        ),
    )
    affinity_edge_percent = models.PositiveSmallIntegerField(
        default=25,
        help_text=(
            "Size of an edge before her worth roll scales it. Which affinity beats which "
            "is fixed in code."
        ),
    )
    edge_mitigation_percent_per_skill_point = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "How much a defender's affinity skill shrinks an attacker's edge. 0 means none."
        ),
    )

    class Meta:
        verbose_name = "Aura Power Config"
        verbose_name_plural = "Aura Power Configs"

    def __str__(self) -> str:
        return (
            f"AuraPowerConfig(align={self.affinity_alignment_bonus},"
            f" standing={self.resonance_standing_bonus})"
        )


class StandingCapBand(SharedMemoryModel):
    """Per-character-level cap band for the resonance-standing power term (#853).

    Staff author one row per level threshold. The band with the greatest
    ``min_level`` <= the caster's ``current_level`` sets the cap. HARD clamps to
    ``cap``; SOFT keeps ``diminish_pct`` percent of the excess above ``cap``. No
    bands authored = uncapped (the term stays opt-in).
    """

    min_level = models.PositiveIntegerField(
        unique=True,
        help_text="Lowest character current_level at which this band applies.",
    )
    cap = models.PositiveIntegerField(
        help_text="Cap on the resonance-standing power contribution at this band.",
    )
    mode = models.CharField(
        max_length=4,
        choices=StandingCapMode.choices,
        default=StandingCapMode.HARD,
        help_text="HARD clamps to cap; SOFT diminishes the excess above cap.",
    )
    diminish_pct = models.PositiveIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
        help_text=(
            "SOFT only: percent (0-100) of each point above cap that still "
            "counts. Ignored for HARD."
        ),
    )

    class Meta:
        ordering = ["min_level"]
        verbose_name = "Standing Cap Band"
        verbose_name_plural = "Standing Cap Bands"

    def clean(self) -> None:
        super().clean()
        if self.mode == StandingCapMode.HARD and self.diminish_pct:
            raise ValidationError({"diminish_pct": "diminish_pct must be 0 for HARD bands."})

    def __str__(self) -> str:
        return f"StandingCapBand(L{self.min_level}+, cap={self.cap}, {self.mode})"


class CovenantRoleBlendConfig(SharedMemoryModel):
    """Singleton (pk=1) tuning for the covenant-role blend power term (#2529).

    Baseline bonus = total_thread_level × blend_weight × multiplier_tenths / 10,
    summed over engaged roles. ``multiplier_tenths`` is integer-tenths
    (10 = ×1.0). Lazy-created via ``get_covenant_role_blend_config()`` in
    ``services/power_terms.py``. Tuning frame (#2529 amendment 2): an engaged
    vow's baseline should read as a visibly higher effective tier; Layer 4
    perks target ≈2× this baseline.
    """

    objects = ArxSharedMemoryManager()

    multiplier_tenths = models.PositiveIntegerField(
        default=10,
        help_text="Blend multiplier in integer-tenths (10 = ×1.0).",
    )

    class Meta:
        verbose_name = _COVENANT_ROLE_BLEND_CONFIG_LABEL
        verbose_name_plural = _COVENANT_ROLE_BLEND_CONFIG_LABEL

    def __str__(self) -> str:
        return _COVENANT_ROLE_BLEND_CONFIG_LABEL


class CapabilityPowerConfig(SharedMemoryModel):
    """Staff-tunable singleton controlling how power curves capability magnitude (#2708).

    Capability values live on the ADR-0164 ladder (0 blocked, 5 unimpaired mortal,
    8-12 gifted, 25+ greater supernatural, 100+ mythic). That ladder's tier anchors are
    roughly geometric, so power multiplies a capability rather than adding to it:

        value = base * 2 ** (sensitivity * power / power_per_doubling)

    **No row = the curve is disabled** and every consumer falls back to its pre-#2708
    arithmetic, matching the "zero values disable the term entirely" convention on
    LevelPowerConfig / AuraPowerConfig above. The feature is therefore turned on by
    tuning, not by deploying. Access via ``get_capability_power_config()`` in
    ``services/capability_curve.py``.
    """

    power_per_doubling = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1)],
        help_text=(
            "Power required to double a capability's value. Lower = steeper curve. "
            "At 10, a character at power 30 sits two tiers up the ADR-0164 ladder. "
            "Must be at least 1 (0 would divide by zero)."
        ),
    )
    power_per_level = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1)],
        help_text=(
            "Power required to add one level to a capability. Lower = steeper curve. "
            "At 10, a character at power 30 sits three levels up. Must be at least 1 "
            "(0 would divide by zero)."
        ),
    )

    class Meta:
        verbose_name = "Capability Power Config"
        verbose_name_plural = "Capability Power Configs"

    def __str__(self) -> str:
        return f"CapabilityPowerConfig(doubling every {self.power_per_doubling} power)"
