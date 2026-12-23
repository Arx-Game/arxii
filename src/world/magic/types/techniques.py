from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from actions.models import ConsequencePool
    from actions.types import WeightedConsequence
    from world.checks.models import Consequence
    from world.checks.types import CheckResult
    from world.conditions.models import ConditionStage
    from world.magic.constants import LossRisk, PlaceStage
    from world.magic.models import KindledStrengthTier, Resonance, Restriction, Technique
    from world.magic.types.burn import SafeAmount
    from world.magic.types.drift import FocusOutcome
    from world.magic.types.place_conditions import PlaceResist
    from world.magic.types.pull import PowerPart
    from world.magic.types.substance import SubstanceConjuring
    from world.mechanics.types import AppliedEffect


@dataclass
class RuntimeTechniqueStats:
    """Runtime intensity and control after combining all modifier streams.

    Produced by combining:
    - Technique base values (intensity, control)
    - Identity modifiers (CharacterModifier targeting technique_stat category)
    - Process modifiers (CharacterEngagement.intensity_modifier / control_modifier)
    - Social safety bonus (+10 control when character is not engaged)
    - IntensityTier control modifier (a bonus, never a penalty, by final runtime intensity)
    """

    intensity: int
    control: int
    #: The part of ``intensity`` her identity modifiers give. It makes the cast stronger, so
    #: it raises the cast's damage and healing levels too (#5671).
    identity_intensity: int = 0
    #: The part her engagement gives, Fury's among it. It counts the same way, unless the
    #: engagement is a fight's own: ``fight_intensity_level_terms`` counts that one.
    process_intensity: int = 0


@dataclass
class AnimaCostResult:
    """Result of calculating effective anima cost."""

    base_cost: int
    effective_cost: int
    control_delta: int
    current_anima: int
    deficit: int  # 0 if no overburn
    # The cost before a non-lethal clamp to her anima. Equal to ``effective_cost`` unless set.
    requested_cost: int | None = None

    @property
    def cost_before_clamp(self) -> int:
        """What the cast asks of her pool, before a non-lethal fight caps it at her anima."""
        return self.effective_cost if self.requested_cost is None else self.requested_cost

    @property
    def is_overburn(self) -> bool:
        return self.deficit > 0


@dataclass
class SoulfrayWarning:
    """Warning information for the safety checkpoint: the Soulfray stage a cast leaves her in.

    ``anima_shortfall`` is the anima the cast costs beyond what she has (#5397); 0 means the
    warning only names the stage she is already in.
    """

    stage_name: str
    stage_description: str
    has_death_risk: bool
    anima_shortfall: int = 0
    # How dire the stage's risk of losing the character reads (#5424); None when the stage
    # holds no row that can lose her or the context is not lethal.
    loss_risk: LossRisk | None = None

    @property
    def shortfall_line(self) -> str:
        """The one sentence every surface shows when the cast costs more anima than she has.

        Empty when the warning only names the stage she is already in.
        """
        if self.anima_shortfall <= 0:
            return ""
        return (
            f"This costs {self.anima_shortfall} more anima than you have, "
            f"so it will leave you in {self.stage_name}."
        )

    @property
    def summary_text(self) -> str:
        """The shortfall, the stage description and the loss risk, as one run of sentences."""
        parts = (self.shortfall_line, self.stage_description, self.loss_risk_line)
        return " ".join(part for part in parts if part)

    @property
    def loss_risk_line(self) -> str:
        """The one line every surface shows for the risk of losing the character.

        Empty when the stage holds no row that can lose her.
        """
        if self.loss_risk is None:
            return ""
        return str(self.loss_risk.label)


@dataclass(frozen=True)
class SoulfrayStageSummary:
    """One Soulfray stage as the resilience roll sees it (#4089).

    ``consequences`` are the pool's effective rows (parent merged, exclusions
    and reweights honoured, ``actions.services.merge_pool_entries``);
    ``shared_consequence_ids`` are the ones that come from the parent pool.
    Derived on read and never stored, so the Required-content panel, the
    Soulfray Stage Builder and the game's own cap all read the same thing.
    """

    stage: ConditionStage
    pool: ConsequencePool | None
    consequences: tuple[WeightedConsequence, ...]
    shared_consequence_ids: frozenset[int]

    @property
    def consequence_count(self) -> int:
        return len(self.consequences)

    @property
    def can_kill(self) -> bool:
        return any(wc.character_loss for wc in self.consequences)


@dataclass(frozen=True)
class SoulfrayReveal:
    """The outcome wheel for one Soulfray stage draw (#4089).

    ``check_result`` is the resilience roll with its resolved success level. ``rows`` is
    the stage pool's rows and ``selected`` is the row the draw selected. ``hidden_ids``
    holds the ids of the rows whose condition has not been discovered yet.
    """

    title: str
    check_result: CheckResult
    rows: tuple[WeightedConsequence, ...]
    selected: WeightedConsequence | Consequence
    hidden_ids: frozenset[int]


@dataclass
class SoulfrayResult:
    """Result of Soulfray accumulation in Step 7 of use_technique()."""

    severity_added: int
    stage_name: str | None
    stage_advanced: bool
    resilience_check: CheckResult | None = None
    stage_consequence: AppliedEffect | None = None
    #: The stage draw's outcome wheel, or ``None`` when the drawn tier is routine.
    reveal: SoulfrayReveal | None = None


