"""Thread perks: the points a thread earns, the perks it is offered, and the buying,
refunding and active state of what it holds (#4458; costs moved from ``world.covenants
.focus_picks``, #4759).

A perk's cost is worked out from its ``value`` and its limits, never stored. A thread's
perk points come from its level alone: ``level_baseline(level, ModifierLane.THREAD_PERK_POINTS)``.
Whether a held perk is active is never stored: it is worked out from the thread, its
resonance points and the perk it requires. ``sync_thread_perks`` is the only writer of a
perk's condition and the one place that reconciles it with that derived state.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import prod
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.functional import cached_property

from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_values import level_baseline, load_baselines
from world.conditions.line_filler import fill_persona_line, persona_line_problem
from world.covenants.constants import (
    FOCUS_PICK_FREQUENCY_LIMIT_KINDS,
    FOCUS_PICK_LIMIT_FREQUENCY_FULL,
    FOCUS_PICK_REDUCTION_LIMIT_KINDS,
)
from world.magic.constants import TargetKind
from world.magic.exceptions import (
    PerkAlreadyHeld,
    PerkDoesNotFit,
    PerkHeldOnAnotherThread,
    PerkLevelTooLow,
    PerkLineRefused,
    PerkNeedsFacet,
    PerkNeedsPrimaryVow,
    PerkNeedsRequiredPerk,
    PerkNeedsResonance,
    PerkNotHeld,
    PerkPersonaNotOwn,
    PerkPointsShort,
    PerkRefundBlockedByUpgrade,
    PerkRefundInScene,
    PerkRefundNeedsActionPoints,
    PerkRequirementsUnmet,
    PerkTextTooLong,
)
from world.magic.models.perks import (
    PERK_TARGET_COLUMNS,
    ThreadPerk,
    ThreadPerkConfig,
    ThreadPerkHolding,
    ThreadPerkHoldingQuerySet,
    ThreadPerkLimit,
    ThreadPerkShown,
)
from world.magic.models.threads import Thread, ThreadResonance
from world.magic.perk_text import counted
from world.magic.services.perk_effects import perk_effect_lines
from world.magic.types.perks import (
    HeldPerkState,
    OpenPerk,
    PerkPoints,
    PerkPreview,
    PerkSightLine,
    RefundedPerkText,
    ShownPerkText,
    ThreadHeldPerks,
    ThreadPerkListing,
)
from world.scenes.level_services import level_of

if TYPE_CHECKING:
    from datetime import datetime

    from world.character_sheets.models import CharacterSheet
    from world.character_sheets.types import PronounsData
    from world.checks.modifier_values import BaselineTable
    from world.conditions.models import ConditionInstance
    from world.covenants.models import CharacterCovenantRole
    from world.magic.models import Affinity, Resonance
    from world.relationships.models import CharacterRelationship
    from world.scenes.models import Persona

#: The perk column that a sub-role the member has resolved to also satisfies.
COVENANT_ROLE_COLUMN = "target_covenant_role"

#: The lowest cost any perk can have, however many limits it carries.
MIN_PERK_COST = 1

#: The longest name a player gives a held perk: the holding's own column length (a test pins it).
CUSTOM_NAME_MAX_LENGTH = 80
#: The longest description a player writes for a held perk. The column is unbounded text.
#: The look text and the sight text keep to the same length.
CUSTOM_DESCRIPTION_MAX_LENGTH = 2000

#: The two text fields a player fills in, as the refusal for a long one names them.
NAME_FIELD = "name"
DESCRIPTION_FIELD = "description"
LOOK_FIELD = "look text"
SIGHT_FIELD = "sight text"

#: The line an imbuing result adds when the thread's new level opens a perk.
NEW_PERKS_OPEN_LINE = "New perks are open on this thread."

#: What a held perk on a retired thread reads as: nothing on a retired thread works.
THREAD_RETIRED_LINE = "The thread is retired."


def price_for(value: int, limits: Iterable[ThreadPerkLimit]) -> int:
    """The cost formula itself, for a value and limits that need not be saved yet.

    ``max(1, floor(value x product(frequency_tenths / 10)) - sum(reduction))``. The
    frequency product runs over SELF, TARGET, SETTING and TIMING limits; the
    reductions over EXPOSURE and COST limits. Integer arithmetic throughout, so
    value 4 with one limit at frequency 5 is exactly 2. ``perk_cost`` calls it with a
    saved perk's own rows; the vow page (#4880) calls it with the value and limits an
    unsaved edit would leave, to warn holders before the save.
    """
    limits = list(limits)
    frequencies = [
        limit.frequency_tenths for limit in limits if limit.kind in FOCUS_PICK_FREQUENCY_LIMIT_KINDS
    ]
    reductions = sum(
        limit.reduction for limit in limits if limit.kind in FOCUS_PICK_REDUCTION_LIMIT_KINDS
    )
    scaled = value * prod(frequencies) // FOCUS_PICK_LIMIT_FREQUENCY_FULL ** len(frequencies)
    return max(MIN_PERK_COST, scaled - reductions)


def perk_cost(perk: ThreadPerk) -> int:
    """The cost of a perk, worked out from its value and limits."""
    return price_for(perk.value, perk.cached_limits)


def thread_perk_config() -> ThreadPerkConfig:
    """The ThreadPerkConfig singleton (pk=1), created with its defaults on first read."""
    config = ThreadPerkConfig.objects.cached_singleton()
    if config is None:
        config, _ = ThreadPerkConfig.objects.get_or_create(pk=1)
    return config


# ---------------------------------------------------------------------------
# Points


def _earned(level: int, table: BaselineTable | None = None) -> int:
    """Perk points a thread of ``level`` has earned; 0 when staff entered no baseline row.

    A caller valuing many threads passes one loaded ``table`` (``load_baselines``).

    A level with no baseline row at or below it is a config gap, not a player error: the
    thread simply has earned nothing yet, so the list and a buy answer "0 points earned".
    """
    try:
        if table is not None:
            return table.baseline(level)
        return level_baseline(level, ModifierLane.THREAD_PERK_POINTS)
    except ModifierConfigError:
        return 0


def perk_points(thread: Thread) -> PerkPoints:
    """What the thread's level earned, what its held perks cost, and what is left.

    Spent is the sum of ``points_spent`` over held rows, so a perk's value changing later never
    overdraws the thread, and ``free`` never reads below 0.
    """
    earned = _earned(thread.level)
    spent = (
        ThreadPerkHolding.objects.filter(thread=thread)
        .held()
        .aggregate(total=Sum("points_spent"))["total"]
        or 0
    )
    return PerkPoints(earned=earned, spent=spent, free=max(0, earned - spent))


@dataclass(frozen=True)
class _Standing:
    """A thread's earned points split over its resonances (internal to this module)."""

    earned: int
    by_resonance: dict[int, int]
    affinity_of: dict[int, int]

    def points_for(self, resonance_id: int | None, affinity_id: int | None) -> int:
        """Points of a resonance, of every resonance of an affinity, or of the whole thread."""
        if resonance_id is not None:
            return self.by_resonance.get(resonance_id, 0)
        if affinity_id is not None:
            return sum(
                points
                for rid, points in self.by_resonance.items()
                if self.affinity_of.get(rid) == affinity_id
            )
        return self.earned


#: One ``ThreadResonance`` row as ``(resonance id, that resonance's affinity id, amount)``.
_ResonanceRow = tuple[int, int, int]


