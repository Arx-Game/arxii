"""Typed results for worship services (#4333)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.worship.constants import InvocationPieceSource, PledgeCreditSource

if TYPE_CHECKING:
    from datetime import datetime

    from world.ceremonies.models import CeremonyOffering
    from world.character_sheets.models import CharacterSheet
    from world.checks.display import CheckCard, ModifierLine
    from world.checks.models import Consequence
    from world.checks.types import CheckResult, ModifierContribution
    from world.items.models import ItemInstance
    from world.items.types import ItemMeaning
    from world.magic.models import ResonanceGrant
    from world.pacts.models import CharacterPact
    from world.traits.models import CheckOutcome
    from world.worship.models import (
        Answer,
        DevotionStanding,
        FavorInvocation,
        Miracle,
        MiraclePerformance,
        PledgeCredit,
        PledgeDetails,
        Vision,
        WorshippedBeing,
        WorshipRite,
        WorshipRitePerformance,
    )
    from world.worship.request_services import RequestLine


@dataclass(frozen=True)
class DevotionBump:
    """What ``bump_devotion`` wrote: the standing and the favor actually credited.

    ``credited`` is the amount after the earning rate (#4333, design 1a), which a
    caller records and reports in place of the base amount it passed in.
    """

    standing: DevotionStanding
    credited: int
    pledge_credit: PledgeCredit | None = None
    earning_rate_percent: int = 100
    #: Base favor of this write that paid owed favor first (#4349), before the earning rate.
    owed_paid: int = 0


@dataclass(frozen=True)
class InterventionCost:
    """What one divine intervention cost the one praying (#4349).

    ``favor_spent`` came off their favor (a rescue or bigger miracle), ``favor_owed`` was
    added to what they owe the being, and ``wait_hours`` is how long the being will not
    consider them again. Each is already softened by their favor and rounded up.
    """

    favor_spent: int = 0
    favor_owed: int = 0
    wait_hours: int = 0


@dataclass(frozen=True)
class InterventionResult:
    """How a divine intervention call ended (#4349): the one graded roll and what followed.

    ``status`` is ``InterventionStatus.ROLLED`` when the check rolled; any other value means no
    roll was made and ``refusal`` says why in words the one praying may read. ``outcome`` is the
    rolled result tier. ``performance`` is the miracle that fired (a rescue or bigger miracle);
    ``drawn`` is the consequence drawn from the being's intervention pool (a backfire, a sign
    or a lesser answer) and ``effects`` the lines of what it applied. ``praying`` rolled and
    paid; ``target`` is the one in danger, the same character for a prayer for oneself or for
    divine intercession.
    """

    status: str
    praying: CharacterSheet
    target: CharacterSheet
    being: WorshippedBeing | None = None
    difficulty: InvocationDifficulty | None = None
    check_result: CheckResult | None = None
    outcome: CheckOutcome | None = None
    performance: MiraclePerformance | None = None
    drawn: Consequence | None = None
    effects: tuple[str, ...] = ()
    cost: InterventionCost = InterventionCost()
    refusal: str = ""

    @property
    def rolled(self) -> bool:
        return self.outcome is not None

    @property
    def answered(self) -> bool:
        """True when the being did something: a miracle fired or a lesser answer or
        backfire was drawn."""
        return self.performance is not None or self.drawn is not None


@dataclass(frozen=True)
class FavorSource:
    """What a favor write is for, so an open pledge can record it (#4333 slice 2).

    Passed to ``bump_devotion``; ``kind`` is a ``PledgeCreditSource`` and the
    typed rows name the deed's resonance grant, the sacrifice's offering or the
    rite's performance. ``pledge_details`` names the pledge outright, for the
    closing and lapse awards paid while it resolves; otherwise the character's
    open pledge to the being is used.
    """

    kind: str = PledgeCreditSource.OTHER
    resonance_grant: ResonanceGrant | None = None
    offering: CeremonyOffering | None = None
    rite_performance: WorshipRitePerformance | None = None
    pledge_details: PledgeDetails | None = None
    #: The Rites result an officiant's ceremony favor was paid for (#4349).
    outcome_tier: CheckOutcome | None = None


@dataclass(frozen=True)
class InvocationChoice:
    """A Call on favor choice as it arrives from a request or command (#4333):
    the being's pk and the optional line, not yet checked."""

    being_id: int
    player_line: str = ""


@dataclass(frozen=True)
class InvocationRequest:
    """A player's choice to call on ``being`` before a check (#4333): the being
    and the optional one-line description. The invocation itself rolls later,
    when the check it was declared on does."""

    being: WorshippedBeing
    player_line: str = ""


@dataclass(frozen=True)
class InvocationEase:
    """One labelled ease on the invocation check, in difficulty points."""

    label: str
    points: int


@dataclass(frozen=True)
class InvocationDifficulty:
    """How hard an invocation check is for one character and being, and why.

    ``base_points`` is the configured word at the scene's level (#5405). ``points`` is the
    final difficulty: ``base_points`` minus every ease, never below Trivial at that level.
    It may be 0 or negative at a low level. ``band`` is the ``DifficultyChoice`` value
    nearest to it at that level.
    """

    base_points: int
    base_band: str
    eases: tuple[InvocationEase, ...]
    points: int
    band: str


@dataclass(frozen=True)
class InvocationBonusRow:
    """The bonus one outcome tier gives, for the picker's bonus line.

    ``size`` is the size word the bonus reads as for the asking character (the word a
    modifier line gives it), or "" when the tier gives no bonus or the value table gives
    no size a worth; ``has_bonus`` says which. The amount is never sent.
    """

    outcome_name: str
    success_level: int
    has_bonus: bool
    size: str


@dataclass(frozen=True)
class InvocationOption:
    """One being a character could call on, for the Call on favor picker.

    ``refusal`` is the player-facing reason invoking is refused, or "" when the
    character can invoke this being now. ``check_card`` is the invocation check as the
    character will roll it; ``eased_by`` is each ease that applied to it, as a label and the
    size word its points read as (the line a modifier gets, direction bonus).
    """

    being: WorshippedBeing
    favor: int
    check_card: CheckCard | None
    eased_by: tuple[ModifierLine, ...]
    uses_left: int
    uses_per_week: int
    refusal: str
    worn: WornMeaning | None = None

    @property
    def can_invoke(self) -> bool:
        return not self.refusal


@dataclass(frozen=True)
class InvocationPicker:
    """The Call on favor picker's data for one character (#4333)."""

    beings: list[InvocationOption]
    bonuses: tuple[InvocationBonusRow, ...]


@dataclass(frozen=True)
class InvocationOutcome:
    """One rolled invocation: the row, the roll and the contribution it adds.

    ``contribution`` is the labelled ``ModifierContribution`` (source kind FAVOR)
    for the check the invocation was declared on, or None when the tier gives no
    bonus. ``call_line``/``outcome_line`` are the public strings; for a secret
    faith ``call_line`` names no being and omits the player line, and
    ``private_call_line`` is the acting player's own version.
    """

    invocation: FavorInvocation
    difficulty: InvocationDifficulty
    check_result: CheckResult
    contribution: ModifierContribution | None
    call_line: str
    private_call_line: str
    outcome_line: str

    @property
    def bonus(self) -> int:
        return self.invocation.bonus


@dataclass(frozen=True)
class EarningRateBreakdown:
    """A character's earning rate with one being, in its parts (#4333, design 1a).

    ``worn_bonus`` is what the worn pieces carrying a facet the being favors add (#4520).
    """

    base: int
    chosen_bonus: int
    modifiers: int
    worn_bonus: int = 0

    @property
    def total(self) -> int:
        return max(self.base + self.chosen_bonus + self.modifiers + self.worn_bonus, 0)


@dataclass(frozen=True)
class WornPiece:
    """One piece that eases an invocation of a being, read for the invocation (#4520, #4530).

    ``source`` says why: a worn piece carrying a facet the being favors (the default), a
    keepsake of the being the character carries, or the being's Relic. A keepsake or Relic
    has no favored facet (``facet_name`` is empty) and no earning bonus.

    ``meaning`` is what the piece means to its wearer (``item_meaning``, which never reads
    a price); ``points`` is those points after ``DevotionConfig.worn_item_max_points``.
    ``counted`` is False for a piece with no meaning or past ``worn_items_counted``: it is
    listed so the wearer sees why it adds nothing, and it eases nothing.
    """

    item: ItemInstance
    item_name: str
    facet_name: str
    meaning: ItemMeaning
    points: int
    ease_per_point: int
    earning_bonus_percent: int
    counted: bool
    source: str = InvocationPieceSource.WORN

    @property
    def ease(self) -> int:
        return self.points * self.ease_per_point if self.counted else 0

    @property
    def earning_percent(self) -> int:
        return self.points * self.earning_bonus_percent if self.counted else 0


@dataclass(frozen=True)
class WornMeaning:
    """What a character's worn pieces do for one being (#4520, #4462 section 6.4).

    ``ease`` is the difficulty points eased on an invocation after
    ``DevotionConfig.invocation_meaning_ease_max``; ``earning_percent`` the percent added
    to the earning rate. ``pieces`` lists every worn piece carrying a favored facet,
    counted ones first.
    """

    pieces: tuple[WornPiece, ...] = ()
    ease_cap: int = 0
    items_counted_max: int = 0

    @property
    def counted(self) -> tuple[WornPiece, ...]:
        return tuple(piece for piece in self.pieces if piece.counted)

    @property
    def has_carried(self) -> bool:
        """Whether a keepsake or the Relic is among the pieces that count (#4530)."""
        return any(piece.source != InvocationPieceSource.WORN for piece in self.counted)

    @property
    def raw_ease(self) -> int:
        return sum(piece.ease for piece in self.pieces)

    @property
    def ease(self) -> int:
        return min(self.raw_ease, self.ease_cap)

    @property
    def earning_percent(self) -> int:
        return sum(piece.earning_percent for piece in self.pieces)


@dataclass(frozen=True)
class ServiceTermLine:
    """One system-generated line of what earns favor with a being, and how much."""

    label: str
    amount: str


@dataclass(frozen=True)
class ServiceTerms:
    """What earns favor with ``being`` for one character (#4333 slice 2): the
    pledge dialog's and the pledge card's system-generated list."""

    being: WorshippedBeing
    rate: EarningRateBreakdown
    lines: list[ServiceTermLine]
    weekly_deed_cap: int


@dataclass(frozen=True)
class PledgeCreditLine:
    """One credit on the pledge card, with its calculation in words."""

    id: int  # the PledgeCredit row, a stable key for the card's list
    source: str
    label: str
    calculation: str
    credited: int
    counts_toward_progress: bool
    created_at: datetime


@dataclass(frozen=True)
class PledgeCard:
    """A character's pledge as the card shows it (#4333 slice 2)."""

    details: PledgeDetails
    state: str
    progress: int
    target: int
    time_limit: datetime
    close_attempts: int
    retry_available: bool
    favor: int
    credits: list[PledgeCreditLine]
    terms: ServiceTerms
    requests: list[RequestLine]


@dataclass(frozen=True)
class ClosingOutcome:
    """What one closing rite did (#4333 slice 2, Ruling 17).

    ``resolved`` is False after a first Failure or Critical Failure, which
    leaves one retry; then nothing is paid. Otherwise the pledge resolved and
    ``award`` is the closing award credited (``award_base`` before the rate).

    ``pact`` is the pact signed when she chose to accept the pledge's pact offer and
    the rite resolved it at Success or better (#4341). ``pact_refusal`` is the
    player-safe reason she asked to accept and no pact was signed; empty otherwise.
    """

    details: PledgeDetails
    rite: WorshipRite
    outcome_name: str
    resolved: bool
    award_base: int
    award: int
    earning_rate_percent: int
    delivery: AnswerDelivery | None = None
    #: Base favor of the award that paid owed favor first (#4349).
    award_owed_paid: int = 0
    pact: CharacterPact | None = None
    pact_refusal: str = ""


@dataclass(frozen=True)
class AnswerDelivery:
    """What a resolved pledge's answer came to (#4333 slice 3).

    ``answer`` is None when the being had no answer that fit the draw (no
    vision), or when its steward wrote the vision's text. ``held`` is True when
    the being's worship pool could not pay and a ``PendingAnswer`` holds it;
    ``vision`` is the delivered vision otherwise. ``awaiting_steward`` is True
    when the closing went to a stewarded being's table GM as a ``BEING_ANSWER``
    prompt (slice 4): nothing is drawn or sent yet.
    """

    answer: Answer | None
    vision: Vision | None
    held: bool
    awaiting_steward: bool = False


@dataclass(frozen=True)
class SacrificedItem:
    """One item given up at a shrine or temple, and the favor it earned."""

    name: str
    credited: int
    calculation: str


@dataclass(frozen=True)
class SacrificeOutcome:
    """A sacrifice (#4333 slice 2): to whom, at which kind of site, and each item."""

    being: WorshippedBeing
    site: str
    items: list[SacrificedItem]


@dataclass(frozen=True)
class HolySite:
    """A being holy where a character stands: its shrine in the room ("shrine") or
    the temple over it ("temple"). ``ap_left`` of ``ap_cap`` is what the character may still
    spend praying here this game week (#4349)."""

    being: WorshippedBeing
    site: str
    ap_left: int = 0
    ap_cap: int = 0

    @property
    def being_id(self) -> int:
        return self.being.pk

    @property
    def being_name(self) -> str:
        return self.being.name


@dataclass(frozen=True)
class LiveAnswerOption:
    """One authored answer on the live panel: the row and how often it has been sent."""

    answer: Answer
    used_count: int


@dataclass(frozen=True)
class LiveMiracleOption:
    """One miracle on the live panel; a non-empty ``reason`` greys it out."""

    miracle: Miracle
    reason: str


@dataclass(frozen=True)
class LivePanel:
    """What a GM sees when a rite in their scene asks them to answer it (#4333 slice 5).

    ``limit_reason`` is non-empty when the being already answered this character
    live this game week: the panel then lists what exists but nothing can be sent.
    ``may_adapt`` is the viewing GM's level: the answer's main text is editable only
    when true.
    """

    being: WorshippedBeing
    sheet: CharacterSheet
    rite: WorshipRite
    tier: CheckOutcome
    answers: list[LiveAnswerOption]
    miracles: list[LiveMiracleOption]
    may_adapt: bool
    limit_reason: str


@dataclass(frozen=True)
class LiveSend:
    """What a live send delivered: a vision (an answer) or a miracle performance."""

    being: WorshippedBeing
    sheet: CharacterSheet
    answer: Answer | None = None
    vision: Vision | None = None
    miracle: Miracle | None = None
    performance: MiraclePerformance | None = None


@dataclass(frozen=True)
class SacrificeSignalLine:
    """One meaning signal an item had when it was given up (#4500)."""

    kind_name: str
    points: int
    detail: str


@dataclass(frozen=True)
class SacrificeOddsLine:
    """One outcome's chance, in percent, on the result chart a roll uses (#4500)."""

    outcome_name: str
    success_level: int
    percent: int


@dataclass(frozen=True)
class SacrificeOdds:
    """The odds of a sacrifice check for a reference roller, read from the real result
    charts: the rank gap picks the chart, each outcome's band width is its chance."""

    difficulty_points: int
    difficulty_word: str  # the name of the chart the odds were read from
    rank_gap: int  # that chart's own rank difference
    reference_rank_name: str
    lines: list[SacrificeOddsLine]

    @property
    def success_or_better(self) -> int:
        return sum(line.percent for line in self.lines if line.success_level > 0)


@dataclass(frozen=True)
class SacrificeOddsBand:
    """A run of meaning-point counts that roll on the same chart (Devotion config read-out).
    ``last_points`` is None for the open-ended band that reaches the Trivial floor."""

    first_points: int
    last_points: int | None
    odds: SacrificeOdds


@dataclass(frozen=True)
class InvocationPieceLine:
    """One worn piece that counted on an invocation, as it was when the check rolled
    (#4520): the favored facet that made it count, its signals and the ease it gave."""

    item_name: str
    facet_name: str
    signals: list[SacrificeSignalLine]
    points: int
    ease_per_point: int
    ease: int
    source: str = InvocationPieceSource.WORN


@dataclass(frozen=True)
class InvocationDetail:
    """A GM's view of one invocation: the roll and the worn pieces that eased it (#4520)."""

    invoked_by_name: str
    outcome_name: str
    worn_ease: int
    pieces: list[InvocationPieceLine]


@dataclass(frozen=True)
class SacrificeDetail:
    """A GM's view of one sacrifice: why it counted and how the roll went (#4500)."""

    item_name: str
    offered_by_name: str
    signals: list[SacrificeSignalLine]
    points: int
    effective_points: int
    facet_name: str
    counted: bool
    outcome_name: str
    odds: SacrificeOdds | None


@dataclass(frozen=True)
class ChosenDistinctionGrants:
    """What granting the designated Chosen distinction to every Chosen did (#4341).

    ``skipped`` are the Chosen whose distinctions exclude it; they keep their
    patronage without the bonus.
    """

    granted: int
    skipped: tuple[CharacterSheet, ...]
