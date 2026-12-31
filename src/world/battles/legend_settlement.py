"""Battle-side adapter for Legend settlement (#3467).

``world.societies.legend_settlement`` owns the rule — per-person danger, worth of
what was held, stage, fight size, station, standouts — and knows nothing about battles, so
``societies`` stays the reusable primitive every system points at (ADR-0010).
This module turns a concluded ``Battle`` into that seam's system-agnostic
inputs. ``world.stories.services.legend_settlement`` is the sibling for scene
stakes; ``world.missions.services.legend_pricing`` for missions.

**ADR-0080 is preserved, not contradicted.** That ADR keeps a war's *stakes*
un-scaled by who turned up: a bridge is worth the same whether militia or
legends fight over it, so ``activate_stakes_for_battle`` passes
``scale_by_party_level=False``. That governs what the **objective** is worth.
An individual's **Legend** is a different question — a demigod on that field
still risked nothing personally — so ``personal_risk`` prices the beat's
*declared* risk against each earner's own level. The two rules answer different
questions and hold simultaneously.

**ADR-0122's curation survives.** A battle standout is specifically a
RESCUE/ROUT/BREACH resolved at or above ``STANDOUT_SUCCESS_LEVEL``, on either
side — not any high roll. Battles already record that in
``BattleActionDeclaration``, at a better grain than the generic
``LegendContribution`` ledger, so this reads that rather than adding a third
record of the same thing.
"""

from __future__ import annotations

from dataclasses import replace
import logging
from typing import TYPE_CHECKING

