"""What a harm is, and what it came to (#5691). Imports no services."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Callable

    from evennia.objects.models import ObjectDB

    from world.checks.types import ModifierBreakdown
    from world.conditions.models import ConditionTemplate, DamageType
    from world.conditions.types import DamageInteractionResult
    from world.scenes.models import Interaction


@dataclass
class HarmResult:
    """What a harm came to: the health it took and the injuries it made.

    The first group is fixed as health is lowered. A fight's reactions may change health or its
    maximum before the injuries roll, and these keep what the harm itself did.
    """

    damage_dealt: int = 0  # the whole blow, the part a rule absorbed included: judges the injury
    health_lost: int = 0  # the health it took: the size of the wound it makes
    got_through: int = 0  # what took health below 0: 0 = not lethal, or all of it absorbed
    health_after: int = 0
    max_health: int = 0
    knockout_eligible: bool = False
    death_eligible: bool = False
    permanent_wound_eligible: bool = False
    damage_interaction: DamageInteractionResult | None = None  # what her conditions made of it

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
    ``row`` returns the Interaction its rolls are recorded on; None records nothing. It is
    called only when an injury is rolled, and more than once when several are.

    A kind of harm overrides only what differs about it. The steps every harm shares are
    functions of ``deal_harm``, which no kind can override or skip.
    """

    amount: int
    damage_type: DamageType | None
    cause: ObjectDB | None
    row: Callable[[], Interaction] | None = None

    can_kill: ClassVar[bool] = True

    def sized_by(self, lost: int) -> int:
        """The damage the injuries are judged by, from the health lost and what was absorbed.

        It decides how bad the injury is. The wound it leaves is the size of the health lost.
        """
        return lost

    def interaction(self) -> Interaction | None:
        """The row an injury roll is recorded on, or None."""
        return self.row() if self.row is not None else None

    def landed(self, result: HarmResult) -> None:
        """Health has been lowered and no injury is rolled yet."""

    def settled(self, result: HarmResult) -> None:
        """The injuries are decided."""


@dataclass(frozen=True, kw_only=True)
class SparingHarm(Harm):
    """Harm that stops at 1 health and so never kills, such as a place's (#3771).

    Its injuries are judged by the whole blow, not by the health it could take. The wound it
    leaves is still the size of the health it took.
    """

    can_kill: ClassVar[bool] = False

    def sized_by(self, lost: int) -> int:  # noqa: ARG002 - the whole blow, whatever was lost
        return self.amount