def _resonance_rows(thread: Thread) -> list[_ResonanceRow]:
    return list(
        ThreadResonance.objects.filter(thread=thread).values_list(
            "resonance_id", "resonance__affinity_id", "amount"
        )
    )


def _standing(
    thread: Thread, earned: int, rows: Sequence[_ResonanceRow] | None = None
) -> _Standing:
    """Split ``earned`` by each resonance's share of the thread's ``ThreadResonance`` amounts.

    Each share is rounded down. A thread with nothing imbued counts wholly as its leading
    resonance. A caller that already read the thread's rows (a batch over many threads) passes
    them as ``rows``.
    """
    if rows is None:
        rows = _resonance_rows(thread)
    affinity_of = {resonance_id: affinity_id for resonance_id, affinity_id, _ in rows}
    total = sum(amount for _, _, amount in rows)
    if total > 0:
        by_resonance = {rid: earned * amount // total for rid, _, amount in rows}
        return _Standing(earned, by_resonance, affinity_of)
    affinity_of.setdefault(thread.resonance_id, thread.resonance.affinity_id)
    by_resonance = dict.fromkeys(affinity_of, 0)
    by_resonance[thread.resonance_id] = earned
    return _Standing(earned, by_resonance, affinity_of)


def resonance_points(
    thread: Thread,
    *,
    resonance: Resonance | None = None,
    affinity: Affinity | None = None,
) -> int:
    """The thread's points in a resonance, or in every resonance of an affinity.

    Earned points times that resonance's share of the thread's amounts, rounded down. With
    neither named, the whole earned total.
    """
    standing = _standing(thread, _earned(thread.level))
    return standing.points_for(
        resonance.pk if resonance is not None else None,
        affinity.pk if affinity is not None else None,
    )


# ---------------------------------------------------------------------------
# Fit


class _FitReader:
    """Reads what a perk's target fields are compared with, once per thread.

    Built for one call (``perk_fits_thread`` or ``perks_open_to`` or a buy). The thread's
    trait, relationship tie and vow membership are each read once and reused for every perk.
    """

    def __init__(self, thread: Thread) -> None:
        self.thread = thread

    @cached_property
    def trait_type(self) -> str | None:
        trait = self.thread.target_trait
        return trait.trait_type if trait is not None else None

    @cached_property
    def tie(self) -> CharacterRelationship | None:
        """The thread's own side of the tie: a track thread's, or its capstone's."""
        thread = self.thread
        if thread.target_kind == TargetKind.RELATIONSHIP_TRACK:
            return thread.target_relationship
        if thread.target_kind == TargetKind.RELATIONSHIP_CAPSTONE:
            capstone = thread.target_capstone
            return capstone.relationship if capstone is not None else None
        return None

    @cached_property
    def labels(self) -> list[tuple[int, datetime | None]]:
        """Each label of the tie's own side as (type id, ended_at). Labels are never deleted."""
        from world.relationships.models import RelationshipLabel  # noqa: PLC0415

        tie = self.tie
        if tie is None:
            return []
        return list(
            RelationshipLabel.objects.filter(relationship=tie).values_list("type_id", "ended_at")
        )

    @cached_property
    def membership(self) -> CharacterCovenantRole | None:
        """The owner's live vow on the thread's role, a primary one first."""
        from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

        role_id = self.thread.target_covenant_role_id
        if role_id is None:
            return None
        return (
            CharacterCovenantRole.objects.filter(
                character_sheet_id=self.thread.owner_id, left_at__isnull=True
            )
            .filter(Q(covenant_role_id=role_id) | Q(covenant_role__parent_role_id=role_id))
            .select_related("covenant_role")
            .order_by("is_secondary", "pk")
            .first()
        )

    @cached_property
    def role_ids(self) -> set[int]:
        """Roles whose perks fit the thread: the vow's own and a resolved sub-role's."""
        from world.covenants.focus_picks import choosable_role_ids  # noqa: PLC0415

        membership = self.membership
        if membership is None:
            role_id = self.thread.target_covenant_role_id
            return {role_id} if role_id is not None else set()
        return choosable_role_ids(membership)

    @property
    def is_primary_vow(self) -> bool:
        membership = self.membership
        return membership is not None and not membership.is_secondary

    def fits(self, perk: ThreadPerk) -> bool:
        """True when the perk's kind, target, trait type and tie all match the thread."""
        thread = self.thread
        if thread.retired_at is not None:
            return False
        if perk.target_kind and perk.target_kind != thread.target_kind:
            return False
        if not self._target_matches(perk):
            return False
        if perk.trait_type and perk.trait_type != self.trait_type:
            return False
        return self._tie_matches(perk)

    def _target_matches(self, perk: ThreadPerk) -> bool:
        for name, _kind in PERK_TARGET_COLUMNS:
            wanted = getattr(perk, f"{name}_id")
            if wanted is None:
                continue
            if name == COVENANT_ROLE_COLUMN:
                if wanted not in self.role_ids:
                    return False
            elif wanted != getattr(self.thread, f"{name}_id"):
                return False
        return True

    def _tie_matches(self, perk: ThreadPerk) -> bool:
        if not (
            perk.target_relationship_type_id is not None
            or perk.former_relationship_type_id is not None
            or perk.soul_tether_role
        ):
            return True
        tie = self.tie
        if tie is None:
            return False
        if perk.target_relationship_type_id is not None and not any(
            type_id == perk.target_relationship_type_id and ended is None
            for type_id, ended in self.labels
        ):
            return False
        if perk.former_relationship_type_id is not None and not any(
            type_id == perk.former_relationship_type_id and ended is not None
            for type_id, ended in self.labels
        ):
            return False
        return not perk.soul_tether_role or tie.soul_tether_role == perk.soul_tether_role


def perk_fits_thread(perk: ThreadPerk, thread: Thread) -> bool:
    """True when the thread is the kind, anchor, trait type and tie the perk is made for.

    A perk with no kind fits every kind; a perk with a target column fits only a thread whose
    same column holds it (a covenant role perk also fits a thread on a role the member has
    resolved to one of its sub-roles). A relationship perk reads the thread's own side of the
    tie: an open label of its type now, an ended label of its former type, and the Soul Tether
    role that side holds. A retired thread fits nothing. Resonance points and level are not
    part of fit; ``perks_open_to`` and the buy check them.
    """
    return _FitReader(thread).fits(perk)


# ---------------------------------------------------------------------------
# The open list


def _held_perk_ids(thread: Thread) -> tuple[set[int], set[int]]:
    """Perk ids the thread holds, and perk ids held on the owner's other live threads."""
    here: set[int] = set()
    elsewhere: set[int] = set()
    rows = (
        ThreadPerkHolding.objects.filter(
            thread__owner_id=thread.owner_id, thread__retired_at__isnull=True
        )
        .held()
        .values_list("perk_id", "thread_id")
    )
    for perk_id, thread_id in rows:
        (here if thread_id == thread.pk else elsewhere).add(perk_id)
    return here, elsewhere


def _limits_by_perk(perks: Sequence[ThreadPerk]) -> dict[int, list[ThreadPerkLimit]]:
    """Every listed perk's limits in one query, so the price of each needs no query of its own."""
    limits: dict[int, list[ThreadPerkLimit]] = {}
    for limit in ThreadPerkLimit.objects.filter(perk__in=perks):
        limits.setdefault(limit.perk_id, []).append(limit)
    return limits


def _motif_facet_ids(sheet: CharacterSheet, facet_ids: set[int]) -> set[int]:
    """Which of ``facet_ids`` the sheet's Motif holds on some resonance."""
    from world.magic.models import MotifResonanceAssociation  # noqa: PLC0415

    if not facet_ids:
        return set()
    return set(
        MotifResonanceAssociation.objects.filter(
            motif_resonance__motif__character=sheet, facet_id__in=facet_ids
        ).values_list("facet_id", flat=True)
    )


@dataclass(frozen=True)
class _OpenContext:
    """What one ``perks_open_to`` call reads once and every row shares."""

    points: PerkPoints
    standing: _Standing
    held_here: set[int]
    motif_facets: set[int]
    vow_blocked: bool
    limits: dict[int, list[ThreadPerkLimit]]


def _blocked_reason(perk: ThreadPerk, *, facet_ok: bool, vow_blocked: bool) -> str:
    """The line a buy would refuse with for a missing facet or a vow that is not primary.

    The same two refusals ``buy_thread_perk`` raises, in its order (the facet first), so the
    row and the refusal read alike. Empty when neither stands in the way.
    """
    if not facet_ok:
        return PerkNeedsFacet(perk.required_facet.name).user_message
    if vow_blocked:
        return PerkNeedsPrimaryVow.user_message
    return ""


def _open_row(perk: ThreadPerk, ctx: _OpenContext) -> OpenPerk:
    cost = price_for(perk.value, ctx.limits.get(perk.pk, ()))
    needed = perk.required_resonance_points
    have = ctx.standing.points_for(perk.resonance_id, perk.affinity_id) if needed else 0
    requires_held = perk.requires_id is None or perk.requires_id in ctx.held_here
    points_short = max(0, cost - ctx.points.free)
    facet_ok = perk.required_facet_id is None or perk.required_facet_id in ctx.motif_facets
    return OpenPerk(
        perk=perk,
        cost=cost,
        resonance_points_needed=needed,
        resonance_points_have=have,
        requires=perk.requires,
        requires_held=requires_held,
        can_buy=(
            points_short == 0
            and have >= needed
            and requires_held
            and facet_ok
            and not ctx.vow_blocked
        ),
        points_short=points_short,
        blocked_reason=_blocked_reason(perk, facet_ok=facet_ok, vow_blocked=ctx.vow_blocked),
    )


def perks_open_to(thread: Thread) -> list[OpenPerk]:
    """The perks the thread is offered, each with its cost and what stands in the way.

    Left out: perks above the thread's level, perks that do not fit it, perks made for a
    resonance or affinity the thread has no points of, perks with an unmet requirement row,
    and perks already held on this thread or another of the character's live threads. Listed
    with the numbers: a perk short on resonance points, and an upgrade whose required perk the
    thread does not hold (``requires_held`` false, ``can_buy`` false). A perk on a vow thread
    that is not a primary vow is listed with ``can_buy`` false. The query count does not grow
    with the catalog: the candidates, their limits and requirement rows are each read in one
    batch.
    """
    from world.progression.services.spends import exclude_unmet_requirements  # noqa: PLC0415

    if thread.retired_at is not None:
        return []
    points = perk_points(thread)
    standing = _standing(thread, points.earned)
    held_here, held_elsewhere = _held_perk_ids(thread)
    taken = held_here | held_elsewhere
    reader = _FitReader(thread)
    candidates = (
        ThreadPerk.objects.filter(min_thread_level__lte=thread.level)
        .filter(Q(target_kind__isnull=True) | Q(target_kind=thread.target_kind))
        .exclude(pk__in=taken)
        .select_related("requires", "resonance", "affinity", "required_facet")
    )
    fitting = [
        perk
        for perk in candidates
        if reader.fits(perk)
        and not (
            (perk.resonance_id is not None or perk.affinity_id is not None)
            and standing.points_for(perk.resonance_id, perk.affinity_id) == 0
        )
    ]
    if not fitting:
        return []
    sheet = thread.owner
    fitting = exclude_unmet_requirements(sheet.character, fitting, "thread_perk")
    motif_facets = _motif_facet_ids(
        sheet, {perk.required_facet_id for perk in fitting if perk.required_facet_id is not None}
    )
    vow_blocked = thread.target_kind == TargetKind.COVENANT_ROLE and not reader.is_primary_vow
    ctx = _OpenContext(
        points=points,
        standing=standing,
        held_here=held_here,
        motif_facets=motif_facets,
        vow_blocked=vow_blocked,
        limits=_limits_by_perk(fitting),
    )
    return [_open_row(perk, ctx) for perk in fitting]


# ---------------------------------------------------------------------------
# Held perks and the derived active state


def held_perks(thread: Thread) -> list[ThreadPerkHolding]:
    """The perks the thread holds (refunded rows left out), each with its perk loaded."""
    return list(ThreadPerkHolding.objects.filter(thread=thread).held().select_related("perk"))


def _active_perk_ids(
    thread: Thread,
    held: Sequence[ThreadPerkHolding],
    rows: Sequence[_ResonanceRow] | None = None,
    table: BaselineTable | None = None,
) -> set[int]:
    """Ids of the perks among ``held`` (one thread's held rows) that are active.

    Active means the thread is not retired, it has the resonance points the perk needs, and
    the perk it requires is held on the thread and active. A perk whose chain of requirements
    loops is inactive. ``rows`` is the thread's ``ThreadResonance`` rows when the caller has
    already read them for many threads at once, and ``table`` the baseline table.
    """
    if thread.retired_at is not None or not held:
        return set()
    by_perk = {holding.perk_id: holding.perk for holding in held}
    standing: _Standing | None = None
    if any(perk.required_resonance_points for perk in by_perk.values()):
        standing = _standing(thread, _earned(thread.level, table), rows)
    memo: dict[int, bool] = {}

    def is_active(perk_id: int, path: frozenset[int]) -> bool:
        if perk_id in memo:
            return memo[perk_id]
        perk = by_perk.get(perk_id)
        if perk is None or perk_id in path:
            return False
        ok = True
        if perk.required_resonance_points and standing is not None:
            have = standing.points_for(perk.resonance_id, perk.affinity_id)
            ok = have >= perk.required_resonance_points
        if ok and perk.requires_id is not None:
            ok = is_active(perk.requires_id, path | {perk_id})
        memo[perk_id] = ok
        return ok

    return {perk_id for perk_id in by_perk if is_active(perk_id, frozenset())}


def active_perk_holdings(thread: Thread) -> list[ThreadPerkHolding]:
    """The held rows of the thread whose perk is active, each with its perk loaded.

    The cast readers' one question: which perks does this thread have working now. One query
    for the held rows, and the resonance rows only when a held perk needs resonance points.
    """
    held = held_perks(thread)
    active = _active_perk_ids(thread, held)
    return [holding for holding in held if holding.perk_id in active]


def perk_is_active(holding: ThreadPerkHolding) -> bool:
    """True when the holding is held and its perk works: derived on every read, never stored."""
    if holding.refunded_at is not None:
        return False
    thread = holding.thread
    return holding.perk_id in _active_perk_ids(thread, held_perks(thread))


def active_perk_levels_by_sheet(sheet_ids: Iterable[int]) -> dict[int, dict[int, int]]:
    """Each character's active perks, as ``{sheet id: {perk id: level of the holding thread}}``.

    The batch form of ``perk_is_active`` for every reader that asks about many characters at
    once (vow rows, the situational engine): the same rule, applied to every live thread the
    sheets own. A character with no active perk is absent. A constant number of queries however
    many sheets and perks: one for the held rows with their thread and perk, one for the
    resonance rows of the threads whose perks need resonance points, and one for the baseline
    table when there are any; none for an empty ``sheet_ids``.
    """
    ids = set(sheet_ids)
    if not ids:
        return {}
    holdings = list(
        ThreadPerkHolding.objects.filter(thread__owner_id__in=ids, thread__retired_at__isnull=True)
        .held()
        .select_related("thread__resonance", "perk")
    )
    active: dict[int, dict[int, int]] = {}
    for rows, perk_ids in _active_by_thread_batched(holdings):
        thread = rows[0].thread
        for perk_id in perk_ids:
            active.setdefault(thread.owner_id, {})[perk_id] = thread.level
    return active


def _active_by_thread_batched(
    holdings: Sequence[ThreadPerkHolding],
    rows_by_thread: Mapping[int, list[_ResonanceRow]] | None = None,
) -> list[tuple[list[ThreadPerkHolding], set[int]]]:
    """Each thread's held rows beside its active perk ids, in a constant number of queries.

    ``holdings`` are held rows of any number of threads, each with its thread and perk loaded.
    ``rows_by_thread`` is each thread's resonance rows from a caller that has them cached.
    """
    held_by_thread: dict[int, list[ThreadPerkHolding]] = {}
    for row in holdings:
        held_by_thread.setdefault(row.thread_id, []).append(row)
    needy = [
        rows[0].thread_id
        for rows in held_by_thread.values()
        if any(row.perk.required_resonance_points for row in rows)
    ]
    resonance_rows: dict[int, list[_ResonanceRow]] = dict(rows_by_thread or {})
    if needy and rows_by_thread is None:
        for thread_id, resonance_id, affinity_id, amount in ThreadResonance.objects.filter(
            thread_id__in=needy
        ).values_list("thread_id", "resonance_id", "resonance__affinity_id", "amount"):
            resonance_rows.setdefault(thread_id, []).append((resonance_id, affinity_id, amount))
    table = load_baselines(ModifierLane.THREAD_PERK_POINTS) if needy else None
    return [
        (rows, _active_perk_ids(rows[0].thread, rows, resonance_rows.get(thread_id, []), table))
        for thread_id, rows in held_by_thread.items()
    ]


def active_perk_ids_by_sheet(sheet_ids: Iterable[int]) -> dict[int, set[int]]:
    """Each character's active perk ids, ``{sheet id: {perk id, ...}}``; see
    ``active_perk_levels_by_sheet`` for the rule and the query count."""
    return {
        sheet_id: set(levels) for sheet_id, levels in active_perk_levels_by_sheet(sheet_ids).items()
    }


def _shown_text(
    holding: ThreadPerkHolding, required_holding: ThreadPerkHolding | None
) -> tuple[str, str]:
    """Her text, else the text she wrote for the perk this one upgrades, else staff's.

    Each field falls back on its own. ``required_holding`` is the held row of the perk this
    one requires, or None.
    """
    perk = holding.perk
    name, description = holding.custom_name, holding.custom_description
    if required_holding is not None:
        name = name or required_holding.custom_name
        description = description or required_holding.custom_description
    return name or perk.name, description or perk.description


def display_texts(holdings: Sequence[ThreadPerkHolding]) -> dict[int, tuple[str, str]]:
    """The name and description to show for each held row, keyed by holding id.

    Her text, else the text she wrote for the perk this one requires, else staff's, each field
    on its own. ``holdings`` are held rows (each with its perk loaded). A required perk's row
    that is among them costs no query; any other is read in one query for the whole batch, and
    none runs when every upgrade has its own text or its required row is already in hand.
    """
    by_thread_perk = {(row.thread_id, row.perk_id): row for row in holdings}
    wanted = {
        (row.thread_id, row.perk.requires_id)
        for row in holdings
        if (not row.custom_name or not row.custom_description)
        and row.perk.requires_id is not None
        and (row.thread_id, row.perk.requires_id) not in by_thread_perk
    }
    if wanted:
        for row in (
            ThreadPerkHolding.objects.filter(
                thread_id__in={thread_id for thread_id, _ in wanted},
                perk_id__in={perk_id for _, perk_id in wanted},
            )
            .held()
            .select_related("perk")
        ):
            if (row.thread_id, row.perk_id) in wanted:
                by_thread_perk[(row.thread_id, row.perk_id)] = row
    return {
        row.pk: _shown_text(row, by_thread_perk.get((row.thread_id, row.perk.requires_id)))
        for row in holdings
    }


def display_text(holding: ThreadPerkHolding) -> tuple[str, str]:
    """The name and description to show for one held row; ``display_texts`` is the batch form."""
    return display_texts([holding])[holding.pk]


def check_custom_text(
    custom_name: str,
    custom_description: str,
    custom_look_text: str = "",
    custom_sight_text: str = "",
) -> None:
    """Refuse text a held perk cannot keep.

    Raises:
        PerkTextTooLong: naming the field that is too long.
        PerkLineRefused: a look or sight text with something in braces that cannot be filled.
    """
    if len(custom_name) > CUSTOM_NAME_MAX_LENGTH:
        raise PerkTextTooLong(NAME_FIELD, CUSTOM_NAME_MAX_LENGTH)
    if len(custom_description) > CUSTOM_DESCRIPTION_MAX_LENGTH:
        raise PerkTextTooLong(DESCRIPTION_FIELD, CUSTOM_DESCRIPTION_MAX_LENGTH)
    for field_name, line in ((LOOK_FIELD, custom_look_text), (SIGHT_FIELD, custom_sight_text)):
        if len(line) > CUSTOM_DESCRIPTION_MAX_LENGTH:
            raise PerkTextTooLong(field_name, CUSTOM_DESCRIPTION_MAX_LENGTH)
        problem = persona_line_problem(line)
        if problem:
            raise PerkLineRefused(problem)


# ---------------------------------------------------------------------------
# Buying


def _refuse_unless_fits(
    thread: Thread, perk: ThreadPerk, reader: _FitReader, standing: _Standing
) -> None:
    if not reader.fits(perk):
        raise PerkDoesNotFit
    if (perk.resonance_id is not None or perk.affinity_id is not None) and (
        standing.points_for(perk.resonance_id, perk.affinity_id) == 0
    ):
        raise PerkDoesNotFit
    if perk.required_facet_id is not None and not _motif_facet_ids(
        thread.owner, {perk.required_facet_id}
    ):
        raise PerkNeedsFacet(perk.required_facet.name)


def _refuse_unless_resonant(thread: Thread, perk: ThreadPerk, standing: _Standing) -> None:
    if thread.level < perk.min_thread_level:
        raise PerkLevelTooLow(perk.min_thread_level)
    needed = perk.required_resonance_points
    have = standing.points_for(perk.resonance_id, perk.affinity_id)
    if have < needed:
        named = perk.resonance or perk.affinity
        raise PerkNeedsResonance(needed, have, named.name if named is not None else "")


def _refuse_unless_free(thread: Thread, perk: ThreadPerk, cost: int) -> None:
    free = perk_points(thread).free
    if free < cost:
        raise PerkPointsShort(cost - free)
    here, elsewhere = _held_perk_ids(thread)
    if perk.pk in here:
        raise PerkAlreadyHeld
    if perk.pk in elsewhere:
        raise PerkHeldOnAnotherThread
    if perk.requires_id is not None and perk.requires_id not in here:
        raise PerkNeedsRequiredPerk(perk.requires.name)


def _fire_discovery(thread: Thread, perk: ThreadPerk) -> None:
    """The first-holder beat, told with the staff name only, never the player's own text."""
    from world.magic.crossing.ceremony import (  # noqa: PLC0415
        CeremonyNarrative,
        execute_ceremony_beat,
    )

    execute_ceremony_beat(
        sheet=thread.owner,
        narrative=CeremonyNarrative(
            first_body=f"For the first time, a character holds the thread perk '{perk.name}'.",
            personal_body=f"The thread perk '{perk.name}' is now held.",
        ),
        achievement=perk.discovery_achievement,
        codex_entry=perk.codex_entry,
    )


def _fire_discovery_if_authored(thread: Thread, perk: ThreadPerk) -> None:
    """Tell the first-holder beat when staff gave the perk an achievement or a codex entry."""
    if perk.discovery_achievement_id is not None or perk.codex_entry_id is not None:
        _fire_discovery(thread, perk)


def _lock_owner(sheet_id: int) -> None:
    """Hold the owner's sheet row until the transaction ends.

    A buy checks her other threads for the same perk and a refund checks the thread for an
    upgrade, so two of her requests at once must run one after the other. Locking one thread
    or one holding lets a buy on another thread, or a buy beside a refund, slip between the
    check and the write.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    list(CharacterSheet.objects.select_for_update().filter(pk=sheet_id).values_list("pk"))


def grant_creation_perk(thread: Thread, perk: ThreadPerk) -> ThreadPerkHolding:
    """Write the holding for a perk a new character picked in creation, at no perk points.

    Creation checks the pick and charges creation points itself, so this makes no fit,
    resonance, point or requirement check and spends nothing: ``points_spent`` is 0. It writes
    the holding through the same writer ``buy_thread_perk`` uses, syncs the character's perk
    conditions and tells the first-holder beat. Use ``buy_thread_perk`` for every other buy.
    """
    with transaction.atomic():
        holding = _write_holding(thread, perk, 0, None, None)
        sync_thread_perks(thread.owner)
    _fire_discovery_if_authored(thread, perk)
    return holding


def buy_thread_perk(  # noqa: PLR0913 - the holding's own columns
    thread: Thread,
    perk: ThreadPerk,
    custom_name: str | None = None,
    custom_description: str | None = None,
    *,
    custom_look_text: str | None = None,
    custom_sight_text: str | None = None,
) -> ThreadPerkHolding:
    """Buy ``perk`` for ``thread`` with its free perk points.

    Locks the owner's sheet and the thread, then refuses in order: a perk already held; a perk
    that does not fit; a Motif without the perk's facet; a thread below the perk's level; too
    few resonance points; too few free points; the same perk on another thread; a vow that is
    not a primary vow; a required perk the thread does not hold; and a requirement row she does
    not meet. A refunded row for the same perk is reused: each of its texts is kept when the
    text is None, and replaced when one is sent, a blank one included.
    A perk with a discovery achievement or codex entry then fires the first-holder beat.

    Raises:
        ThreadPerkError: a subclass naming the rule the buy breaks.
    """
    from world.progression.services.spends import (  # noqa: PLC0415
        check_requirements_for_thread_perk,
    )

    with transaction.atomic():
        _lock_owner(thread.owner_id)
        live = Thread.objects.select_for_update().filter(pk=thread.pk, retired_at__isnull=True)
        if not list(live.values_list("pk", flat=True)):
            raise PerkDoesNotFit
        reader = _FitReader(thread)
        standing = _standing(thread, _earned(thread.level))
        _refuse_unless_fits(thread, perk, reader, standing)
        _refuse_unless_resonant(thread, perk, standing)
        cost = perk_cost(perk)
        _refuse_unless_free(thread, perk, cost)
        if thread.target_kind == TargetKind.COVENANT_ROLE and not reader.is_primary_vow:
            raise PerkNeedsPrimaryVow
        met, failed = check_requirements_for_thread_perk(thread.owner.character, perk)
        if not met:
            raise PerkRequirementsUnmet(failed)
        holding = _write_holding(
            thread,
            perk,
            cost,
            custom_name,
            custom_description,
            custom_look_text=custom_look_text,
            custom_sight_text=custom_sight_text,
        )
        sync_thread_perks(thread.owner)
    _fire_discovery_if_authored(thread, perk)
    return holding


def _write_holding(  # noqa: PLR0913 - the holding's own columns
    thread: Thread,
    perk: ThreadPerk,
    cost: int,
    custom_name: str | None,
    custom_description: str | None,
    *,
    custom_look_text: str | None = None,
    custom_sight_text: str | None = None,
) -> ThreadPerkHolding:
    existing = ThreadPerkHolding.objects.filter(thread=thread, perk=perk).first()
    if existing is None:
        return ThreadPerkHolding.objects.create(
            thread=thread,
            perk=perk,
            custom_name=custom_name or "",
            custom_description=custom_description or "",
            custom_look_text=custom_look_text or "",
            custom_sight_text=custom_sight_text or "",
            points_spent=cost,
        )
    existing.refunded_at = None
    existing.points_spent = cost
    # None keeps what she wrote before; a blank she sent clears it.
    if custom_name is not None:
        existing.custom_name = custom_name
    if custom_description is not None:
        existing.custom_description = custom_description
    if custom_look_text is not None:
        existing.custom_look_text = custom_look_text
    if custom_sight_text is not None:
        existing.custom_sight_text = custom_sight_text
    existing.save(
        update_fields=[
            "refunded_at",
            "points_spent",
            "custom_name",
            "custom_description",
            "custom_look_text",
            "custom_sight_text",
        ]
    )
    return existing


# ---------------------------------------------------------------------------
# Refunding and renaming


def in_a_fight(sheet: CharacterSheet) -> bool:
    """True while the character is an active fighter in a combat encounter or a battle."""
    from world.battles.round_context import resolve_battle_round_context  # noqa: PLC0415
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    return (
        resolve_combat_round_context(sheet) is not None
        or resolve_battle_round_context(sheet) is not None
    )


def _scene_runs_here(sheet: CharacterSheet) -> bool:
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    return get_active_scene(sheet.character.location) is not None


def _spend_refund_action_points(sheet: CharacterSheet) -> None:
    from world.action_points.models import ActionPointPool  # noqa: PLC0415

    cost = thread_perk_config().refund_ap_cost
    if cost == 0:
        return
    pool = ActionPointPool.get_or_create_for_character(sheet.character)
    if pool is None or not pool.spend(cost):
        raise PerkRefundNeedsActionPoints(cost, pool.current if pool is not None else 0)


def refund_thread_perk(holding: ThreadPerkHolding) -> int:
    """Refund a held perk and return the points it gave back.

    Refused while a scene runs in her room or she is in a fight, and while a held perk on the
    thread requires this one. Spends ``ThreadPerkConfig.refund_ap_cost`` action points. Sets
    ``refunded_at`` and zeroes ``points_spent``; the row and the text she wrote stay.

    Raises:
        PerkNotHeld: the holding is already refunded.
        PerkRefundInScene, PerkRefundBlockedByUpgrade, PerkRefundNeedsActionPoints
    """
    thread = holding.thread
    sheet = thread.owner
    if holding.refunded_at is not None:
        raise PerkNotHeld
    if in_a_fight(sheet) or _scene_runs_here(sheet):
        raise PerkRefundInScene
    with transaction.atomic():
        _lock_owner(sheet.pk)
        still_held = ThreadPerkHolding.objects.select_for_update().filter(
            pk=holding.pk, refunded_at__isnull=True
        )
        if not list(still_held.values_list("pk", flat=True)):
            raise PerkNotHeld
        upgrade = (
            ThreadPerkHolding.objects.filter(thread=thread, perk__requires_id=holding.perk_id)
            .held()
            .select_related("perk")
            .first()
        )
        if upgrade is not None:
            raise PerkRefundBlockedByUpgrade(display_text(upgrade)[0])
        _spend_refund_action_points(sheet)
        returned = holding.points_spent
        holding.refunded_at = timezone.now()
        holding.points_spent = 0
        holding.save(update_fields=["refunded_at", "points_spent"])
        sync_thread_perks(sheet)
    return returned


def rename_thread_perk(
    holding: ThreadPerkHolding,
    custom_name: str,
    custom_description: str,
    *,
    custom_look_text: str | None = None,
    custom_sight_text: str | None = None,
) -> ThreadPerkHolding:
    """Set the words she gave a held perk, at no cost. Blank shows staff's.

    A look or sight text of None keeps the one she wrote.
    """
    if holding.refunded_at is not None:
        raise PerkNotHeld
    holding.custom_name = custom_name
    holding.custom_description = custom_description
    if custom_look_text is not None:
        holding.custom_look_text = custom_look_text
    if custom_sight_text is not None:
        holding.custom_sight_text = custom_sight_text
    holding.save(
        update_fields=[
            "custom_name",
            "custom_description",
            "custom_look_text",
            "custom_sight_text",
        ]
    )
    return holding


# ---------------------------------------------------------------------------
# How a held perk looks on a persona (#5403)


def set_perk_shown(holding: ThreadPerkHolding, persona: Persona | None, shown: bool) -> None:
    """Switch a held perk on or off for one of its owner's personas.

    Raises:
        PerkNotHeld: the holding is refunded.
        PerkPersonaNotOwn: the persona is not the holding owner's.
    """
    if holding.refunded_at is not None:
        raise PerkNotHeld
    if persona is None or persona.character_sheet_id != holding.thread.owner_id:
        raise PerkPersonaNotOwn
    if shown:
        ThreadPerkShown.objects.get_or_create(holding=holding, persona=persona)
        return
    for row in ThreadPerkShown.objects.filter(holding=holding, persona=persona):
        row.delete()


def persona_pronouns(persona: Persona) -> PronounsData:
    """The pronouns the persona goes by now, for filling a line told about it."""
    from world.forms.services.appearance import shown_claims  # noqa: PLC0415

    return shown_claims(persona.character_sheet, persona=persona).pronouns.for_lines()


def _first_filled(texts: Iterable[str], name: str, pronouns: PronounsData | None) -> str:
    """The first of ``texts`` that fills for this persona, or ''."""
    for text in texts:
        line = fill_persona_line(text, name, pronouns)
        if line is not None:
            return line
    return ""


def _upgraded_chain(
    row: ThreadPerkHolding, by_thread_perk: dict[tuple[int, int], ThreadPerkHolding]
) -> list[ThreadPerkHolding]:
    """The held rows ``row`` upgrades on its thread: the perk it requires, then further down."""
    chain: list[ThreadPerkHolding] = []
    seen = {row.perk_id}
    perk_id = row.perk.requires_id
    while perk_id is not None and perk_id not in seen:
        below = by_thread_perk.get((row.thread_id, perk_id))
        if below is None:
            break
        chain.append(below)
        seen.add(perk_id)
        perk_id = below.perk.requires_id
    return chain


def shown_perk_text(
    persona: Persona,
    name: str,
    *,
    thread_id: int | None = None,
    pronouns: PronounsData | None = None,
) -> ShownPerkText:
    """What the perks switched on for ``persona`` add to a look and to a magical sight.

    Only held and active perks switched on for this persona count. Each line is the player's,
    else the one the player wrote for the perk it upgrades, else staff's; a text that cannot be
    filled is passed over. A shown upgrade replaces the lines of the perk it upgrades: its eye
    line when it has one, and its whole sight entry. A sight entry carries the staff name only,
    never the player's name or description.

    ``name`` is the persona's presented name. ``thread_id`` keeps only the perks held on that
    thread. A persona with nothing switched on costs one query. ``pronouns`` are those the
    persona goes by, from a caller that has read its face; without them they are read only
    when a line will be filled.
    """
    # Every read here is a cached list, so a look that asks again costs nothing (#5403).
    shown = {row.holding_id for row in persona.cached_shown_perks}
    if not shown:
        return ShownPerkText()
    handler = persona.character_sheet.character.threads
    threads = [thread for thread in handler.all() if thread_id is None or thread.pk == thread_id]
    holdings = [
        row for thread in threads for row in thread.cached_perk_holdings if row.refunded_at is None
    ]
    rows_by_thread = {
        thread.pk: [
            (resonance.pk, resonance.affinity_id, amount)
            for resonance, amount in handler.rows_of(thread)
        ]
        for thread in threads
    }
    active = {
        (rows[0].thread_id, perk_id)
        for rows, perk_ids in _active_by_thread_batched(holdings, rows_by_thread)
        for perk_id in perk_ids
    }
    by_thread_perk = {(row.thread_id, row.perk_id): row for row in holdings}
    rows = [row for row in holdings if row.pk in shown and (row.thread_id, row.perk_id) in active]
    if not rows:
        return ShownPerkText()
    pronouns = pronouns or persona_pronouns(persona)
    look: dict[int, str] = {}
    sight: dict[int, str] = {}
    replaced_look: set[int] = set()
    replaced_sight: set[int] = set()
    for row in rows:
        chain = _upgraded_chain(row, by_thread_perk)
        required = chain[0] if chain else None
        look[row.pk] = _first_filled(
            (
                row.custom_look_text,
                required.custom_look_text if required else "",
                row.perk.look_text,
            ),
            name,
            pronouns,
        )
        sight[row.pk] = _first_filled(
            (
                row.custom_sight_text,
                required.custom_sight_text if required else "",
                row.perk.sight_text,
            ),
            name,
            pronouns,
        )
        replaced_sight.update(below.pk for below in chain)
        if look[row.pk]:
            replaced_look.update(below.pk for below in chain)
    return ShownPerkText(
        look_lines=[look[row.pk] for row in rows if look[row.pk] and row.pk not in replaced_look],
        sight_lines=[
            PerkSightLine(staff_name=row.perk.name, line=sight[row.pk])
            for row in rows
            if row.pk not in replaced_sight
        ],
    )


def preview_perk_lines(
    thread: Thread, perk: ThreadPerk, custom_look_text: str, custom_sight_text: str
) -> PerkPreview:
    """How these texts would read on the persona the thread's owner is wearing now.

    A blank text previews what stands in for it. A text that cannot be saved previews nothing.

    Raises:
        PerkDoesNotFit: the perk is not offered to this thread.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if not perk_is_offered(thread, perk):
        raise PerkDoesNotFit
    persona = active_persona_for_sheet(thread.owner)
    pronouns = persona_pronouns(persona)
    required = (
        ThreadPerkHolding.objects.filter(thread=thread, perk_id=perk.requires_id).held().first()
        if perk.requires_id is not None
        else None
    )

    def preview(typed: str, inherited: str, staff: str) -> str:
        if persona_line_problem(typed):
            return ""
        return _first_filled((typed, inherited, staff), persona.name, pronouns)

    return PerkPreview(
        persona_name=persona.name,
        look_line=preview(
            custom_look_text.strip(),
            required.custom_look_text if required else "",
            perk.look_text,
        ),
        sight_line=preview(
            custom_sight_text.strip(),
            required.custom_sight_text if required else "",
            perk.sight_text,
        ),
    )


# ---------------------------------------------------------------------------
# Conditions


def retire_threads(threads: Sequence[Thread], when: datetime) -> list[CharacterSheet]:
    """Retire each thread on its own row and return the owners, for a perk sync.

    A queryset ``update`` writes the table and leaves the identity-mapped ``Thread`` saying it
    is live, so ``sync_thread_perks`` would keep the thread's perks active until a restart.
    Saving each row keeps the cached thread true, and each owner's thread handler is cleared
    so pulls and passives stop listing the retired threads. The caller syncs the owners.
    """
    owners: dict[int, CharacterSheet] = {}
    for thread in threads:
        thread.retired_at = when
        thread.save(update_fields=["retired_at"])
        owners[thread.owner_id] = thread.owner
    for owner in owners.values():
        owner.character.threads.invalidate()
    return list(owners.values())


def drop_perk_conditions(threads: Sequence[Thread]) -> list[CharacterSheet]:
    """Remove the conditions the perks on ``threads`` gave, before the threads are deleted.

    Deleting a thread deletes its holdings, and ``sync_thread_perks`` reads holdings, so no
    later sync could find a condition left behind. Call this, delete the threads, then sync
    each owner returned: a perk on another thread that gives the same condition puts it back.
    """
    from world.conditions.services import remove_condition  # noqa: PLC0415

    owners: dict[int, CharacterSheet] = {}
    rows = ThreadPerkHolding.objects.filter(
        thread__in=threads, perk__condition_template__isnull=False
    ).select_related("thread__owner", "perk__condition_template")
    for row in rows:
        owner = row.thread.owner
        owners[owner.pk] = owner
        remove_condition(owner.character, row.perk.condition_template, include_suppressed=True)
    return list(owners.values())


def resync_all_perk_holders() -> None:
    """Bring every perk holder's conditions in line, after staff edit the perk points table.

    The points a thread has earned decide whether a perk that needs resonance points is
    active, so a changed row can turn a held perk on or off for anyone.
    """
    holders = {
        row.thread.owner_id: row.thread.owner
        for row in ThreadPerkHolding.objects.held().select_related("thread__owner")
    }
    for sheet in holders.values():
        sync_thread_perks(sheet)


def resync_perk_holders(perk: ThreadPerk, previous_template_id: int | None = None) -> None:
    """Bring every holder's condition in line after staff edit a perk.

    Staff can change what makes a perk active (its resonance points, the perk it requires) or
    swap its condition. ``previous_template_id`` is the condition the perk carried before the
    edit: when it differs from the perk's condition now, each holder's instance of the old one
    is removed, since the sync only looks at the condition a perk carries today.
    """
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import remove_condition  # noqa: PLC0415

    holders = {
        row.thread.owner_id: row.thread.owner
        for row in ThreadPerkHolding.objects.filter(perk=perk).select_related("thread__owner")
    }
    swapped = previous_template_id is not None and (
        previous_template_id != perk.condition_template_id
    )
    old_template = ConditionTemplate.objects.get(pk=previous_template_id) if swapped else None
    for sheet in holders.values():
        if old_template is not None:
            remove_condition(sheet.character, old_template, include_suppressed=True)
        sync_thread_perks(sheet)


def _active_by_thread(holdings: Sequence[ThreadPerkHolding]) -> dict[int, set[int]]:
    """Active perk ids per thread id, over the held rows among ``holdings``."""
    held_by_thread: dict[int, list[ThreadPerkHolding]] = {}
    for row in holdings:
        if row.refunded_at is None:
            held_by_thread.setdefault(row.thread_id, []).append(row)
    return {
        thread_id: _active_perk_ids(rows[0].thread, rows)
        for thread_id, rows in held_by_thread.items()
    }


def sync_thread_perks(sheet: CharacterSheet) -> None:
    """Bring the perk conditions on the character in line with what each holding is now.

    The only writer of perk conditions. For each holding whose perk carries a condition
    template: apply it when the perk is active and the character lacks it, unsuppress it when
    the perk is active again, suppress it when the perk went inactive (a retired thread, too
    few resonance points, a required perk no longer active), and remove it when the holding
    was refunded. A perk with no template is never touched. A character holding no perk costs
    one query.
    """
    holdings = list(
        ThreadPerkHolding.objects.filter(thread__owner=sheet).select_related(
            "thread", "perk", "perk__condition_template"
        )
    )
    templated = [row for row in holdings if row.perk.condition_template_id is not None]
    if not templated:
        return
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    active = _active_by_thread(holdings)
    character = sheet.character
    instances = {
        instance.condition_id: instance
        for instance in ConditionInstance.objects.filter(
            target=character,
            condition_id__in={row.perk.condition_template_id for row in templated},
        )
    }
    for row in templated:
        _reconcile_condition(
            sheet,
            row,
            instances.get(row.perk.condition_template_id),
            is_active=row.perk_id in active.get(row.thread_id, ()),
        )


def _reconcile_condition(
    sheet: CharacterSheet,
    row: ThreadPerkHolding,
    instance: ConditionInstance | None,
    *,
    is_active: bool,
) -> None:
    """Apply, unsuppress, suppress or remove one perk's condition to match its holding."""
    from world.conditions.handlers import is_active_at  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        apply_condition,
        remove_condition,
        suppress_condition,
        unsuppress_condition,
    )

    character = sheet.character
    template = row.perk.condition_template
    if row.refunded_at is not None:
        if instance is not None:
            remove_condition(character, template, include_suppressed=True)
    elif is_active:
        if instance is None:
            apply_condition(
                character,
                template,
                source_description=row.perk.name,
                modifier_level=level_of(character),
            )
        elif not is_active_at(instance, timezone.now()):
            unsuppress_condition(character, template)
    elif instance is not None and is_active_at(instance, timezone.now()):
        suppress_condition(character, template)