@dataclass
class MishapResult:
    """Result of resolving a mishap rider."""

    consequence_label: str
    applied_effect_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class ResonanceInvolvement:
    """Per-resonance participation summary for one technique cast.

    Used by the per-cast corruption hook (Task 2/3) to compute corruption
    accrual per resonance.
    """

    resonance: Resonance
    stat_bonus_contribution: int  # share of runtime intensity attributable to this resonance
    # Resonance spent on this cast's thread pulls (the combat round's CombatPull rows, or
    # the non-combat cast pull) plus any resonance burned raw with them (#4736).
    thread_pull_resonance_spent: int
    # Burned points that fell at the pair rate (#4736): an Abyssal caster burning this
    # Celestial or Primal resonance. Valued as Abyssal and accrued at the Abyssal
    # coefficient times CorruptionConfig.hasty_fall_multiplier.
    hasty_fall_points: int = 0


@dataclass(frozen=True)
class CastResonanceOption:
    """One resonance a cast may be worked in, as the cast panel and the combat declaration
    show it (#5231).

    ``is_default`` marks the resonance the cast uses when none is named. ``kindled_strength``
    is the strength row she is kindled at in this resonance now, or None, and ``reasons`` are
    its player-word lines (already masked by persona). ``stronger`` marks the one option whose
    kindled cast power is the highest and above the default's, and ``adds_corruption`` that
    working a cast in it adds corruption (its affinity's coefficient is above 0).
    ``place_hints`` are the lines about a place that tests casts of its affinity here (#3771),
    empty when none does, and ``place_hint_stage`` the stage they speak about, the worst
    first. No tuning number is held here: the strength is sent as the word staff wrote for
    it.
    """

    resonance: Resonance
    is_default: bool
    kindled_strength: KindledStrengthTier | None
    reasons: tuple[str, ...]
    stronger: bool
    adds_corruption: bool
    place_hints: tuple[str, ...] = ()
    place_hint_stage: PlaceStage | None = None


@dataclass
class TechniqueUseResult:
    """Complete result of using a technique."""

    anima_cost: AnimaCostResult
    confirmed: bool = True  # False if player cancelled at checkpoint
    resolution_result: object | None = None  # ChallengeResolutionResult, etc.
    mishap: MishapResult | None = None
    soulfray_result: SoulfrayResult | None = None
    soulfray_warning: SoulfrayWarning | None = None
    technique: Technique | None = None  # The cast technique
    was_deficit: bool = False  # True if the cast triggered anima overburn
    was_mishap: bool = False  # True if a mishap rider was applied
    was_audere: bool = False  # True if the character was in Audere during the cast
    resonance_involvements: tuple[ResonanceInvolvement, ...] = ()
    corruption_summary: object | None = None  # Placeholder for Task 3 CorruptionAccrualSummary
    #: The burn's power in the cast (its strain units, no curve), 0 with no burn (#5424).
    strain_power_bonus: int = 0
    #: The PRICE this cast paid (#4099), or ``None`` when it paid none: no price on
    #: the hold, or a consumed component the caster did not carry. Every narration
    #: seam reads this, never the hold, so a clause appears only for a paid price.
    price_paid: Restriction | None = None
    #: The cast's runtime intensity, so a combat rider can judge an impressive cast (#4147).
    runtime_intensity: int = 0
    #: #5125: what conjuring her gift's substance (to Trace) spent and did on this cast.
    substance_conjuring: SubstanceConjuring | None = None
    #: #5123: the focus roll an unsettled caster made on this cast, or ``None`` when she
    #: was settled (no roll). Its ``lines`` are what telnet printed; the web cast result
    #: carries the same sentences.
    focus: FocusOutcome | None = None
    #: #5308: what the cast resonance's affinity check made the cast's pull and kindled power
    #: worth, as affinity id to percent. Empty when no check rolled for this cast; a caller
    #: that tells the caster reads it through ``worth_clause``.
    worth_by_affinity: Mapping[int, int] = field(default_factory=dict)
    #: #5347: the safe amount of the Abyss for this cast and the surplus past it, or ``None``
    #: when the cast burned nothing. ``containment_lines`` are the sentences telnet printed
    #: about the surplus (how far past safe, then what each infection did); the web cast
    #: result carries the same ones.
    safe: SafeAmount | None = None
    containment_lines: tuple[str, ...] = ()
    #: #5347: the name of the outcome tier the cast's containment roll landed in ("Partial
    #: Success"), empty when the cast had no surplus or no containment roll was made.
    containment_outcome: str = ""
    #: #5347: the cast's power as rows, one per part ("Technique 18", "Pull +4", "Burned Cruelty
    #: +10", "Abyssal edge +3") that add up to ``power_total``; the web cast result carries
    #: them and telnet prints one line each.
    power_parts: tuple[PowerPart, ...] = ()
    power_total: int = 0
    #: #3771: the resists this cast rolled against a place that tests casts, one for each
    #: tested affinity; empty when nothing rolled. Each one's ``lines`` were sent to the
    #: caster, and the web result of a cast that went off carries the same sentences. A cast
    #: a pre-cast trigger cancelled keeps them here, but the web response of a stopped cast
    #: carries no result, so the caster has only the sent lines.
    place_resists: tuple[PlaceResist, ...] = ()
