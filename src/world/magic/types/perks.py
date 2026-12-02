"""Thread perk types (#4458): what a thread's perk points and its open perk list answer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.magic.models.perks import ThreadPerk, ThreadPerkHolding
    from world.magic.models.threads import Thread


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
    ``blocked_reason`` is the line the buy would refuse with when her Motif lacks the perk's facet
    or the thread is not her primary vow, and empty otherwise. ``effects`` is the perk's effect
    lines in plain words (``perk_effect_lines``); the listing fills it for every row at once.
    """

    perk: ThreadPerk
    cost: int
    resonance_points_needed: int
    resonance_points_have: int
    requires: ThreadPerk | None
    requires_held: bool
    can_buy: bool
    points_short: int
    blocked_reason: str
    effects: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class HeldPerkState:
    """One held perk as the owner reads it: the row, whether it works, and the words shown.

    ``inactive_reason`` is a short plain line, empty while the perk is active.
    ``display_name`` and ``display_description`` are her own text, else the text she wrote for
    the perk this one upgrades, else staff's. ``requires_name`` names the perk this one
    upgrades, or is empty. ``effects`` is the perk's effect lines in plain words.
    """

    holding: ThreadPerkHolding
    active: bool
    inactive_reason: str
    display_name: str
    display_description: str
    requires_name: str
    effects: list[str]


@dataclass(frozen=True)
class ThreadPerkListing:
    """Everything the thread's perk screen reads: the points, the held perks, the open ones.

    ``refunded_text`` maps a perk id to the ``(custom name, custom description)`` a refund
    kept on this thread, so buying the perk again can show them. ``refund_ap_cost`` is the
    action points one refund costs; 0 means it costs none.
    """

    points: PerkPoints
    owned: list[HeldPerkState]
    available: list[OpenPerk]
    refunded_text: dict[int, tuple[str, str]]
    refund_ap_cost: int


@dataclass(frozen=True)
class ThreadHeldPerks:
    """One live thread's held perks, for the character sheet's read-only list."""

    thread: Thread
    thread_name: str
    perks: list[HeldPerkState]