# ---------------------------------------------------------------------------
# What the screens read: the thread's perk list, the sheet's held perks, level news


def perk_is_offered(thread: Thread, perk: ThreadPerk) -> bool:
    """True when the thread's owner may know the perk exists: it is open to the thread or held.

    A perk above the thread's level, for a resonance the thread has none of, or behind an unmet
    requirement is hidden, so a buy that names one is refused as "does not fit" and never says
    the perk exists. A perk held on this or another live thread is not hidden from its holder.
    """
    here, elsewhere = _held_perk_ids(thread)
    if perk.pk in here or perk.pk in elsewhere:
        return True
    return any(row.perk.pk == perk.pk for row in perks_open_to(thread))


def new_perks_open(thread: Thread, old_level: int) -> bool:
    """True when the thread's level now opens a perk its ``old_level`` did not.

    Reads the list the thread is offered now and asks whether any perk on it needs a level
    above ``old_level``. A thread whose level did not rise opens nothing new.
    """
    if thread.level <= old_level:
        return False
    return any(row.perk.min_thread_level > old_level for row in perks_open_to(thread))


def perk_lines_after_imbue(thread: Thread, old_level: int) -> tuple[bool, str]:
    """What an imbue result says about perks: whether perks opened, and the sentences to add.

    The text names the perk points the climb from ``old_level`` earned ("10 perk points
    earned."), and adds ``NEW_PERKS_OPEN_LINE`` when the new level opened a perk she can see.
    It is empty when the climb earned nothing and opened nothing. Telnet and the web both add
    this one text to their result line.
    """
    opened = new_perks_open(thread, old_level)
    gained = _earned(thread.level) - _earned(old_level) if thread.level > old_level else 0
    parts = []
    if gained > 0:
        parts.append(f"{counted(gained, 'perk point')} earned.")
    if opened:
        parts.append(NEW_PERKS_OPEN_LINE)
    return opened, " ".join(parts)


