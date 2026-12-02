"""Result types for standoff verbs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.checks.types import CheckResult, ModifierBreakdown
    from world.magic.types.place_conditions import PlaceResist
    from world.magic.types.techniques import SoulfrayWarning
    from world.standoffs.models import StandoffReveal


@dataclass(frozen=True)
class StandoffActionResult:
    """What a standoff verb did. ``success`` is False when the verb was refused or failed."""

    success: bool
    message: str
    success_level: int | None = None
    revealed: list[StandoffReveal] = field(default_factory=list)
    fight_started: bool = False
    settled: bool = False
    morale_line: str = ""
    # The credit line for what the terms that ended the standoff earned (#4323): sent to the
    # room after the verb's own line; empty when the terms did not end it or earned nothing.
    credit_line: str = ""
    # Room lines from testing the causes after the verb, in order: a Territory group's
    # "losing patience" warning (#4415), then the attack line if the fight began.
    cause_lines: list[str] = field(default_factory=list)
    # Set when a display stopped at the Soulfray checkpoint; the press may be re-sent
    # with ``confirm_soulfray_risk`` to accept it.
    soulfray_warning: SoulfrayWarning | None = None
    # What a place did to a display's cast (#3771): sent to the caster after the room line.
    place_resists: tuple[PlaceResist, ...] = ()
    # The roll the verb made and the modifiers it gathered, for the action to record against
    # the room's line (None for a verb that rolled nothing or was refused).
    check_result: CheckResult | None = None
    check_breakdown: ModifierBreakdown | None = None


@dataclass(frozen=True)
class DisplayCast:
    """What a display-of-power cast resolved to; ``use_technique`` reads ``check_result``."""

    check_result: CheckResult
