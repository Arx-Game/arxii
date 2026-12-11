"""Types for conjuring a gift's substance (#5018, #5125): the plan a conjuring reads, what it did.

A plan is a pure read: the cast card, the cast's charge, the power lines and the no-technique
conjuring all read the same plan, so what a player is shown is what she pays.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import RoomProfile
    from world.magic.constants import PlaceStage
    from world.magic.models import Gift, Substance
    from world.magic.types.primum import SourcePoints


class SubstanceBlock:
    """Why a plan calls nothing up although she asked to raise the place. Never a refusal."""

    NONE = ""
    #: The place has no room profile to hold a conjuring.
    NO_PLACE = "no_place"
    #: The place already holds her substance at the top step; nothing more can be conjured.
    AT_TOP = "at_top"


class SurroundingsKind:
    """The kinds of line a cast card shows about where she stands (``SurroundingsLine``)."""

    POWER = "power"
    #: "Fire around you" above the source lines (text only).
    HEADING = "heading"
    #: One source of Primum with its signed points in ``amount``.
    SOURCE = "source"
    CONJURE = "conjure"
    BLOCKED = "blocked"
    NEEDS = "needs"
    #: A plain sentence under the total that explains it (text only).
    HINT = "hint"


class MarkOutcome:
    """What a GM's mark did (``mark_substance_present``)."""

    MARKED = "marked"
    ALREADY = "already"
    REMOVED = "removed"
    NO_PLACE = "no_place"


@dataclass(frozen=True)
class SubstancePlan:
    """What conjuring a gift's substance in one room would take and do (#5125).

    ``substance`` is ``None`` for an empty plan: the gift has no substance, the caster has no
    GIFT thread on it, or she stands nowhere. An empty plan changes nothing. ``lines`` are the
    cast's Primum sources with any conjuring already counted in the place.
    """

    substance: Substance | None = None
    gift: Gift | None = None
    thread_level: int = 0
    room: ObjectDB | None = None
    room_profile: RoomProfile | None = None
    #: The Primum of her substance in the place now, before any conjuring.
    current_amount: int = 0
    #: The Primum the conjuring adds (0 when nothing is conjured).
    conjure_amount: int = 0
    blocked: str = SubstanceBlock.NONE
    #: Anima the conjuring adds before her control multiplies it (0 when nothing is conjured).
    conjure_anima: int = 0
    #: What her control over her intensity multiplies the cost by (``anima_cost_multiplier``).
    anima_multiplier: Decimal = Decimal(1)
    #: Percent the place's own magic moves the cost: negative cheaper, positive dearer.
    place_shift_pct: int = 0
    lines: tuple[SourcePoints, ...] = ()

    @property
    def is_empty(self) -> bool:
        return self.substance is None

    @property
    def conjures(self) -> bool:
        """True when this plan raises the place (and costs what it says)."""
        return self.conjure_amount > 0 and not self.blocked

    @property
    def already_present(self) -> bool:
        """She has her substance here already and the plan raises nothing."""
        return not self.is_empty and not self.blocked and self.conjure_amount == 0

    @property
    def uncovered_anima(self) -> int:
        """The anima the conjuring costs once her control has multiplied it."""
        return math.ceil(self.conjure_anima * self.anima_multiplier)

    @property
    def covered_anima(self) -> int:
        """How much of ``conjure_anima`` her control takes off."""
        return max(self.conjure_anima - self.uncovered_anima, 0)

    @property
    def label(self) -> str:
        return self.substance.name if self.substance is not None else ""


@dataclass(frozen=True)
class SubstanceConjuring:
    """What a conjuring actually spent and did, for result lines (#5018, #5125)."""

    label: str
    anima: int
    room_changed: bool
    #: Why nothing was conjured although she asked (``SubstanceBlock``); blank when it was.
    blocked: str = ""


@dataclass(frozen=True)
class SurroundingsLine:
    """One line the cast card shows under its cost (#5018, #5125).

    ``kind``: ``heading`` (text only), ``source`` (signed points in ``amount``), ``power``
    (signed power in ``amount``: the total, or a lone unperceived opposing source),
    ``conjure`` (``anima``; 0 means control covers it), ``blocked``, or ``needs`` (a
    technique's unmet surroundings restriction).
    """

    kind: str
    text: str
    amount: int = 0
    anima: int = 0
    #: The right-hand cost for a conjuring line ("free, your control covers it", "3 anima");
    #: blank for the other kinds.
    detail: str = ""
    #: A ``hint`` line about a place that tests casts (#3771): the stage it speaks about.
    stage: PlaceStage | None = None


@dataclass(frozen=True)
class ConjureOffer:
    """One gift she can conjure the substance of with no technique, priced now (#5018).

    ``effective_cost`` is what she would be charged (her own control taken off, and capped
    at her anima in a non-lethal fight). Never a gate: an offer is shown and pressable
    whatever her anima.
    """

    plan: SubstancePlan
    effective_cost: int
    #: Her anima now, for the row's "Anima: 18 · after: 15" line.
    current_anima: int = 0
    #: The cost before a non-lethal fight caps it at her anima. The charge takes this, so the
    #: anima she lacked reaches Soulfray as a cast's does (#5397). None means the same as
    #: ``effective_cost``.
    uncapped_cost: int | None = None

    @property
    def cost_before_cap(self) -> int:
        return self.effective_cost if self.uncapped_cost is None else self.uncapped_cost

    @property
    def anima_after(self) -> int:
        if not self.plan.conjures:
            return self.current_anima
        return max(self.current_anima - self.effective_cost, 0)

    @property
    def balance_line(self) -> str:
        """ "Anima: 18 · after: 15"."""
        return f"Anima: {self.current_anima} · after: {self.anima_after}"

    @property
    def gift_id(self) -> int:
        return self.plan.gift.pk if self.plan.gift is not None else 0

    @property
    def cost_line(self) -> str:
        if self.plan.blocked == SubstanceBlock.AT_TOP:
            return f"no more {self.plan.label} can be conjured here"
        if self.plan.blocked == SubstanceBlock.NO_PLACE:
            return "this place cannot hold it"
        if not self.plan.conjures:
            return f"{self.plan.label} is already here"
        if self.effective_cost == 0:
            return "free, your control covers it"
        return f"{self.effective_cost} anima"
