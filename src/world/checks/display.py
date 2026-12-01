"""The check card: what a screen shows about a check before the roll.

``describe_check`` answers one question for every surface: given a character, a check
type, a difficulty and the consequences that can follow, what is the difficulty word, the
gap, the chance of each success level, each result's outcomes and the modifier lines.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from world.checks.constants import ModifierDirection, ModifierSize, ModifierSourceKind
from world.checks.modifier_values import ValueTable, load_value_table

if TYPE_CHECKING:
    from actions.models import ConsequencePool
    from actions.types import WeightedConsequence
    from world.checks.outcome_models import ConsequenceOutcomeModifier
    from world.checks.types import ModifierContribution


class HasSourceKind(Protocol):
    """A modifier row that names its source kind."""

    source_kind: str


STAFF_ONLY_SOURCE_KINDS = frozenset({ModifierSourceKind.ROLLMOD})
ROLLER_ONLY_SOURCE_KINDS = frozenset({ModifierSourceKind.BOTCH_IMMUNITY})


@dataclass(frozen=True)
class CardOutcome:
    """One outcome inside a result: its label (None while hidden) and its share."""

    label: str | None
    hidden: bool
    can_kill: bool
    weight_percent: int  # share inside its success level, whole percent


@dataclass(frozen=True)
class CardResult:
    """One success level of the card: its name, its chance and its outcomes."""

    success_level: int
    name: str  # CheckOutcome.name
    chance_percent: int | None  # None when no chart was found
    can_kill: bool
    outcomes: list[CardOutcome]


@dataclass(frozen=True)
class ModifierLine:
    """One modifier as a size word and a direction."""

    label: str
    size: str  # ModifierSize label, "" for a note
    direction: str  # ModifierDirection value


@dataclass(frozen=True)
class CheckCard:
    """Everything a screen shows about a check before it is rolled."""

    check_name: str
    difficulty_word: str | None  # None for a contest or when no chart was found
    rank_gap: int | None  # None exactly when difficulty_word is None
    can_kill: bool
    results: list[CardResult]  # best success level first
    modifiers: list[ModifierLine]


def visible_modifier_rows[T: HasSourceKind](
    rows: Sequence[T], *, is_staff: bool, is_roller: bool
) -> list[T]:
    """
    One visibility rule for modifier rows, used by the stored outcome's serializer and the
    check card.
    """
    if is_staff:
        return list(rows)
    hidden = STAFF_ONLY_SOURCE_KINDS
    if not is_roller:
        hidden = hidden | ROLLER_ONLY_SOURCE_KINDS
    return [row for row in rows if row.source_kind not in hidden]


def modifier_size(
    value: int, own_size: int | None, roller_level: int, table: ValueTable
) -> ModifierSize | None:
    """The size word of a modifier worth ``value`` points, or None when it counted for nothing.

    A modifier with its own size reads as that size. Otherwise each size's worth at the
    roller's level (at least 1) is read from ``table`` and the nearest worth to the
    modifier's magnitude wins, the smaller size on a tie. A magnitude above the largest
    worth reads as the largest size. With no worth defined for any size the word is the
    smallest size.
    """
    if value == 0:
        return None
    if own_size is not None:
        return ModifierSize(own_size)
    level = max(roller_level, 1)
    worths: dict[ModifierSize, int] = {}
    for size in ModifierSize:
        worth = table.value(level, size.value)
        if worth is not None:
            worths[size] = worth
    if not worths:
        return min(ModifierSize)
    magnitude = abs(value)
    return min(worths, key=lambda size: (abs(worths[size] - magnitude), size.value))


def modifier_lines(
    rows: Sequence[ModifierContribution | ConsequenceOutcomeModifier],
    *,
    roller_level: int,
    table: ValueTable | None = None,
) -> list[ModifierLine]:
    """``rows`` as size words with a direction; a row that counted for nothing is left off.

    A "Cannot botch" row is kept as a note with no size.
    """
    table = load_value_table() if table is None else table
    lines: list[ModifierLine] = []
    for row in rows:
        size = modifier_size(row.value, row.size, roller_level, table)
        if size is not None:
            direction = ModifierDirection.BONUS if row.value > 0 else ModifierDirection.PENALTY
            lines.append(
                ModifierLine(label=row.source_label, size=size.label, direction=direction.value)
            )
        elif row.source_kind == ModifierSourceKind.BOTCH_IMMUNITY:
            lines.append(
                ModifierLine(
                    label=row.source_label, size="", direction=ModifierDirection.NOTE.value
                )
            )
    return lines


def pool_rows(pool: ConsequencePool | None) -> list[WeightedConsequence]:
    """The weighted consequences of ``pool``, with inheritance resolved; none for no pool."""
    if pool is None:
        return []
    from actions.services import get_effective_consequences  # noqa: PLC0415

    return get_effective_consequences(pool)
