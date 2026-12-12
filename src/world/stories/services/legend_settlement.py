"""Stakes-contract adapter for Legend settlement (#3463, #4599).

``world.societies.legend_settlement`` owns the *rule* (danger x worth x stage x fight
size) and deliberately knows nothing about stakes contracts, so ``societies`` stays the
reusable primitive every other system points at (ADR-0010). This module is the half that
knows about ``StakeContractActivation``: it turns a locked contract into the
system-agnostic ``LegendClaim`` that seam expects, and calls it. It also prices a
table's story end from every contract that table's run settled (#4599, rules 18 to 21).

Battles, missions, standoffs and the effect handler get their own adapters for the same
reason. The rule is written once; the extraction is written per world.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from world.societies.constants import (
    DEFAULT_FIGHT_SIZE,
    FightSize,
    ImpactTier,
    LegendStage,
    RenownRisk,
    StakeSeverity,
    higher_risk,
    impact_tier_rank,
)
from world.societies.legend_settlement import (
    ClaimUnit,
    HeldStake,
    LegendClaim,
    SettlementParticipant,
    SettlementReport,
    settle_legend_for,
)
from world.stories.constants import StakeResolutionColumn, StakeSubjectKind
from world.stories.models import RiskCalibration, StakeOutcome
from world.stories.services.stakes import compute_effective_risk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Scene
    from world.societies.causal_recognition import RecognitionLabel
    from world.societies.models import LegendEntry, LegendSourceType
    from world.stories.models import BeatCompletion, StakeContractActivation, Story

logger = logging.getLogger(__name__)


def authored_risk_awards() -> dict[str, int]:
    """The staff-authored Legend award per danger step, where one is authored.

    ``RiskCalibration`` is already THE designer-tunable per-risk-tier config, so the
    award for a step belongs beside its bands rather than in a Python constant. A tier
    with no row, or a row at 0, falls back to ``societies.constants.RISK_LEGEND_AWARDS``:
    0 means "not authored", not "this tier pays nothing".
    """
    return {
        risk: int(amount)
        for risk, amount in RiskCalibration.objects.filter(legend_award__gt=0).values_list(
            "risk", "legend_award"
        )
    }


def effective_scope(stake_scope: str, subject_kind: str, story_reach: str) -> str:
    """A stake's scope as settlement reads it: never wider than its story, Personal if jeopardy.

    The write path refuses a wider scope (``validate_stake_scope``); this clamp covers a
    story whose reach was lowered after its stakes were written (#4599, part 4).
    """
    if subject_kind == StakeSubjectKind.PERSONAL_JEOPARDY:
        return ImpactTier.PERSONAL.value
    if impact_tier_rank(stake_scope) > impact_tier_rank(story_reach):
        return story_reach
    return stake_scope


def held_stakes_for_activation(activation: StakeContractActivation) -> list[HeldStake]:
    """The contract's resolved stakes as the seam reads them: scope, severity, held or lost.

    Only stakes that resolved are listed. Unresolved ones are left out rather than
    counted as losses: a contract can be settled before every stake has an outcome, and
    treating "not yet decided" as "lost" would silently underpay. A lost stake is listed
    with a held share of 0, so it adds nothing.
    """
    story = activation.beat.episode.chapter.story
    outcomes = StakeOutcome.objects.filter(activation=activation).select_related("stake")
    return [
        HeldStake(
            scope=effective_scope(
                outcome.stake.scope, outcome.stake.subject_kind, story.impact_tier
            ),
            severity=outcome.stake.severity,
            held_share=1.0 if outcome.column == StakeResolutionColumn.WIN else 0.0,
        )
        for outcome in outcomes
    ]


def lock_risk_after_declaration(activation: StakeContractActivation, declared_after: str) -> str:
    """The risk a participant is priced against: the locked risk or the danger declared after."""
    return higher_risk(str(activation.declared_risk), declared_after)


def participants_for_activation(
    activation: StakeContractActivation,
    sheets: Sequence[CharacterSheet],
    *,
    declared_after: str = RenownRisk.NONE.value,
) -> list[SettlementParticipant]:
    """Build settlement participants from the contract's contribution ledger.

    Each sheet contributes its class level (for station) and its best success_level
    across contributions that served a *crucial* objective (for the standout pass). A
    sheet that acted but never on anything crucial still settles for its share of the
    shared deed; it just cannot be a standout.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.societies.models import LegendContribution  # noqa: PLC0415

    best_crucial: dict[int, int] = {}
    contributions = LegendContribution.objects.filter(
        activation=activation,
        was_crucial=True,
    ).values_list("character_sheet_id", "success_level")
    for sheet_id, success_level in contributions:
        current = best_crucial.get(sheet_id)
        if current is None or success_level > current:
            best_crucial[sheet_id] = success_level

    declared = lock_risk_after_declaration(activation, declared_after)
    participants: list[SettlementParticipant] = []
    for sheet in sheets:
        persona = active_persona_for_sheet(sheet)
        if persona is None:
            logger.info(
                "legend settlement: sheet %s has no active persona; skipping.",
                sheet.pk,
            )
            continue
        participants.append(
            SettlementParticipant(
                persona=persona,
                level=sheet.current_level,
                crucial_success_level=best_crucial.get(sheet.pk),
                # #3463: priced against THIS character's level, not the party average
                # the contract locked. Deliberately computed from the DECLARED risk, so
                # it works for Battle too: ADR-0080 keeps a war's stakes un-scaled by who
                # turned up, but a demigod on that field still risked nothing personally.
                personal_risk=compute_effective_risk(
                    declared, activation.declared_target_level, sheet.current_level
                ),
            )
        )
    return participants


def fight_size_for_beat(beat_id: int, scene: Scene | None) -> str:
    """How big the fight a beat paid for was (rule 16): from the opponents' tiers.

    A boss or hero killer makes it Major, an elite a Fight, anything else a Skirmish. A
    beat with no fight counts as a Fight. A battle never comes through here: it is
    Battle by construction (``battles.legend_settlement``).
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.combat.models import CombatEncounter  # noqa: PLC0415

    query = Q(story_beat_id=beat_id)
    if scene is not None:
        query |= Q(scene=scene)
    encounter = CombatEncounter.objects.filter(query).order_by("-pk").first()
    if encounter is None:
        return DEFAULT_FIGHT_SIZE
    return fight_size_for_encounter(encounter)


def fight_size_for_encounter(encounter: object) -> str:
    """Fight size of one encounter, read from its opponents' tiers."""
    from world.combat.constants import OpponentTier  # noqa: PLC0415

    tiers = set(encounter.opponents.values_list("tier", flat=True))
    if tiers & {OpponentTier.BOSS, OpponentTier.HERO_KILLER}:
        return FightSize.MAJOR.value
    if OpponentTier.ELITE in tiers:
        return FightSize.FIGHT.value
    return FightSize.SKIRMISH.value


def settle_legend_for_activation(  # noqa: PLR0913 - mirrors the seam it adapts
    activation: StakeContractActivation,
    *,
    sheets: Sequence[CharacterSheet],
    source_type: LegendSourceType,
    title: str,
    description: str = "",
    scene: Scene | None = None,
    concealed: bool = False,
    declared_after: str = RenownRisk.NONE.value,
    fight_size: str | None = None,
    **claim_extras: object,
) -> SettlementReport:
    """Settle one staked beat's share of Legend (stage: beat share).

    ``claim_extras`` are the claim fields an authored effect carries (``interaction``,
    ``crime_kinds``, ``named_reactions``, ``archetypes``, ``amount_ceiling``,
    ``outcome_degree``), so a ``LEGEND_AWARD`` that fires inside an open contract keeps them.

    A claim with nothing held still pays standouts: a lost unit still owes a song to
    whoever did something brilliant under pressure while it was being lost.
    """
    story = activation.beat.episode.chapter.story
    participants = participants_for_activation(activation, sheets, declared_after=declared_after)
    claim = LegendClaim(
        stage=LegendStage.BEAT_SHARE.value,
        participants=participants,
        units=[
            ClaimUnit(
                effective_risk=higher_risk(str(activation.effective_risk), declared_after),
                target_level=activation.declared_target_level,
                stakes=held_stakes_for_activation(activation),
            )
        ],
        fight_size=fight_size or fight_size_for_beat(activation.beat_id, scene),
        risk_awards=authored_risk_awards(),
        source_type=source_type,
        title=title,
        description=description,
        scene=scene,
        story=story,
        concealed=concealed,
        **claim_extras,
    )
    return settle_legend_for(claim)


def settle_declared_danger(  # noqa: PLR0913 - mirrors the seam it adapts
    *,
    beat: object,
    sheets: Sequence[CharacterSheet],
    declared_after: str,
    source_type: LegendSourceType,
    title: str,
    description: str = "",
    scene: Scene | None = None,
) -> SettlementReport:
    """Settle a GM-marked beat that locked no contract but had danger declared afterwards.

    Rule 31: a GM may say "that was dangerous" after the fact with no branch written
    ahead. Only the characters' own lives were at stake (Personal, rule 11).
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    story = beat.episode.chapter.story
    target = int(beat.target_level or 0)
    participants = []
    for sheet in sheets:
        persona = active_persona_for_sheet(sheet)
        if persona is None:
            continue
        participants.append(
            SettlementParticipant(
                persona=persona,
                level=sheet.current_level,
                personal_risk=compute_effective_risk(
                    declared_after, target or sheet.current_level, sheet.current_level
                ),
            )
        )
    claim = LegendClaim(
        stage=LegendStage.BEAT_SHARE.value,
        participants=participants,
        units=[
            ClaimUnit(
                effective_risk=declared_after,
                target_level=target or max((p.level for p in participants), default=0),
                stakes=[HeldStake(scope=ImpactTier.PERSONAL.value, severity=StakeSeverity.REMOVAL)],
            )
        ],
        fight_size=fight_size_for_beat(beat.pk, scene),
        risk_awards=authored_risk_awards(),
        source_type=source_type,
        title=title,
        description=description,
        scene=scene,
        story=story,
    )
    return settle_legend_for(claim)


def story_end_units(
    completions: Sequence[BeatCompletion],
    participants: Sequence[SettlementParticipant],
) -> list[ClaimUnit]:
    """One unit per staked beat the table completed in its run (rule 19).

    Each beat brings its own danger and held worth; the sum pays at the story-end size.
    """
    units: list[ClaimUnit] = []
    for completion in completions:
        activation = completion.stake_activation
        if activation is None:
            continue
        declared = lock_risk_after_declaration(activation, completion.danger_declared_after)
        units.append(
            ClaimUnit(
                effective_risk=activation.effective_risk,
                target_level=activation.declared_target_level,
                stakes=held_stakes_for_activation(activation),
                risk_by_persona={
                    p.persona.pk: compute_effective_risk(
                        declared, activation.declared_target_level, p.level
                    )
                    for p in participants
                },
            )
        )
    return units


def settle_story_end(
    *,
    story: Story,
    completions: Sequence[BeatCompletion],
    sheets: Sequence[CharacterSheet],
    source_type: LegendSourceType,
    scene: Scene | None = None,
) -> SettlementReport:
    """Pay a table's bulk Legend when it finishes a story (rules 15, 18, 19, 20, 21).

    The ending is an aggregate of the table's own beats, settled at their final beat. A
    disaster still pays for the stakes that were held along the way, because a lost
    stake adds nothing and a held one still does.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    participants: list[SettlementParticipant] = []
    for sheet in sheets:
        persona = active_persona_for_sheet(sheet)
        if persona is None:
            continue
        # No crucial_success_level: standouts were paid at their own beats.
        participants.append(SettlementParticipant(persona=persona, level=sheet.current_level))
    units = story_end_units(completions, participants)
    if not units:
        return SettlementReport(minted=False, reason="the table settled no staked beat")
    claim = LegendClaim(
        stage=LegendStage.STORY_END.value,
        participants=participants,
        units=units,
        risk_awards=authored_risk_awards(),
        source_type=source_type,
        title=f"The end of {story.title}",
        description=story.description,
        scene=scene,
        story=story,
    )
    return settle_legend_for(claim)


def attach_causal_recognition(
    activation: StakeContractActivation, entries: Sequence[LegendEntry]
) -> dict[int, list[RecognitionLabel]]:
    """Attach authored causal labels to already-settled entries.

    This adapter is intentionally reward-neutral: it delegates to the
    societies recognition ledger and never creates a Legend deed or changes
    its value. Ordinary completion calls it after ``settle_legend_for_activation``.

    Args:
        activation: The closed story stakes activation being settled.
        entries: Existing ``LegendEntry`` rows returned by settlement.

    Returns:
        A mapping from entry primary key to safe recognition label dataclasses.
    """
    from world.societies.causal_recognition import attach_recognition_labels  # noqa: PLC0415

    return attach_recognition_labels(list(entries), activation)
