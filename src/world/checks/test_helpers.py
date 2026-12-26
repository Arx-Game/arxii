"""Test-only helpers for forcing CheckOutcomes in pipeline tests.

NOT a production code path. ``perform_check`` reads the thread-local
override (set by ``force_check_outcome``) and clears it on first use;
the context manager yields a CheckCapture object the test can inspect
to verify what ``check_type``, ``target_difficulty``, skill terms and
``extra_modifiers`` perform_check was about to use. ``CheckCapture.calls``
keeps one entry per ``perform_check`` call, so a test can count the rolls an
act made and read each one's skill terms (#5308).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from unittest.mock import MagicMock

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm
    from world.traits.models import CheckOutcome


_local = threading.local()


def make_check_double_recordable(check_result: MagicMock) -> None:
    """Give a hand-built check result the fields a stored roll reads.

    A resolved action records every rolled step, so a double needs a real ``CheckType``,
    no chart (no difficulty word or rank gap, no wheel bands), no standing (no odds) and no
    modifier breakdown.
    """
    from world.checks.factories import CheckTypeFactory

    check_result.check_type = CheckTypeFactory()
    check_result.chart = None
    check_result.standing = None
    check_result.breakdown = None


def recordable_check_double(**attributes: object) -> MagicMock:
    """A ``MagicMock`` check result with ``attributes`` that a stored roll can hold.

    ``make_check_double_recordable`` applied to a new double, for a patched roll that hands
    back a result inline.
    """
    from unittest.mock import MagicMock

    check_result = MagicMock(**attributes)
    make_check_double_recordable(check_result)
    return check_result


def make_check_result(  # noqa: PLR0913 - one keyword per field a test varies
    success_level: int,
    *,
    check_type: CheckType | None = None,
    outcome: CheckOutcome | None = None,
    total_points: int = 0,
    effective_roll: int = 0,
    rank_difference: int = 0,
) -> CheckResult:
    """A real ``CheckResult`` landing at ``success_level``, for a patched or injected roll.

    Every test that needs a check result gets it here, so a new field on ``CheckResult`` is
    given its test value in this one place. A test names only what it depends on.

    It rolled on no chart, so a stored roll of it has no difficulty word or rank gap. Its
    outcome is ``outcome`` when given, else a saved ``CheckOutcome`` row, one per success
    level. Its points are all trait points. For a roll whose chart gave no outcome, call
    ``.with_outcome(None)`` on the result.

    A real result takes its success level from its outcome, so an ``outcome`` at another
    level than ``success_level`` raises ``ValueError``.
    """
    from world.checks.factories import CheckTypeFactory
    from world.checks.types import CheckResult
    from world.traits.factories import CheckOutcomeFactory

    if outcome is None:
        outcome = CheckOutcomeFactory(
            name=f"<result at {success_level}>", success_level=success_level
        )
    if outcome.success_level != success_level:
        msg = f"{outcome} is at level {outcome.success_level}, not {success_level}."
        raise ValueError(msg)
    return CheckResult(
        check_type=check_type or CheckTypeFactory(),
        outcome=outcome,
        chart=None,
        roller_rank=None,
        target_rank=None,
        rank_difference=rank_difference,
        trait_points=total_points,
        aspect_bonus=0,
        total_points=total_points,
        effective_roll=effective_roll,
    )


def make_player_character(sheet: CharacterSheet) -> CharacterSheet:
    """Give ``sheet`` an open tenure on a roster entry, so it is a player character.

    ``is_player_character`` holds for a sheet held by an account, whatever the player's
    connection state (#4091). Tests that need a character to count as a PC for an obstacle
    or resist (#5093) use this; a bare ``CharacterSheetFactory`` sheet is an NPC.
    """
    from world.roster.factories import RosterEntryFactory, RosterTenureFactory

    entry = RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(roster_entry=entry, end_date=None)
    return sheet


@dataclass(frozen=True)
class CheckCall:
    """The inputs of one ``perform_check`` call, as it was about to use them."""

    check_type: CheckType
    target_difficulty: int | None
    extra_traits: tuple[ExtraTraitTerm, ...]
    extra_modifiers: int | None
    stat_override: str | int | None
    fatigue_penalty: int = 0


@dataclass
class CheckCapture:
    """Records the inputs perform_check was about to use.

    The scalar fields hold the LAST call's inputs; ``calls`` holds every call in order.
    """

    check_type: CheckType | None = None
    target_difficulty: int | None = None
    extra_traits: tuple[ExtraTraitTerm, ...] = ()
    extra_modifiers: int | None = None
    calls: list[CheckCall] = field(default_factory=list)


def _consume_forced_outcome() -> CheckOutcome | None:
    """Read and clear the next thread-local outcome override. Returns None if none left.

    A queue (``force_check_outcome(first, second, ...)``) hands its outcomes out one per
    call; once it is empty, a ``force_every_check_outcome`` outcome, if one is set, answers
    every call after.
    """
    # The attrs are absent until a force context sets them, so read the instance dict.
    state = _local.__dict__
    queue: deque[CheckOutcome] | None = state.get("forced_queue")
    if queue:
        return queue.popleft()
    return state.get("forced_every")


def _record_capture(  # noqa: PLR0913 - one parameter per field of CheckCall
    *,
    check_type: CheckType,
    target_difficulty: int | None,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    extra_modifiers: int | None = None,
    stat_override: str | int | None = None,
    fatigue_penalty: int = 0,
) -> None:
    """Write into the active CheckCapture, if any. No-op outside a force context."""
    # Suppression justified: threading.local attr absent until a force context sets it.
    capture: CheckCapture | None = getattr(_local, "capture", None)  # noqa: GETATTR_LITERAL
    if capture is not None:
        capture.check_type = check_type
        capture.target_difficulty = target_difficulty
        capture.extra_traits = tuple(extra_traits)
        capture.extra_modifiers = extra_modifiers
        capture.calls.append(
            CheckCall(
                check_type=check_type,
                target_difficulty=target_difficulty,
                extra_traits=tuple(extra_traits),
                extra_modifiers=extra_modifiers,
                stat_override=stat_override,
                fatigue_penalty=fatigue_penalty,
            )
        )


@contextmanager
def force_check_outcome(outcome: CheckOutcome, *later: CheckOutcome) -> Iterator[CheckCapture]:
    """Force the NEXT perform_check call to return a CheckResult whose
    ``outcome`` field equals ``outcome``. Yields a CheckCapture that
    records ``check_type`` and ``target_difficulty`` as the call was
    about to use them.

    Single-shot: perform_check consumes the override on first call.
    Subsequent perform_check calls in the same context manager run
    real resolution (the capture object is still updated, though).

    Extra outcomes (``force_check_outcome(first, second)``) queue: the calls take them in
    order, one each, and the call after the last runs real resolution (#5308). The
    capture's ``calls`` lists every call, forced or not.

    NOT a production code path; thread-local only.
    """
    capture = CheckCapture()
    _local.forced_queue = deque((outcome, *later))
    _local.forced_every = None
    _local.capture = capture
    try:
        yield capture
    finally:
        _local.forced_queue = None
        _local.forced_every = None
        _local.capture = None


@contextmanager
def force_every_check_outcome(outcome: CheckOutcome) -> Iterator[CheckCapture]:
    """Force EVERY perform_check call in the context to return ``outcome``.

    For an act whose number of rolls is the thing under test, so no roll is left to the dice.
    Yields the same CheckCapture as ``force_check_outcome``. NOT a production code path;
    thread-local only.
    """
    capture = CheckCapture()
    _local.forced_queue = None
    _local.forced_every = outcome
    _local.capture = capture
    try:
        yield capture
    finally:
        _local.forced_every = None
        _local.capture = None


class SeededLevelLadderMixin:
    """Mixin for a ``TestCase`` whose rolls read an authored difficulty level (#5093).

    An authored difficulty is a level, and a level's points are its CHECK baseline row. A test
    database has no rows until something seeds them, and a database with none reads every
    difficulty as 0. Put this ahead of ``TestCase`` to get the seeded ladder (level 1 is 18
    points, each level 8 wider) before the class's own ``setUpTestData``.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from world.traits.factories import ensure_level_ladder

        super().setUpTestData()  # ty: ignore[unresolved-attribute] - mixed in ahead of TestCase
        ensure_level_ladder()


DOUBLING_LADDER = (10, 30, 70, 150, 310, 630, 1270, 2550, 5110, 10230)


def seed_doubling_ladder() -> None:
    """Replace the CHECK lane's baseline rows with a ladder whose steps double (#5350).

    Level N (1 to 10) is ``DOUBLING_LADDER[N - 1]`` points: 10, 30, 70, 150, ... 10230, so the
    width at level n is ``10 * 2**n``. An evenly spaced ladder cannot tell a walked table from
    one width multiplied out; this one can. Also writes the matching ``CheckRank`` rows 0 to 10.
    No ``LevelTier`` rows are written.
    """
    from world.checks.constants import ModifierLane
    from world.checks.modifier_models import ModifierLevelBaseline
    from world.traits.models import CheckRank

    ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).delete()
    for level, baseline in enumerate(DOUBLING_LADDER, start=1):
        ModifierLevelBaseline.objects.create(
            lane=ModifierLane.CHECK, level=level, baseline=baseline
        )
    for rank in range(11):
        CheckRank.objects.get_or_create(rank=rank, defaults={"name": f"Rank {rank}"})


def set_size_worths() -> None:
    """Make a modifier worth 5, 10 or 15 points read as Minor, Moderate or Large at level 1.

    Replaces the check lane's baseline and size fraction rows. Baseline rows at 10 points a
    level, for levels 1 to 30 (the ladder's top, so a GM word's rank has a step to read), give a
    level width of 10 at every level, and the size fractions 0.5, 1 and 1.5 make the three
    sizes worth 5, 10 and 15.
    """
    from decimal import Decimal

    from world.checks.constants import ModifierLane, ModifierSize
    from world.checks.modifier_models import ModifierLevelBaseline, ModifierSizeFraction

    ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).delete()
    ModifierSizeFraction.objects.filter(lane=ModifierLane.CHECK).delete()
    for level in range(1, 31):
        ModifierLevelBaseline.objects.create(
            lane=ModifierLane.CHECK, level=level, baseline=10 * level
        )
    for size, fraction in (
        (ModifierSize.MINOR, "0.5"),
        (ModifierSize.MODERATE, "1"),
        (ModifierSize.LARGE, "1.5"),
    ):
        ModifierSizeFraction.objects.create(
            lane=ModifierLane.CHECK, size=size, fraction=Decimal(fraction)
        )
