"""Thread perk types (#4458): what a thread's perk points and its open perk list answer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.magic.models.perks import ThreadPerk


@dataclass(frozen=True)
class PerkPoints:
    """A thread's perk points: what its level earned, what held perks cost, what is left.

    ``free`` is never negative: when staff lower a baseline after a buy, spent can exceed
    earned, and nothing is taken away.
    """

    earned: int
    spent: int
    free: int


@dataclass(frozen=True)
class OpenPerk:
    """One perk a thread is offered, with what it costs and what stands in the way.

    ``resonance_points_needed`` and ``resonance_points_have`` are both 0 when the perk needs
    no resonance points. ``requires`` is the perk this one upgrades, and ``requires_held`` says
    whether the thread holds it. ``points_short`` is how many perk points the thread lacks (0
    when the free points cover ``cost``). ``can_buy`` is true only when nothing stands in the way.
    """

    perk: ThreadPerk
    cost: int
    resonance_points_needed: int
    resonance_points_have: int
    requires: ThreadPerk | None
    requires_held: bool
    can_buy: bool
    points_short: int
