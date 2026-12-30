"""Type definitions for the check system."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, cast

from world.checks.constants import ROLL_COUNTED_SOURCE_KINDS

if TYPE_CHECKING:
    from collections.abc import Callable

    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext, WeightedConsequence
    from world.assets.models import NPCAsset
    from world.checks.models import CheckType, Consequence
    from world.checks.slide import CheckStanding, RankStep
    from world.combat.models import CombatEncounter
    from world.items.models import ItemInstance
    from world.magic.models import Resonance, Technique, Thread
    from world.mechanics.models import ChallengeApproach, ChallengeInstance
    from world.missions.models import MissionInstance
    from world.scenes.models import Interaction, Persona, Scene
    from world.stories.models import Beat, Story
    from world.traits.models import CheckOutcome, ResultChart, Trait


@dataclass(frozen=True)
class ExtraTraitTerm:
    """A trait a caller adds to one roll, on top of the check type's own traits.

    The engine treats it like an extra ``CheckTypeTrait`` row: the character's value in
    ``trait`` times ``weight`` is converted to points, the trait earns check-based
    development when the roll has an effort level, and the trait counts as involved in the
    check for capability thread pulls. Lets a system (magic, for one) put a skill into a
    check without authoring a ``CheckTypeTrait`` row for every combination.
    """

    trait: Trait
    weight: Decimal


@dataclass
class OutcomeDisplay:
    """Single outcome for frontend roulette display. Used by any check-based system."""

    label: str
    tier_name: str
    weight: int
    is_selected: bool


@dataclass
class CheckResult:
    """Result from a check resolution.

    ``effective_roll`` (the clamped d100 after rollmod) is carried for
    server-side magnitude seams — crafting's quality-luck term (#2886) reads
    it so the SAME roll that picked the outcome band also sets how far above
    or below par the result lands. It is never player-serialized; 0 means
    "no roll happened" (forced test outcomes, defaulted duck-types) and
    contributes no luck.

    ``standing`` (#4601) holds both sides' band positions and the slid chart the roll
    used. ``rank_difference`` is that chart's whole difference. None on hand-built
    results (missions, test doubles).
    """

    check_type: CheckType
    outcome: CheckOutcome | None
    chart: ResultChart | None
    roller_rank: RankStep | None
    target_rank: RankStep | None
    rank_difference: int
    trait_points: int
    aspect_bonus: int
    total_points: int
    specialization_points: int = 0  # #1688 — points from owned specializations (stat+skill+spec)
    capability_points: int = 0  # #2505 — weighted authored CheckTypeCapabilityModifier points
    # #2707, #5093 — level_share x the level's baseline plus its tier bonus, on every check
    level_points: int = 0
    effective_roll: int = 0  # #2886 — the clamped d100; 0 = no roll (forced/duck-typed)
    standing: CheckStanding | None = None  # #4601: band positions and the slide
    # The modifier breakdown the caller gathered for this roll; nothing in the roll reads it.
    breakdown: ModifierBreakdown | None = None

    def with_outcome(self, outcome: CheckOutcome | None) -> CheckResult:
        """Copy the result while replacing only its outcome tier."""
        return cast(CheckResult, replace(self, outcome=outcome))

    def with_breakdown(self, breakdown: ModifierBreakdown | None) -> CheckResult:
        """Copy the result while attaching only the modifier breakdown the caller gathered."""
        copied = copy.copy(self)
        copied.breakdown = breakdown
        return copied

    @property
    def rank_text(self) -> str:
        """The roller's rank with its band position, for example "Expert (rank 3), 67%
        toward Master (rank 4)". Falls back to the bare rank on hand-built results."""
        if self.standing is not None:
            return self.standing.roller.text
        if self.roller_rank is not None:
            from world.checks.slide import rank_label  # noqa: PLC0415

            return rank_label(self.roller_rank)
        return ""

    @property
    def target_rank_text(self) -> str:
        """The target's rank with its number and band position (#4601)."""
        if self.standing is not None:
            return self.standing.target.text
        if self.target_rank is not None:
            from world.checks.slide import rank_label  # noqa: PLC0415

            return rank_label(self.target_rank)
        return ""

    @property
    def standing_text(self) -> str:
        """Roller against target, each with rank number and band position (#4601)."""
        if self.standing is not None:
            return self.standing.summary
        return self.rank_text

    @property
    def outcome_name(self) -> str:
        return str(self.outcome.name) if self.outcome else "Unknown"

    @property
    def success_level(self) -> int:
        return int(self.outcome.success_level) if self.outcome else 0

    @property
    def chart_name(self) -> str:
        return str(self.chart.name) if self.chart else "No Chart Found"


@dataclass
class ResolutionContext:
    """Carries character and typed optional source refs for consequence resolution."""

    character: ObjectDB
    challenge_instance: ChallengeInstance | None = None
    action_context: ActionContext | None = None
    target: ObjectDB | None = None
    source_character: ObjectDB | None = None
    participants: list[Persona] | None = None
    beat: Beat | None = None
    scene: Scene | None = None
    story: Story | None = None
    # The run being resolved, when a mission route fires the consequence — lets
    # mission-aware effects reach run state (e.g. a rescue route freeing the
    # run's ``rescue_target``). None outside the mission-resolution path.
    mission_instance: MissionInstance | None = None
    # The already-resolved graded outcome tier, when the consequence pool is being
    # applied against a known tier rather than a freshly-rolled check (beat auto-wire,
    # mission routes). None when the caller rolls its own check via select_consequence().
    outcome_tier: CheckOutcome | None = None
    # The mission-challenge approach the player declared (#1824) — how they chose
    # to do the thing. Effects read it for act-shape: a Stealth approach makes a
    # LEGEND_AWARD deed concealed (the "do it sneakily" declaration surface).
    chosen_approach: ChallengeApproach | None = None
    # The specific dispatched agent at stake (#2820 tasking). When set,
    # ASSET_STATUS effects transition THIS asset only, not every active asset
    # the resolved target character promotes. None on scene/stake paths.
    npc_asset: NPCAsset | None = None
    # The Interaction the resolving act was recorded against, when the caller
    # already created one before firing this context's consequence pool
    # (#2987, e.g. combat's per-round OUTCOME interaction). LEGEND_AWARD reads
    # this to open a WITNESS reaction window on a public, crime-tagged deed.
    # None when no interaction exists yet at resolution time (e.g. the
    # beat-completion path, whose ResolutionContext also carries scene=None).
    interaction: Interaction | None = None
    # The fight a consequence pool is being applied for (#4599): an aftermath rule or an
    # opponent's aftermath pool. LEGEND_AWARD reads it to price the award as a beat share at
    # the fight's size. None outside a fight.
    encounter: CombatEncounter | None = None
    # The surplus of a cast being resolved (#5347): the Abyss burned past the safe amount, the
    # resonance whose burn reached the most Abyssal points, and the threads the cast pulled.
    # INFECT_FROM_SURPLUS reads them; 0, None and () outside a cast's mishap and Soulfray draws.
    surplus: int = 0
    burned_resonance: Resonance | None = None
    pulled_threads: tuple[Thread, ...] = ()
    # The item whose grant opened the approach being rolled, for a challenge answered with an
    # item (#5350). WEAR_ITEM reads it; None when no item was used.
    used_item: ItemInstance | None = None
    # The technique whose cast is rolling this pool, when the cast can be hidden. A
    # condition that can end in death, laid on somebody else, carries it (#5664), so later lines
    # name the caster only to those who noticed the cast (#5659).
    technique: Technique | None = None
    # Who is behind the harm when it is not the roller: the conjurer of a hazard the
    # roller sets off (#5664). Read only by ``cause_of_harm_to``, so unlike
    # ``source_character`` it names nobody on an effect that cannot kill.
    harm_caused_by: ObjectDB | None = None
    # The level of the lethal hit a "Can kill" result deals (#5664); None is the scene's level.
    hit_level: int | None = None
    # The level the conditions this resolution lays count at (#6100): an item's quality level,
    # or a character's own for a dream or a mishap. None is the level of whoever causes them.
    strength_level: int | None = None
    allow_main_consequences: Callable[[CheckResult], bool] | None = None
    # Where the act happens, when that is not where the roller stands: the shop, for work
    # done for a customer while the crafter is away (#5757).
    place: ObjectDB | None = None

    @property
    def location(self) -> ObjectDB:
        return self.character.location if self.place is None else self.place

    def cause_of_harm_to(
        self,
        target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any effect target
    ) -> ObjectDB | None:
        """Who causes a harm this resolution does to ``target`` (#5664).

        ``source_character`` when set; else ``harm_caused_by`` when set; else the roller
        when the target is somebody else; else None. Who may kill whom reads this
        (ADR-0023, ADR-4418).
        """
        if self.source_character is not None:
            return self.source_character
        if self.harm_caused_by is not None:
            return self.harm_caused_by
        if target is None or target == self.character:
            return None
        return self.character

    @property
    def display_label(self) -> str:
        if self.challenge_instance is not None:
            return self.challenge_instance.template.name
        if self.action_context is not None:
            return str(self.action_context.action)
        msg = "ResolutionContext has no populated source (challenge_instance or action_context)"
        raise ValueError(msg)


@dataclass(frozen=True)
class ModifierContribution:
    """A single modifier with its provenance label and numeric value.

    ``condition_instance_id`` names the ConditionInstance a CONDITION contribution came
    from, so a real roll can spend a once-only (UNTIL_USED) condition that helped it
    (``spend_contributing_conditions``, #4584). None for every other source kind.

    ``level`` and ``size`` (#4594) are the level the modifier counts at and its
    ``ModifierSize``, when its source is sized; ``value`` is then the value table's
    number for that pair, never anything read off the target. An unsized source leaves
    both None and keeps its flat value. ``vow_part`` is the share of ``value`` the
    character's vow supplies; it is never tapered. Today that is the equipment walk's
    covenant role, covenant level and vow stat scaling terms (#4628), and a vowed
    caster's size step on a condition buff or debuff (#4747, signed like the buff).
    """

    source_kind: str
    source_label: str
    value: int
    condition_instance_id: int | None = None
    level: int | None = None
    size: int | None = None
    vow_part: int = 0


@dataclass(frozen=True)
class TaperRule:
    """How one source kind tapers in a lane (a ``ModifierTaper`` row, #4594).

    In a pile, the k-th largest modifier counts ``max(ratio ** (k - 1), floor)`` of its
    taperable value.
    """

    ratio: Decimal
    floor: Decimal

    def weight(self, position: int) -> Decimal:
        """The share the modifier at 0-based ``position`` in its pile counts for."""
        return max(self.ratio**position, self.floor)


@dataclass(frozen=True)
class CountedContribution:
    """A contribution beside what it actually counts for after the taper (#4594)."""

    contribution: ModifierContribution
    counted: Decimal


def round_half_up(value: Decimal) -> int:
    """``value`` to a whole number, halves away from zero (so -1.5 is -2, signed alike)."""
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


@dataclass
class ModifierBreakdown:
    """Aggregated modifier provenance for a check.

    ``total`` is the full recorded shift (what provenance and ``ConsequenceOutcome``
    store). ``extra_modifiers_total`` is the part a caller adds into
    ``perform_check``'s ``extra_modifiers``: it leaves out the kinds in
    ``ROLL_COUNTED_SOURCE_KINDS``, because ``perform_check`` already counts them itself.
    Feeding ``total`` into ``extra_modifiers`` counts those twice (#4453).

    ``tapers`` (#4594) maps a source kind to its ``TaperRule``. The contributions of a
    tapered kind form two piles, bonuses and penalties; each pile counts largest first,
    the k-th at ``rule.weight(k - 1)`` of its value less its untapered ``vow_part``. A
    kind with no rule (the character's own standing: rollmod, effort, fatigue, strain,
    soulfray, capability) adds at face value. An empty mapping is a plain sum. Both
    totals round once, half up, after the piles are summed.
    """

    contributions: list[ModifierContribution] = field(default_factory=list)
    tapers: dict[str, TaperRule] = field(default_factory=dict)

    def counted(self) -> list[CountedContribution]:
        """Every contribution with what it counts for, in the original order."""
        counted: dict[int, Decimal] = {}
        piles: dict[tuple[str, bool], list[int]] = {}
        for index, contribution in enumerate(self.contributions):
            if contribution.source_kind in self.tapers:
                taperable = contribution.value - contribution.vow_part
                piles.setdefault((contribution.source_kind, taperable >= 0), []).append(index)
            else:
                counted[index] = Decimal(contribution.value)
        for (kind, _is_bonus), indexes in piles.items():
            rule = self.tapers[kind]
            ordered = sorted(
                indexes,
                key=lambda i: -abs(self.contributions[i].value - self.contributions[i].vow_part),
            )
            for position, index in enumerate(ordered):
                contribution = self.contributions[index]
                taperable = contribution.value - contribution.vow_part
                counted[index] = contribution.vow_part + taperable * rule.weight(position)
        return [
            CountedContribution(contribution=contribution, counted=counted[index])
            for index, contribution in enumerate(self.contributions)
        ]

    def counted_values(self) -> list[int]:
        """What each contribution counts for, as whole numbers summing exactly to ``total``.

        Each counted share is floored toward zero and the leftover units go to the largest
        remainders, so recorded provenance rows (``ConsequenceOutcomeModifier``) add up to the
        tapered total the roll used. Untapered contributions keep their exact value.
        """
        counted = [c.counted for c in self.counted()]
        floored = [int(value) for value in counted]  # int() truncates toward zero
        leftover = self.total - sum(floored)
        step = 1 if leftover > 0 else -1
        order = sorted(
            range(len(counted)),
            key=lambda i: (counted[i] - floored[i]) * step,
            reverse=True,
        )
        for index in order[: abs(leftover)]:
            floored[index] += step
        return floored

    @property
    def total(self) -> int:
        return round_half_up(sum((c.counted for c in self.counted()), Decimal(0)))

    @property
    def extra_modifiers_total(self) -> int:
        return round_half_up(
            sum(
                (
                    c.counted
                    for c in self.counted()
                    if c.contribution.source_kind not in ROLL_COUNTED_SOURCE_KINDS
                ),
                Decimal(0),
            )
        )


@dataclass
class PendingResolution:
    """Intermediate result for the two-step consequence pipeline."""

    check_result: CheckResult
    selected_consequence: Consequence | WeightedConsequence
    # Every row the selection was given, as passed in, wrapped as weighted rows.
    rows: tuple[WeightedConsequence, ...] = ()
    # The ids of the rows whose consequence applies a condition nobody has discovered yet.
    hidden_ids: frozenset[int] = frozenset()


@dataclass(frozen=True)
class RollLine:
    """One source in a roll's breakdown as a player reads it (#4858): what it is, its
    number when it has one, and why it counts."""

    label: str
    value: str
    detail: str
    # The source would have counted and did not (#4884): a lapsed style skill, drawn
    # struck through.
    lapsed: bool = False


@dataclass(frozen=True)
class RollBreakdown:
    """A recorded roll laid out as rows (#4858): a heading, one line per source, and the
    result line. Built at read time for a roll whose system knows its sources (a Strike)."""

    heading: str
    lines: list[RollLine] = field(default_factory=list)
    result: str = ""
    # A note beside the result line ("then the damage roll" on a hit that went on).
    result_note: str = ""


@dataclass(frozen=True)
class RollSnapshot:
    """What a recorded roll's breakdown names, captured when the roll is made (#4858)."""

    weapon_label: str
    weapon_kind: str
    stat_label: str
    # The attacker's combat style on the roll (#4884): its name, the style skill rating
    # when it counted, why it lapsed when it did not, and whether the stat is the style's
    # hit stat. Empty name: no style term.
    style_name: str = ""
    style_skill_rating: int | None = None
    style_lapse_note: str = ""
    stat_from_style: bool = False
    # A defense roll (#4884): who it was against, and the style's armor share (None: no
    # style).
    against_label: str = ""
    armor_share_tenths: int | None = None
