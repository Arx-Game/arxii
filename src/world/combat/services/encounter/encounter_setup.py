"""Creating a new encounter and its opening state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import COMBAT_RISK_TO_LEGEND, RiskLevel
from world.combat.models import CombatEncounter

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB


def finalize_new_encounter(
    encounter: CombatEncounter, *, started_by: AccountDB | None = None
) -> None:
    """Apply the post-creation defaults every "scene-anchored, no explicit room" creation
    caller needs (#3388).

    Extracted from the web ViewSet's ``perform_create`` (#3067) so telnet's
    ``CreateEncounterAction`` gets identical defaulting behavior instead of a second,
    drifting copy. Defaults ``room`` from ``encounter.scene.location`` when the caller
    didn't supply one — every OTHER encounter-creation call site (world.combat.duels,
    world.combat.cast_seed) always threads an explicit room; this is the one shape where
    the caller doesn't have one yet — then assigns the default EscalationCurve via
    ``assign_default_escalation_curve``. An explicit room already set on ``encounter``
    before this call always wins (unchanged from the pre-extraction behavior).

    ``started_by`` is the GM whose choice the fight is. A fight started with no risk named has
    the model's default, which can be above that GM's level, so it is lowered to Low (#5034).
    A risk the GM did name is refused before this, in the serializer. Callers that set an
    authored risk themselves pass nobody.
    """
    from world.combat.escalation import assign_default_escalation_curve  # noqa: PLC0415
    from world.gm.services import danger_problem  # noqa: PLC0415

    if danger_problem(started_by, COMBAT_RISK_TO_LEGEND[encounter.risk_level]):
        encounter.risk_level = RiskLevel.LOW
        encounter.save(update_fields=["risk_level"])

    if encounter.room_id is None and encounter.scene.location_id is not None:
        encounter.room = encounter.scene.room
        encounter.save(update_fields=["room"])
    assign_default_escalation_curve(encounter)
