"""Thread perk costs (#4458; moved from ``world.covenants.focus_picks``, #4759).

A perk's cost is worked out from its ``value`` and its limits, never stored.
"""

from __future__ import annotations

from collections.abc import Iterable
from math import prod
from typing import TYPE_CHECKING

from world.covenants.constants import (
    FOCUS_PICK_FREQUENCY_LIMIT_KINDS,
    FOCUS_PICK_LIMIT_FREQUENCY_FULL,
    FOCUS_PICK_REDUCTION_LIMIT_KINDS,
)

if TYPE_CHECKING:
    from world.magic.models.perks import ThreadPerk, ThreadPerkLimit

#: The lowest cost any perk can have, however many limits it carries.
MIN_PERK_COST = 1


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
