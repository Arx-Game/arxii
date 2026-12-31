"""How a mission prices the Legend it pays (#3463, ADR-0249; extracted #3468; #4599).

Legend is settled, not asserted: an authored number is a ceiling and the payout is
priced against what was actually at stake, for whom. The pricing itself is the seam's
(``societies.legend_settlement``): this module only builds the mission-end claim. A mission states
what was at stake in its template's ``risk_tier``, which
``risk_tier_to_renown_risk`` already maps onto the shared ``RenownRisk`` ladder
for the #2051 legend floor. **So a mission is its own settled context** — no
``StakeContractActivation`` is consulted, and none needs to be.

That is what makes the deferred POST_CRON payout tractable. A mission's stakes
contract has long closed by the time the cron runs; if the price depended on an
open activation there would be nothing left to read. It does not.

Both mission Legend paths share this: the terminal renown emission at
resolution time, and the queued ``LEGEND_POINTS`` grant at cron time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from world.societies.constants import LegendStage, RenownRisk, StakeSeverity
from world.societies.legend_settlement import (
    ClaimUnit,
    HeldStake,
    LegendClaim,
    SettlementParticipant,
    SettlementReport,
    settle_legend_for,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.character_sheets.models import CharacterSheet
    from world.missions.models import MissionTemplate
    from world.scenes.models import Persona
    from world.societies.models import LegendSourceType


def mission_settlement_context(
    template: MissionTemplate, sheet: CharacterSheet
) -> tuple[str | None, int]:
    """This earner's PERSONAL risk on this mission, and their station.

    Two scales are in play and they are not the same one. ``risk_tier`` (1-5) is
    how dangerous the mission is; ``level_band_min``/``level_band_max`` are the
    CHARACTER LEVELS it is open to. The threat level comes from the band, not the
    tier — comparing a character's level to a 1-5 tier is apples to oranges,
    and an earlier pass at this (#3463) did exactly that.

    So:

    * **declared risk** is ``risk_tier_to_renown_risk(risk_tier)`` — what the
      mission claims to be worth, on the shared ``RenownRisk`` ladder.
    * **threat level** is ``mission_level`` — the bottom of the band, which is
      where the mission's checks sit (#5405).
    * **personal risk** prices that declaration against THIS earner's level
      through ``compute_effective_risk`` (ADR-0077), which is the same ladder
      shift every other source uses. A level-20 running a mission whose band
      starts at level 4 decays toward None and earns little or nothing, however lethal
      the mission is to the people it was written for. Personal risk is table
      stakes (ADR-0249).
    * **station** is ``min(earner level, threat level)``.

    Returns ``(None, 0)`` for a mission with no band (``level_band_max`` of 0) or
    no tier, which prices
    to no Legend. ``CharacterSheet.current_level`` is 0 for a character with no
    class assignments, which also yields station 0 — correct for a classless NPC.
    """
    from world.missions.constants import risk_tier_to_renown_risk  # noqa: PLC0415
    from world.missions.services.resolution import mission_level  # noqa: PLC0415
    from world.societies.legend_settlement import station_for  # noqa: PLC0415
    from world.stories.services.stakes import compute_effective_risk  # noqa: PLC0415

    tier = int(template.risk_tier or 0)
    if tier <= 0 or int(template.level_band_max or 0) <= 0:
        return None, 0
    threat_level = mission_level(template)
    declared = risk_tier_to_renown_risk(tier)
    level = sheet.current_level
    personal_risk = compute_effective_risk(declared, threat_level, level)
    return personal_risk, station_for(level, threat_level)


def mission_claim_unit(template: MissionTemplate, personal_risk: str) -> ClaimUnit:
    """A mission's stake as the seam reads it: its scope, held in full at its end.

    A mission has no severity of its own: it was won or it was not, and a mission that
    paid its end Legend was won, so the whole of what it put at stake (its scope) was
    held. Its danger is the earner's own (``personal_risk``).
    """
    from world.missions.services.resolution import mission_level  # noqa: PLC0415

    return ClaimUnit(
        effective_risk=personal_risk,
        target_level=mission_level(template),
        stakes=[HeldStake(scope=template.scope, severity=StakeSeverity.REMOVAL)],
    )


def settle_mission_legend(  # noqa: PLR0913 - mirrors the seam's inputs
    *,
    template: MissionTemplate,
    sheet: CharacterSheet,
    persona: Persona,
    title: str,
    source_type: LegendSourceType,
    is_non_lethal: bool,
    amount_ceiling: int | None = None,
) -> SettlementReport:
    """Pay one earner's mission-end Legend through the seam (#4599).

    ``amount_ceiling`` is the author's number on the reward line: a ceiling, never a
    floor (ADR-0249, call 38). A mission with no level band or no tier prices to nothing.
    """
    from world.stories.services.legend_settlement import authored_risk_awards  # noqa: PLC0415

    settled_risk, station = mission_settlement_context(template, sheet)
    if settled_risk is None or station <= 0:
        return SettlementReport(minted=False, reason="the mission has no level band or no tier")
    claim = LegendClaim(
        stage=LegendStage.MISSION_END,
        participants=[
            SettlementParticipant(
                persona=persona, level=sheet.current_level, personal_risk=settled_risk
            )
        ],
        units=[mission_claim_unit(template, settled_risk)],
        risk_awards=authored_risk_awards(),
        amount_ceiling=amount_ceiling or None,
        source_type=source_type,
        title=title,
        is_non_lethal=is_non_lethal,
    )
    return settle_legend_for(claim)


def settle_mission_claim(
    template: MissionTemplate, sheets: Sequence[CharacterSheet], **claim_fields: Any
) -> SettlementReport:
    """Settle a mission-end claim for a party, for a ``LEGEND_AWARD`` effect fired on a mission run.

    ``claim_fields`` are the ``LegendClaim`` fields the effect already worked out (source type,
    title, ceiling, reactions and so on). Each earner is priced at their own danger.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    participants = []
    risks = {}
    for sheet in sheets:
        persona = active_persona_for_sheet(sheet)
        settled_risk, station = mission_settlement_context(template, sheet)
        if persona is None or settled_risk is None or station <= 0:
            continue
        risks[sheet.pk] = settled_risk
        participants.append(
            SettlementParticipant(
                persona=persona, level=sheet.current_level, personal_risk=settled_risk
            )
        )
    if not participants:
        return SettlementReport(minted=False, reason="no earner priced above None on the mission")
    unit_risk = max(risks.values(), key=list(RenownRisk.values).index)
    return settle_legend_for(
        LegendClaim(
            stage=LegendStage.MISSION_END,
            participants=participants,
            units=[mission_claim_unit(template, unit_risk)],
            **claim_fields,
        )
    )
