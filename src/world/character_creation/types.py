"""Type declarations for character creation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from world.mechanics.constants import ReadsAs

if TYPE_CHECKING:
    from world.character_sheets.types import (
        ActorSheetSection,
        AppearanceSection,
        BeatEntry,
        BonusGroupEntry,
        CombatStyleSection,
        CovenantRoleEntry,
        DistinctionEntry,
        GoalEntry,
        IdentitySection,
        IdNameRef,
        KeyringEntry,
        KnownForEntry,
        LookEntry,
        MagicSection,
        MentorBondEntry,
        NaturalWeaponEntry,
        OrgDomainEntry,
        OwnSecretEntry,
        PathDetailSection,
        PersonaEntry,
        QuirkEntry,
        SkillEntry,
        StaffEditFields,
        StandingSection,
        StorySection,
        ThemingSection,
        TieCardEntry,
        WornEntry,
    )
    from world.magic.types.teaching_fit import TeachingFit
    from world.roster.models import KinSlotPool
    from world.societies.models import Vacancy

# Stage number → list of human-readable error messages.
# Empty list means the stage is complete.
type StageValidationErrors = dict[int, list[str]]


@dataclass(frozen=True)
class OfferEffectTerm:
    """One effect of an offered card as the life page prints it (#4872).

    ``target`` is the modifier target's name, the key into the response's ``terms``;
    ``label`` the words on the card; ``value`` the per-rank magnitude, None when the
    effect carries none (an immunity, a grant with no number, a yes or no lever).
    ``reads_as`` is a ``world.mechanics.constants.ReadsAs`` value (#5337): a percent lever's
    number reads with a percent sign.
    """

    target: str
    label: str
    value: int | None
    immune: bool = False
    reads_as: str = ReadsAs.NUMBER


@dataclass(frozen=True)
class OfferTerm:
    """A term on a card's mechanics line and its definition (#4872).

    Built by ``offers.terms_for`` once per offers response. The definition is read from
    the row that owns the term: ``Trait.description`` for a target bound to a stat or
    skill, ``Aspect.description`` for one bound to an aspect, else the target's own.
    """

    name: str
    label: str
    definition: str


@dataclass(frozen=True)
class GlimpseCard:
    """One card the Glimpse has given a draft (#5292).

    Built by ``world.character_creation.offers.glimpse_cards`` for the Gift stage's
    panel, which names the card beside its part. A Glimpse card comes free with its
    answer or memory state, so it has no price and is not a choice.
    """

    distinction_id: int
    name: str
    #: The part of the Glimpse whose answer gave it; blank for the card that marks a
    #: memory state.
    axis: str


@dataclass(frozen=True)
class VisibleOffer:
    """One priced choice a draft can see in a CG chapter (#3675).

    Built by ``world.character_creation.offers.offers_for`` for each chapter's
    serializer/view to render; carries its own mutual-exclusion lock state so
    the frontend never has to re-derive it.
    """

    offer_id: int
    distinction_id: int
    name: str
    player_line: str
    chapter: str
    arrives_as: str
    opener_label: str
    cost_per_rank: int
    max_rank: int
    is_locked: bool
    lock_reason: str
    #: What opens this offer, as a stable grouping key (#3709): ``reason:<id>``,
    #: ``degree:ruined``, ``section:<id>``; the leaf mounts one block per key, and a
    #: personality line has none. ``DistinctionOffer.opener_key``.
    opener_key: str = ""
    #: The draft's Beginning pinned this line into the few shown at rest (#3709).
    first_look: bool = False
    #: The distinction's own name (#4395): a grid card reads the offer's label and,
    #: when the label is the author's own words, the distinction under it.
    distinction_name: str = ""
    #: The distinction's own description (#5099): the text a life-page card reads under
    #: its name, in place of ``player_line``.
    distinction_description: str = ""
    #: The distinction is already in the draft from a different offer (#3709): the
    #: leaf prints it held, never offers it twice.
    held: bool = False
    #: The compact mechanics line, "+Deception; -Willpower" (#3709), built from the
    #: distinction's effect rows by ``offers.effect_line``.
    effect_line: str = ""
    #: The heading this answer is listed under on the life page (#4872), blank for
    #: none; ``DistinctionOffer.group``.
    group: str = ""
    #: The card is a person and takes a figure's name when picked (#4872);
    #: ``Distinction.asks_figure_name``.
    asks_figure_name: bool = False
    #: The effect rows with their magnitudes (#4872), for a grid card that prints
    #: ``+10 sailing`` and links each term to its definition. ``effect_line`` stays the
    #: sign-and-name line the list layouts print.
    effects: tuple[OfferEffectTerm, ...] = ()


@dataclass(frozen=True)
class BeatPoolEntry:
    """One beat of the Backgrounds library as this draft meets it (#4124).

    Built by ``world.character_creation.offers.beats_for`` for the Lineage stage:
    the beat's own words, which stage it belongs to, how many answers it takes,
    and the draft's state on it (taken, unknown, the optional line). The answers
    themselves are the ``BACKGROUNDS`` chapter's offers whose ``opener_key`` is
    ``beat:<beat_id>``, fetched through the ordinary offers endpoint.
    """

    beat_id: int
    name: str
    prompt: str
    life_stage: str
    selection: str
    taken: bool
    unknown: bool
    line: str
    answer_offer_ids: list[int]
    #: How many answers this beat allows this draft (#4395): one for a one-of beat,
    #: ``offers.age_pick_allowance`` for a beat whose picks scale with age, None for any.
    allowance: int | None = None
    #: True when ``allowance`` is career points spent by rank (#4829): a rank-four card
    #: spends four. False when it counts cards.
    allowance_is_points: bool = False


class StatAdjustment(TypedDict):
    """Result of a stat cap enforcement adjustment."""

    stat: str
    old_value: int
    new_value: int
    reason: str


class CGPointBreakdownEntry(TypedDict):
    """A single line item in the CG points breakdown."""

    category: str
    item: str
    cost: int


@dataclass(frozen=True)
class DistinctionBonusSource:
    """One distinction, at one rank, feeding a ModifierTarget: what its effect adds.

    ``max_rank`` is the distinction's own: a breakdown names the rank held only when
    the distinction has more than one ("Tradition Training, rank 1", but "Studious").
    """

    name: str
    rank: int
    points: int
    max_rank: int


@dataclass(frozen=True)
class MagicTrainingPool:
    """The points a draft spends on Magic skills, with the breakdown (slice 2 of #4659).

    ``base`` is the distinctions' sum; ``gift_bonus`` / ``affinity_bonus`` are the
    Tradition's fit bonuses (0 when ``base`` is 0). ``total`` is rounded down to a whole
    skill tier; ``required_spend`` is what the draft must spend (capped by what the
    Magic skills can hold). ``sources`` is one ``DistinctionBonusSource`` per
    contributing (distinction, rank).
    """

    base: int
    gift_bonus: int
    affinity_bonus: int
    total: int
    required_spend: int
    fit: TeachingFit
    sources: list[DistinctionBonusSource]


@dataclass(frozen=True)
class OrganizationChoice:
    """One organization an ask may seat the character in (#4852, #4856)."""

    id: int
    name: str
    is_covert: bool


@dataclass(frozen=True)
class PlannedIntroduction:
    """One Introduction a draft answered, as the white journal finalize writes (#5206)."""

    kind: str
    title: str
    body: str


@dataclass(frozen=True)
class FinalTouchesCard:
    """One ask a held card raises at Final Touches (#4852, slice 6 of #4813).

    ``prompt`` is a ``FinalTouchesPrompt`` value; ``detail`` carries what the leaf prints
    beside it when the prompt has nothing to answer (the Path's stronger Aspect's name for
    ``path_aspect``), else blank; ``choices`` the organizations an ``organization`` or ``tie``
    ask picks from (#4856), empty for every other prompt. Built by ``offers.final_touches_cards``.
    """

    distinction_id: int
    name: str
    prompt: str
    detail: str
    choices: tuple[OrganizationChoice, ...] = ()


@dataclass(frozen=True)
class HeldPicks:
    """The Lineage picks live applications other than the viewer's hold (#6162).

    Built by ``holds.held_by_others``. A slot or land is held outright; a pool or a
    counted opening is held one place per application, so the counts are how many other
    live applications picked it. Where the viewer has a place in one too, the younger
    applications beside it are counted apart (``pool_behind``, ``vacancy_behind``): they
    take a place only while the viewer's own is still there, so the older application
    keeps a place that more applications want than there are places. ``title_ids`` is
    every land held, the lands a county pick takes included; ``direct_title_ids`` only
    the lands picked themselves.
    """

    slot_ids: frozenset[int]
    pool_counts: dict[int, int]
    pool_behind: dict[int, int]
    vacancy_counts: dict[int, int]
    vacancy_behind: dict[int, int]
    title_ids: frozenset[int]
    direct_title_ids: frozenset[int]

    @staticmethod
    def _taken(places: int, ahead: int, behind: int) -> int:
        """How many of ``places`` others have, leaving the viewer's own where it is kept."""
        return ahead + min(behind, max(places - 1 - ahead, 0))

    def pool_room(self, pool: KinSlotPool) -> int:
        """The places left in ``pool`` once the other live applications have theirs.

        A viewer with a place in the pool reads that place among them.
        """
        taken = self._taken(
            pool.count_remaining, self.pool_counts.get(pool.pk, 0), self.pool_behind.get(pool.pk, 0)
        )
        return max(pool.count_remaining - taken, 0)

    def vacancy_open(self, vacancy: Vacancy) -> bool:
        """Whether ``vacancy`` is open with a place left; a standing opening is never held."""
        if not vacancy.is_open:
            return False
        if vacancy.count_remaining is None:
            return True
        return vacancy.count_remaining > self._taken(
            vacancy.count_remaining,
            self.vacancy_counts.get(vacancy.pk, 0),
            self.vacancy_behind.get(vacancy.pk, 0),
        )


# --- The waiting sheet (#5206) ---------------------------------------------------------


class AwaitingSection(TypedDict):
    """The application's state, for the waiting sheet's "Awaiting approval" mark."""

    status: str
    status_label: str


class PurseSection(TypedDict):
    """The purse a new character starts with, shaped like ``/api/status/purse/``."""

    balance: int


class CarriedItemEntry(TypedDict):
    """One thing a new character will carry, shaped like an inventory row as the Estate
    tab's Carried block reads it. ``id`` is below zero: no item exists before approval."""

    id: int
    display_name: str
    quality_tier: IdNameRef | None
    suggested_value: int | None


class XpLedgerSection(TypedDict):
    """The XP ledger a new character starts with, shaped like the sheet's ``xp-ledger``."""

    earned: int
    spent: int
    locked: int


class StartingLanguageEntry(TypedDict):
    """One language a new character speaks, shaped like a ``/api/species/my-languages/`` row."""

    language_id: int
    name: str
    fluency: int
    band: str
    is_current: bool
    effective_fluency: int
    effective_band: str
    temporary_sources: list[str]


class WaitingSheetPayload(TypedDict):
    """The waiting sheet's payload (``sheet_preview.build_waiting_sheet``, #5206).

    The in-game sheet's keys (``CharacterSheetSerializer.to_representation``) in its own
    section types, then the keys only the waiting page reads (from ``awaiting`` on).
    """

    id: None
    can_edit: bool
    identity: IdentitySection
    appearance: AppearanceSection
    # The draft's stored values for the Edit switch: staff only, while in review (#6198).
    staff_edit: StaffEditFields | None
    stats: dict[str, int]
    buffed_stats: dict[str, int]
    bonuses: list[BonusGroupEntry]
    skills: list[SkillEntry]
    path: PathDetailSection | None
    distinctions: list[DistinctionEntry]
    magic: MagicSection | None
    story: StorySection
    goals: list[GoalEntry]
    quirks: list[QuirkEntry]
    known_for: list[KnownForEntry]
    beats: list[BeatEntry]
    standing: StandingSection
    covenants: list[CovenantRoleEntry]
    actor_sheet: ActorSheetSection
    personas: list[PersonaEntry]
    theming: ThemingSection
    profile_picture: None
    viewer_is_friend: bool
    current_residence: IdNameRef | None
    looks: list[LookEntry]
    plate_ink: str
    worn: list[WornEntry]
    natural_weapons: list[NaturalWeaponEntry]
    combat_style: CombatStyleSection | None
    mentors: list[MentorBondEntry]
    domains: list[OrgDomainEntry]
    keyring: list[KeyringEntry]
    ties: list[TieCardEntry]
    ties_ap_this_week: int
    awaiting: AwaitingSection
    purse: PurseSection
    carried: list[CarriedItemEntry]
    xp_ledger: XpLedgerSection
    languages: list[StartingLanguageEntry]
    secrets: list[OwnSecretEntry]
