"""Combat-side adapter for Legend settlement (#4599).

``world.societies.legend_settlement`` owns the rule and knows nothing about combat
(ADR-0010). This module turns a completed ``CombatEncounter`` into the seam's claims:

- **Notable foes** (rules 23 to 26). A boss or hero killer whose level is at least the
  party's average level is a notable foe: "if it's a boss that's a suitable challenge to
  the party or above, that's notable. Random mooks are not." Each notable foe pays ONE
  deed to everyone in the clash ("it'd be collective, everyone"), sized by the best the
  party reached: defeated, wounded (the foe ended below full health) or survived (the foe
  ended at full health and still standing). Nobody earns more for damage or the killing
  blow (rule 5), and no input here names either.
- **An authored award inside a fight** (``LEGEND_AWARD`` in an aftermath pool). It prices
  as a beat share at the fight's size, with only the characters' own lives at stake
  (Personal scope, rule 11): the fight's ``StakesLevel`` is about which GMs may run it, so
  it does not set scope.
"""

from __future__ import annotations

from statistics import mean
from typing import TYPE_CHECKING

from world.combat.constants import COMBAT_RISK_TO_LEGEND, OpponentStatus, OpponentTier
from world.societies.constants import FoeResult, ImpactTier, StakeSeverity
from world.societies.legend_settlement import (
    ClaimUnit,
    HeldStake,
    LegendClaim,
    NotableFoe,
    SettlementParticipant,
    SettlementReport,
    settle_legend_for,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter, CombatOpponent
    from world.societies.models import LegendSourceType

NOTABLE_FOE_TIERS: tuple[str, ...] = (OpponentTier.BOSS, OpponentTier.HERO_KILLER)

#: The foe was beaten, or talked down, which ends the fight as surely.
_BEATEN_STATUSES = (OpponentStatus.DEFEATED, OpponentStatus.WON_OVER)
#: A foe that was removed never faced the party's end of the fight.
_UNSETTLED_STATUSES = (OpponentStatus.REMOVED,)


def combat_source_type() -> LegendSourceType:
    """Lazy ``LegendSourceType`` row for deeds done in a fight (rows are made on first use)."""
    from world.societies.models import LegendSourceType  # noqa: PLC0415

    source_type, _ = LegendSourceType.objects.get_or_create(
        name="Combat",
        defaults={"description": "Deeds done in a fight: notable foes met and beaten."},
    )
    return source_type


def encounter_danger(encounter: CombatEncounter) -> str:
    """The fight's risk level, read on the Legend danger ladder (Lethal is Extreme)."""
    return COMBAT_RISK_TO_LEGEND[encounter.risk_level]


def foe_result(opponent: CombatOpponent) -> str | None:
    """The best the party reached against this foe, or None when it never faced them."""
    if opponent.status in _UNSETTLED_STATUSES:
        return None
    if opponent.status in _BEATEN_STATUSES:
        return FoeResult.DEFEATED
    if opponent.health < opponent.max_health:
        return FoeResult.WOUNDED
    return FoeResult.SURVIVED


def settlement_participants(
    sheets: Sequence[CharacterSheet], *, risk: str, target_level: int
) -> list[SettlementParticipant]:
    """Participants priced against their own level, never the party's average (#3463)."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.stories.services.stakes import compute_effective_risk  # noqa: PLC0415

    participants: list[SettlementParticipant] = []
    for sheet in sheets:
        persona = active_persona_for_sheet(sheet)
        if persona is None:
            continue
        participants.append(
            SettlementParticipant(
                persona=persona,
                level=sheet.current_level,
                personal_risk=compute_effective_risk(risk, target_level, sheet.current_level),
            )
        )
    return participants


def notable_foes(encounter: CombatEncounter, average_level: float) -> list[CombatOpponent]:
    """Boss-tier foes whose level is at least the party's average level (rule 23, call 42)."""
    return [
        opponent
        for opponent in encounter.opponents.all()
        if opponent.tier in NOTABLE_FOE_TIERS and opponent.level >= average_level
    ]


def settle_notable_foes(encounter: CombatEncounter) -> list[SettlementReport]:
    """Pay each notable foe's deed to everyone in the clash. One deed per foe, never per blow."""
    from world.stories.services.legend_settlement import authored_risk_awards  # noqa: PLC0415
    from world.stories.services.lethality import fight_is_non_lethal  # noqa: PLC0415

    sheets = [
        participant.character_sheet
        for participant in encounter.participants.select_related("character_sheet")
    ]
    if not sheets:
        return []
    average = mean(sheet.current_level for sheet in sheets)
    risk = encounter_danger(encounter)
    source_type = combat_source_type()
    awards = authored_risk_awards()
    non_lethal = fight_is_non_lethal(encounter)
    reports: list[SettlementReport] = []
    for opponent in notable_foes(encounter, average):
        result = foe_result(opponent)
        if result is None:
            continue
        claim = LegendClaim(
            foe=NotableFoe(name=opponent.name, result=result),
            participants=settlement_participants(sheets, risk=risk, target_level=opponent.level),
            units=[ClaimUnit(effective_risk=risk, target_level=opponent.level)],
            risk_awards=awards,
            source_type=source_type,
            title=f"{FoeResult(result).label} {opponent.name}",
            scene=encounter.scene,
            is_non_lethal=non_lethal,
        )
        reports.append(settle_legend_for(claim))
    return reports


def encounter_claim_parts(
    encounter: CombatEncounter, sheets: Sequence[CharacterSheet]
) -> tuple[list[SettlementParticipant], list[ClaimUnit], str]:
    """Participants, unit and fight size for an authored award paid inside a fight.

    The stakes are Personal: only the characters' own lives were at stake (rule 11).
    """
    from world.stories.services.legend_settlement import fight_size_for_encounter  # noqa: PLC0415

    risk = encounter_danger(encounter)
    # An encounter with no levelled opponent (a standoff of talkers) is as hard as the party.
    target = max((opponent.level for opponent in encounter.opponents.all()), default=0) or max(
        (sheet.current_level for sheet in sheets), default=0
    )
    unit = ClaimUnit(
        effective_risk=risk,
        target_level=target,
        stakes=[HeldStake(scope=ImpactTier.PERSONAL, severity=StakeSeverity.REMOVAL)],
    )
    return (
        settlement_participants(sheets, risk=risk, target_level=target),
        [unit],
        fight_size_for_encounter(encounter),
    )