def _inactive_reason(
    thread: Thread,
    holding: ThreadPerkHolding,
    standing: _Standing | None,
) -> str:
    """The short plain line saying why a held perk is not working: retired, short, or blocked."""
    perk = holding.perk
    if thread.retired_at is not None:
        return THREAD_RETIRED_LINE
    needed = perk.required_resonance_points
    if needed and standing is not None:
        have = standing.points_for(perk.resonance_id, perk.affinity_id)
        if have < needed:
            named = perk.resonance or perk.affinity
            return PerkNeedsResonance(
                needed, have, named.name if named is not None else ""
            ).user_message
    if perk.requires_id is not None:
        return f"{perk.requires.name} is inactive."
    return "This perk is inactive."


def _held_states(  # noqa: PLR0913 - reads the caller may already have made
    thread: Thread,
    held: Sequence[ThreadPerkHolding],
    effects: dict[int, list[str]],
    rows: Sequence[_ResonanceRow] | None = None,
    table: BaselineTable | None = None,
    shown: dict[int, list[int]] | None = None,
) -> list[HeldPerkState]:
    """Each held row of one thread with whether it works, why not, and the words to show.

    ``held`` carries its perk, the perk's required perk, resonance and affinity already loaded;
    no query runs per row. ``effects`` is ``perk_effect_lines`` for every perk the caller lists,
    read once. ``rows`` and ``table`` are the thread's resonance rows and the baseline table
    when the caller read them for many threads at once, as is ``shown``
    (``_shown_persona_ids``).
    """
    if shown is None:
        shown = _shown_persona_ids(held)
    by_perk = {holding.perk_id: holding for holding in held}
    active = _active_perk_ids(thread, held, rows, table)
    texts = display_texts(held)
    standing: _Standing | None = None
    if any(
        holding.perk_id not in active and holding.perk.required_resonance_points for holding in held
    ):
        standing = _standing(thread, _earned(thread.level, table), rows)
    states = []
    for holding in held:
        perk = holding.perk
        is_active = holding.perk_id in active
        name, description = texts[holding.pk]
        required = by_perk.get(perk.requires_id) if perk.requires_id is not None else None
        states.append(
            HeldPerkState(
                holding=holding,
                active=is_active,
                inactive_reason="" if is_active else _inactive_reason(thread, holding, standing),
                display_name=name,
                display_description=description,
                requires_name=perk.requires.name if perk.requires is not None else "",
                effects=effects.get(perk.pk, []),
                inherited_look_text=required.custom_look_text if required else "",
                inherited_sight_text=required.custom_sight_text if required else "",
                shown_persona_ids=shown.get(holding.pk, []),
            )
        )
    return states


