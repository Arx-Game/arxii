"""What a harm is, and what it came to (#5691). Imports no services."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.types import ModifierBreakdown
    from world.conditions.models import ConditionTemplate, DamageType
    from world.scenes.models import Interaction


@dataclass(frozen=True)
class HarmTaken:
    """What a harm did as health was lowered, before any injury was rolled.

    A fight's reactions may change health or its maximum before the injuries roll, so what a
    harm came to is fixed here.
    """

    damage_dealt: int = 0  # the whole blow, the part a rule absorbed included
    got_through: int = 0  # what took health below 0: 0 = not lethal, or all of it absorbed
    health_after: int = 0
    max_health: int = 0
    knockout_eligible: bool = False
    death_eligible: bool = False
    permanent_wound_eligible: bool = False


@dataclass
class HarmResult:
    """What a harm came to: the health it took and the injuries it made."""

    taken: HarmTaken = field(default_factory=HarmTaken)
    knocked_out: bool = False
    dying: bool = False
    wounds_applied: list[ConditionTemplate] = field(default_factory=list)
    message: str = ""
    modifier_breakdown: ModifierBreakdown | None = None


@dataclass(frozen=True, kw_only=True)
class Harm:
    """One harm to a character: how much, of what kind, and who caused it.

    ``cause`` is any object, or None when nobody caused it; who may kill whom reads it
    (ADR-0023). Both it and ``damage_type`` are required, so a caller says None out loud.

    A kind of harm overrides only what differs about it: the health rule that moves its number
    (``meter_event``, ``sized_by``), the row its rolls are recorded on (``interaction``), and
    what runs around the injury rolls (``landed``, ``settled``). The steps every harm shares are
    functions of ``deal_harm``, which no kind can override or skip.
    """

    amount: int
    damage_type: DamageType | None
    cause: ObjectDB | None

    meter_event: ClassVar[str] = "damage"

    def sized_by(self, lost: int) -> int:
        """The damage the injuries are judged by, from the health lost and what was absorbed."""
        return lost

    def interaction(self) -> Interaction | None:
        """The row the injury rolls are recorded on. Asked for only when one is rolled."""
        return None

    def landed(self, taken: HarmTaken) -> None:
        """Health has been lowered and no injury is rolled yet."""

    def settled(self, taken: HarmTaken) -> None:
        """The injuries are decided."""


@dataclass(frozen=True, kw_only=True)
class SparingHarm(Harm):
    """Harm that stops at 1 health and so never kills, such as a place's (#3771).

    Its injuries are judged by the whole blow, not by the health it could take.
    """

    meter_event: ClassVar[str] = "nonlethal"

    def sized_by(self, lost: int) -> int:  # noqa: ARG002 - the whole blow, whatever was lost
        return self.amount
