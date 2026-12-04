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
    ``inherited_look_text`` and ``inherited_sight_text`` are what she wrote for the perk this
    one upgrades. ``shown_persona_ids`` are the personas the perk is switched on for.
    """

    holding: ThreadPerkHolding
    active: bool
    inactive_reason: str
    display_name: str
    display_description: str
    requires_name: str
    effects: list[str]
    inherited_look_text: str = ""
    inherited_sight_text: str = ""
    shown_persona_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class RefundedPerkText:
    """What a player wrote on a perk before refunding it, so a rebuy can show it."""

    name: str = ""
    description: str = ""
    look_text: str = ""
    sight_text: str = ""


@dataclass(frozen=True)
class PerkSightLine:
    """What a magical sight reads about one shown perk: staff's name and the sight line.

    ``line`` is empty when no sight text fills.
    """

    staff_name: str
    line: str


@dataclass(frozen=True)
class ShownPerkText:
    """What the perks switched on for one persona add to a look and to a magical sight.

    ``look_lines`` are the filled eye lines. ``sight_lines`` is for a viewer whose sight
    reads perks, and nobody else.
    """

    look_lines: list[str] = field(default_factory=list)
    sight_lines: list[PerkSightLine] = field(default_factory=list)


@dataclass(frozen=True)
class PerkPreview:
    """How a perk's two texts read on the persona its owner is wearing."""

    persona_name: str
    look_line: str
    sight_line: str


@dataclass(frozen=True)
class ThreadPerkListing:
    """Everything the thread's perk screen reads: the points, the held perks, the open ones.

    ``refunded_text`` maps a perk id to the words a refund kept on this thread, so buying
    the perk again can show them. ``refund_ap_cost`` is the
    action points one refund costs; 0 means it costs none.
    """

    points: PerkPoints
    owned: list[HeldPerkState]
    available: list[OpenPerk]
    refunded_text: dict[int, RefundedPerkText]
    refund_ap_cost: int


@dataclass(frozen=True)
class ThreadHeldPerks:
    """One live thread's held perks, for the character sheet's read-only list."""

    thread: Thread
    thread_name: str
    perks: list[HeldPerkState]