def _shown_persona_ids(holdings: Sequence[ThreadPerkHolding]) -> dict[int, list[int]]:
    """The personas each held row is switched on for, ``{holding id: [persona id]}``."""
    shown: dict[int, list[int]] = {}
    rows = ThreadPerkShown.objects.filter(holding_id__in=[holding.pk for holding in holdings])
    for holding_id, persona_id in rows.order_by("holding_id", "persona_id").values_list(
        "holding_id", "persona_id"
    ):
        shown.setdefault(holding_id, []).append(persona_id)
    return shown


def _display_queryset() -> ThreadPerkHoldingQuerySet:
    """Held-row queryset with everything a held perk's line reads loaded in the one query."""
    return ThreadPerkHolding.objects.held().select_related(
        "perk", "perk__requires", "perk__resonance", "perk__affinity"
    )


def thread_perk_listing(thread: Thread) -> ThreadPerkListing:
    """The thread's perk screen: points, the perks it holds, the perks it is offered.

    The offered list is ``perks_open_to``; nothing it leaves out is read here. Held rows are read
    through ``held()``. A refund keeps the text the player wrote, so ``refunded_text`` carries it
    for each offered perk the thread once held. The effect lines of every perk listed, held or
    offered, are read together in one call, so the list costs the same queries for any catalog.
    """
    held = list(_display_queryset().filter(thread=thread))
    kept_text = {
        row.perk_id: RefundedPerkText(
            name=row.custom_name,
            description=row.custom_description,
            look_text=row.custom_look_text,
            sight_text=row.custom_sight_text,
        )
        for row in ThreadPerkHolding.objects.filter(thread=thread).exclude(refunded_at__isnull=True)
        if row.custom_name
        or row.custom_description
        or row.custom_look_text
        or row.custom_sight_text
    }
    available = perks_open_to(thread)
    effects = perk_effect_lines(
        {holding.perk_id for holding in held} | {row.perk.pk for row in available}
    )
    return ThreadPerkListing(
        points=perk_points(thread),
        owned=_held_states(thread, held, effects),
        available=[replace(row, effects=effects.get(row.perk.pk, [])) for row in available],
        refunded_text=kept_text,
        refund_ap_cost=thread_perk_config().refund_ap_cost,
    )