from world.battles.constants import DRAMATIC_KINDS, STANDOUT_SUCCESS_LEVEL
from world.battles.models import BattleActionDeclaration
from world.societies.constants import FightSize, LegendStage
from world.societies.legend_settlement import (
    ClaimUnit,
    LegendClaim,
    SettlementParticipant,
    SettlementReport,
    settle_legend_for,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.battles.models import Battle
    from world.character_sheets.models import CharacterSheet
    from world.societies.models import LegendSourceType
    from world.stories.models import StakeContractActivation

logger = logging.getLogger(__name__)


def activation_for_battle(battle: Battle) -> StakeContractActivation | None:
    """The stakes contract this battle was fought under, if any.

    ``activate_stakes_for_battle`` locks a contract per staked beat linked to
    the battle's scene when the first round opens. ``None`` for an ad-hoc
    battle with no staked beat — which advances nobody, the same rule as
    everywhere: no declared target level, no station.
    """
    from world.stories.models import StakeContractActivation  # noqa: PLC0415

    if battle.scene_id is None:
        return None
    return (
        StakeContractActivation.objects.filter(beat__episode__episode_scenes__scene=battle.scene)
        .order_by("-locked_at")
        .first()
    )


def participants_for_battle(
    battle: Battle,
    sheets: Sequence[CharacterSheet],
    activation: StakeContractActivation,
) -> list[SettlementParticipant]:
    """Build settlement participants from the battle's own action record.

    ``crucial_success_level`` comes from each sheet's best DRAMATIC-kind
    declaration at or above the standout bar — ADR-0122's curation, kept
    deliberately rather than accepting any high roll.

    ``personal_risk`` prices the beat's DECLARED risk against this earner's
    level. Declared, not the activation's effective value, precisely because
    ADR-0080 skipped party scaling there: the war's tier is the honest input,
    and the personal filter is applied per earner on top of it.
    """
    from world.battles.legend_wiring import STANDOUT_TITLES  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.stories.services.stakes import compute_effective_risk  # noqa: PLC0415

    best_dramatic: dict[int, int] = {}
    titles: dict[int, str] = {}
    declarations = BattleActionDeclaration.objects.filter(
        participant__battle=battle,
        resolved=True,
        success_level__gte=STANDOUT_SUCCESS_LEVEL,
        action_kind__in=DRAMATIC_KINDS,
    ).values_list("participant__character_sheet_id", "success_level", "action_kind")
    for sheet_id, success_level, action_kind in declarations:
        current = best_dramatic.get(sheet_id)
        if current is None or success_level > current:
            best_dramatic[sheet_id] = success_level
            # The curated per-kind name travels with the deed. "Daring rescue at
            # Siege of the Salt Marsh" is a better tale than a generic string,
            # and a deed's NAME is what makes it a song.
            titles[sheet_id] = STANDOUT_TITLES[action_kind].format(battle=battle.name)

    target_level = activation.declared_target_level
    participants: list[SettlementParticipant] = []
    for sheet in sheets:
        persona = active_persona_for_sheet(sheet)
        if persona is None:
            logger.info("battle settlement: sheet %s has no active persona; skipping.", sheet.pk)
            continue
        participants.append(
            SettlementParticipant(
                persona=persona,
                level=sheet.current_level,
                crucial_success_level=best_dramatic.get(sheet.pk),
                standout_title=titles.get(sheet.pk),
                personal_risk=compute_effective_risk(
                    activation.declared_risk, target_level, sheet.current_level
                ),
            )
        )
    return participants


def settle_legend_for_battle(
    battle: Battle,
    *,
    winning_sheets: Sequence[CharacterSheet],
    standout_sheets: Sequence[CharacterSheet],
    source_type: LegendSourceType,
) -> SettlementReport:
    """Settle a concluded battle's Legend (a beat share at fight size Battle).

    Won battles pay the winning side a shared deed; a standout pays its actor on either
    side, won or lost: ADR-0122's original point, now the general rule (ADR-0249).
    """
    from world.stories.services.legend_settlement import (  # noqa: PLC0415
        authored_risk_awards,
        held_stakes_for_activation,
    )
    from world.stories.services.lethality import beat_is_non_lethal  # noqa: PLC0415

    activation = activation_for_battle(battle)
    if activation is None:
        logger.info(
            "Battle %s concluded with no staked beat — no station, so no Legend. "
            "An ad-hoc battle advances nobody.",
            battle.pk,
        )
        return SettlementReport(minted=False, reason="battle has no staked beat")

    if beat_is_non_lethal(activation.beat):
        return SettlementReport(minted=False, reason="a non-lethal story pays no Legend")

    held = held_stakes_for_activation(activation)
    story = battle.campaign_story
    awards = authored_risk_awards()

    def _claim(participants: list[SettlementParticipant], stakes: list, title: str) -> LegendClaim:
        return LegendClaim(
            stage=LegendStage.BEAT_SHARE.value,
            participants=participants,
            units=[
                ClaimUnit(
                    effective_risk=activation.declared_risk,
                    target_level=activation.declared_target_level,
                    stakes=stakes,
                )
            ],
            fight_size=FightSize.BATTLE.value,
            risk_awards=awards,
            source_type=source_type,
            title=title,
            scene=battle.scene,
            story=story,
        )

    # The victory deed is the winning side's alone. Standouts are paid by a second claim
    # that holds nothing, so a losing-side rescue still pays (ADR-0122) and a winner's
    # standout stacks on the victory deed instead of replacing it (rule 6).
    reports: list[SettlementReport] = []
    if winning_sheets and held:
        winners = [
            replace(p, crucial_success_level=None, standout_title=None)
            for p in participants_for_battle(battle, winning_sheets, activation)
        ]
        reports.append(settle_legend_for(_claim(winners, held, f"Victory at {battle.name}")))
    standouts = participants_for_battle(battle, standout_sheets, activation)
    reports.append(settle_legend_for(_claim(standouts, [], f"At {battle.name}")))
    return SettlementReport(
        minted=any(r.minted for r in reports),
        reason="; ".join(r.reason for r in reports),
        event=next((r.event for r in reports if r.event is not None), None),
        entries=[e for r in reports for e in r.entries],
        standouts=[e for r in reports for e in r.standouts],
    )