def held_perks_for_sheet(sheet: CharacterSheet) -> list[ThreadHeldPerks]:
    """Every held perk on the character's live threads, grouped by thread, in constant queries.

    One query each for the threads, the open relationship labels their names read, the held rows,
    the personas they are switched on for, the threads' resonance rows and the points baselines,
    plus one fixed set of reads for the held perks' effect lines, however many threads there
    are. A thread holding nothing is left out.
    """
    from world.magic.crossing.handlers import (  # noqa: PLC0415
        THREAD_LABEL_RELATED,
        open_labels_by_relationship_id,
        thread_display_name,
    )

    threads = list(
        Thread.objects.filter(owner=sheet, retired_at__isnull=True).select_related(
            *THREAD_LABEL_RELATED
        )
    )
    if not threads:
        return []
    held_by_thread: dict[int, list[ThreadPerkHolding]] = {}
    for row in _display_queryset().filter(thread__in=threads):
        held_by_thread.setdefault(row.thread_id, []).append(row)
    if not held_by_thread:
        return []
    needy = {
        thread_id
        for thread_id, rows in held_by_thread.items()
        if any(row.perk.required_resonance_points for row in rows)
    }
    resonance_rows: dict[int, list[_ResonanceRow]] = {}
    if needy:
        for thread_id, resonance_id, affinity_id, amount in ThreadResonance.objects.filter(
            thread_id__in=needy
        ).values_list("thread_id", "resonance_id", "resonance__affinity_id", "amount"):
            resonance_rows.setdefault(thread_id, []).append((resonance_id, affinity_id, amount))
    table = load_baselines(ModifierLane.THREAD_PERK_POINTS) if needy else None
    labels = open_labels_by_relationship_id(threads)
    effects = perk_effect_lines({row.perk_id for rows in held_by_thread.values() for row in rows})
    shown = _shown_persona_ids([row for rows in held_by_thread.values() for row in rows])
    return [
        ThreadHeldPerks(
            thread=thread,
            thread_name=thread_display_name(thread, labels),
            perks=_held_states(
                thread,
                held_by_thread[thread.pk],
                effects,
                resonance_rows.get(thread.pk, []) if thread.pk in needy else None,
                table,
                shown,
            ),
        )
        for thread in threads
        if thread.pk in held_by_thread
    ]
