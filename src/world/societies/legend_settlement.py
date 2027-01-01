"""Legend settlement: the one seam that prices and mints a deed (#3463, #4599).

**Would bards make songs about this?** That is the whole question this module
answers, from a record of what each character did, never at the moment of an act.

Every Legend award goes through ``settle_legend_for``: stories, battles, the
``LEGEND_AWARD`` effect, standoffs, missions, renown and the Audere crossing each
build one ``LegendClaim`` and this module prices it. Only this module reads the
size table and only it calls ``create_legend_event`` / ``create_solo_deed`` for a
priced deed (honors raise an existing deed through ``raise_deed_by_honor``). The
owned-outputs registry (#5510, once it lands) names both.

For each participant the price is **danger x worth x stage x fight size**
(ADR-4599), every size read from the ``LegendSize`` table:

1. **Danger.** The participant's OWN effective risk, priced against their own level
   (``compute_effective_risk``, ADR-0077), pays the per-tier award. A steep curve
   replaces the old High floor (ADR-0249, amended): None pays nothing, because
   "doing something hugely consequential but risk-free is not legendary"; any
   real chance of death pays something, and the award shrinks steeply as it falls.
2. **Worth of what was held.** Each held stake adds its scope size times its
   severity size. A stake lost adds nothing. A source with no stakes counts as 100%.
3. **Stage.** A beat pays a small share, scaled by the size of its fight; the
   table's final beat pays the bulk (the story end); a mission pays at its end; a
   crossing pays once.
4. **Notable foes** pay every participant danger x the foe deed's size.
5. **Station.** Each deed is stamped ``min(level, threat level)``; not folded into
   the stored value (``LegendEntry.earned_at_level``).
6. **Standouts.** A crucial contribution resolved brilliantly pays its actor a
   solo deed on top, won or lost (ADR-0122).

**Dependency direction (ADR-0010).** ``societies`` is the reusable primitive. This
module takes system-agnostic inputs and imports none of its consumers; each consumer
adapts its own world into a claim.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
import logging
from typing import TYPE_CHECKING

from world.societies.constants import (
    FIGHT_SIZE_KEYS,
    FOE_SIZE_KEYS,
    LEGEND_SIZE_DEFAULTS,
    OUTCOME_SIZE_KEYS,
    RISK_LEGEND_AWARDS,
    SCOPE_SIZE_KEYS,
    SEVERITY_SIZE_KEYS,
    STAGE_SIZE_KEYS,
    LegendStage,
    RenownRisk,
    lower_risk,
)

if TYPE_CHECKING:
    from world.scenes.models import Persona, Scene
    from world.societies.models import LegendEntry, LegendEvent, LegendSourceType
    from world.stories.models import Story

logger = logging.getLogger(__name__)

# FALLBACK defaults only. The authored values live on the
# LegendSettlementConfig singleton (#3463).
#
# STANDOUT_FRACTION: share of a participant's beat share that a standout pays its
# actor. Deliberately small: a consolation, not a second full award.
# STANDOUT_SUCCESS_LEVEL: mirrors battles' bar (ADR-0122), clearly above bare
# success.
STANDOUT_FRACTION = 0.2
STANDOUT_SUCCESS_LEVEL = 2


def _standout_dials() -> tuple[float, int]:
    """Authored (fraction, min success level), falling back to the constants."""
    from django.db import OperationalError, ProgrammingError  # noqa: PLC0415

    from world.societies.models import LegendSettlementConfig  # noqa: PLC0415

    try:
        config = LegendSettlementConfig.get_active_config()
    except (ProgrammingError, OperationalError):
        # Table not yet created (mid-migrate / fresh DB). Narrowly these two -
        # any other failure is a real fault and should surface.
        return STANDOUT_FRACTION, STANDOUT_SUCCESS_LEVEL
    return (
        config.standout_fraction_tenths / 10,
        int(config.standout_min_success_level),
    )


class LegendSizes:
    """The size table, read once per settlement: a row if staff wrote one, else the default."""

    def __init__(self) -> None:
        from django.db import OperationalError, ProgrammingError  # noqa: PLC0415

        from world.societies.models import LegendSize  # noqa: PLC0415

        try:
            self._rows: dict[str, int] = dict(LegendSize.objects.values_list("key", "percent"))
        except (ProgrammingError, OperationalError):
            self._rows = {}

    def fraction(self, key: str) -> float:
        """A size as a fraction: 1.0 is 100%."""
        return self._rows.get(key, LEGEND_SIZE_DEFAULTS[key]) / 100


@dataclass(frozen=True)
class SettlementParticipant:
    """One character present for a settled unit.

    ``level`` is their class level at settlement; ``crucial_success_level`` is
    their best success_level on a contribution that served a crucial objective,
    or None when they made no crucial contribution.
    """

    persona: Persona
    level: int
    crucial_success_level: int | None = None
    #: An authored title for this participant's standout deed, when the source
    #: has a better name for it than the generic one.
    standout_title: str | None = None
    #: This character's OWN effective risk, priced against their level rather than the
    #: party's average (#3463). Consumers compute it; societies must not import the
    #: stories-side pricing (ADR-0010). None falls back to the unit's risk.
    personal_risk: str | None = None


@dataclass(frozen=True)
class HeldStake:
    """One stake of a unit, as the seam needs it: how big, how bad, how much was held."""

    scope: str
    severity: int
    held_share: float = 1.0


@dataclass(frozen=True)
class ClaimUnit:
    """One staked beat's part of a claim.

    ``stakes`` None means the source has no stakes (an Audere Majora crossing): its
    worth counts as 100%. ``risk_by_persona`` overrides each participant's own danger
    for this unit, keyed by persona pk (the story end adds up beats whose danger
    differs per beat).
    """

    effective_risk: str
    target_level: int
    stakes: Sequence[HeldStake] | None = None
    risk_by_persona: Mapping[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class NotableFoe:
    """A boss-tier foe the party met at or above their level (rule 23)."""

    name: str
    result: str


@dataclass(frozen=True)
class LegendClaim:
    """Everything the seam needs to price and mint one deed for a set of participants.

    A claim is either a staged claim (``stage`` set: a beat share, story end, mission
    end or crossing) or a notable-foe claim (``foe`` set).
    """

    participants: Sequence[SettlementParticipant]
    units: Sequence[ClaimUnit]
    source_type: LegendSourceType
    title: str
    stage: str | None = None
    foe: NotableFoe | None = None
    fight_size: str | None = None
    outcome_degree: str | None = None
    #: Authored ``RiskCalibration.legend_award`` per risk tier; the code constants fill gaps.
    risk_awards: Mapping[str, int] = field(default_factory=dict)
    #: An authored row's declared risk (``RenownAwardConfig.risk``): a ceiling on danger.
    risk_ceiling: str | None = None
    #: An authored amount (a mission reward line, an effect's base value): a ceiling on value.
    amount_ceiling: int | None = None
    description: str = ""
    scene: Scene | None = None
    story: Story | None = None
    #: Whether the deed was done in a non-lethal story, which pays none. None when nothing says.
    is_non_lethal: bool | None = None
    concealed: bool = False
    interaction: object | None = None
    crime_kinds: Sequence | None = None
    archetypes: Sequence | None = None
    named_reactions: Sequence = ()


@dataclass(frozen=True)
class SettlementReport:
    """What settlement did, and - when it did nothing - why.

    ``reason`` is always populated, including on success, because "why did this
    pay nothing" is the question staff will actually ask of this system.
    """

    minted: bool
    reason: str
    event: LegendEvent | None = None
    entries: list[LegendEntry] = field(default_factory=list)
    standouts: list[LegendEntry] = field(default_factory=list)


def station_for(participant_level: int, target_level: int) -> int:
    """The lower of what you are and what you faced (#3463 decision 8).

    A level 1 beating a level 2 settles at station 1; a level 2 beating that
    same level 2 settles at station 2 and is paid more for it. A level 2
    beating a level 1 settles at station 1 — the same as the level 1 who beat
    it, which is exactly the point: slumming is inconsequential.
    """
    return max(0, min(participant_level, target_level))


def station_multiplier(station: int) -> int:
    """How much a deed won at ``station`` counts toward advancement.

    Linear in station today: a deed won at station 5 advances you five times as
    far as one won at station 1. Deliberately a code constant rather than an
    authored row — this is not a tuning knob but the rule that you cannot bank
    above your station or by slumming, and authoring it would let that rule be
    edited away. Tuning it is a deploy, and costs nothing retroactively because
    ``LegendEntry.base_value`` is stored UNTUNED and this is applied on read.
    """
    return max(0, station)


def unit_worth(unit: ClaimUnit, sizes: LegendSizes) -> float:
    """What a unit held was worth: each held stake's scope size times its severity size."""
    if unit.stakes is None:
        return 1.0
    return sum(
        sizes.fraction(SCOPE_SIZE_KEYS[stake.scope])
        * sizes.fraction(SEVERITY_SIZE_KEYS[stake.severity])
        * stake.held_share
        for stake in unit.stakes
    )


def danger_award(risk: str, claim: LegendClaim) -> int:
    """The per-tier award for a danger, capped by the claim's authored risk ceiling."""
    if claim.risk_ceiling:
        risk = lower_risk(risk, claim.risk_ceiling)
    return claim.risk_awards.get(risk) or RISK_LEGEND_AWARDS.get(risk, 0)


def _participant_risk(unit: ClaimUnit, participant: SettlementParticipant) -> str:
    return (
        unit.risk_by_persona.get(participant.persona.pk)
        or participant.personal_risk
        or unit.effective_risk
    )


def _stage_factor(claim: LegendClaim, sizes: LegendSizes) -> float:
    """Stage x fight size x outcome degree. Fight size scales only a beat share (rule 16)."""
    factor = sizes.fraction(STAGE_SIZE_KEYS[claim.stage]) if claim.stage else 1.0
    if claim.stage == LegendStage.BEAT_SHARE and claim.fight_size:
        factor *= sizes.fraction(FIGHT_SIZE_KEYS[claim.fight_size])
    if claim.outcome_degree:
        factor *= sizes.fraction(OUTCOME_SIZE_KEYS[claim.outcome_degree])
    return factor


def price_participant(
    claim: LegendClaim, participant: SettlementParticipant, sizes: LegendSizes
) -> float:
    """What this participant's deed is worth, unrounded and before the amount ceiling."""
    if claim.foe is not None:
        risk = participant.personal_risk or (
            claim.units[0].effective_risk if claim.units else RenownRisk.NONE.value
        )
        return danger_award(risk, claim) * sizes.fraction(FOE_SIZE_KEYS[claim.foe.result])
    total = sum(
        danger_award(_participant_risk(unit, participant), claim) * unit_worth(unit, sizes)
        for unit in claim.units
    )
    return total * _stage_factor(claim, sizes)


def _whole(value: float, ceiling: int | None) -> int:
    """A priced value as stored: whole, at least 1 when anything was earned, under the ceiling."""
    if ceiling is not None and ceiling > 0:
        value = min(value, ceiling)
    return 0 if value <= 0 else max(1, round(value))


def _event_value(claim: LegendClaim, sizes: LegendSizes) -> float:
    """The shared event's value: the unit priced at its own, unscaled risk (call 37)."""
    if claim.foe is not None:
        risk = claim.units[0].effective_risk if claim.units else RenownRisk.NONE.value
        return danger_award(risk, claim) * sizes.fraction(FOE_SIZE_KEYS[claim.foe.result])
    total = sum(
        danger_award(unit.effective_risk, claim) * unit_worth(unit, sizes) for unit in claim.units
    )
    return total * _stage_factor(claim, sizes)


def _stations_and_values(
    claim: LegendClaim, sizes: LegendSizes, target_level: int
) -> tuple[dict[int, int], dict[int, int]]:
    """Each paid participant's station and whole value, by persona pk. The unpaid are left out."""
    stations: dict[int, int] = {}
    values: dict[int, int] = {}
    for participant in claim.participants:
        value = _whole(price_participant(claim, participant, sizes), claim.amount_ceiling)
        station = station_for(participant.level, target_level)
        if value > 0 and station > 0:
            stations[participant.persona.pk] = station
            values[participant.persona.pk] = value
    return stations, values


def _without_non_lethal_deeds(claim: LegendClaim) -> LegendClaim:
    """The claim without anyone who earned it in a non-lethal story (#6146).

    The place the deed was done decides, or the claim's story. A claim with neither (a fight
    of a mission, a crossing) goes by the story each earner is playing.
    """
    from world.stories.services.lethality import is_in_non_lethal_story  # noqa: PLC0415

    non_lethal = claim.is_non_lethal
    if non_lethal is None and claim.story is not None:
        non_lethal = claim.story.is_non_lethal
    if non_lethal is not None:
        return replace(claim, participants=()) if non_lethal else claim
    return replace(
        claim,
        participants=[
            p for p in claim.participants if not is_in_non_lethal_story(p.persona.character_sheet)
        ],
    )


def settle_legend_for(claim: LegendClaim) -> SettlementReport:
    """Price and mint the Legend a claim earned. The only mint seam.

    Returns a ``SettlementReport``; ``minted`` is False with a stated reason whenever
    the claim earned nothing. A claim with nothing held still pays standouts.
    """
    if not claim.participants:
        return SettlementReport(minted=False, reason="no participants resolved for the unit")
    if claim.stage is None and claim.foe is None:
        msg = "a LegendClaim needs a stage or a notable foe"
        raise ValueError(msg)
    claim = _without_non_lethal_deeds(claim)
    if not claim.participants:
        return SettlementReport(minted=False, reason="a non-lethal story pays no Legend")

    sizes = LegendSizes()
    target_level = max((unit.target_level for unit in claim.units), default=0)

    stations, values = _stations_and_values(claim, sizes, target_level)
    paid = [p for p in claim.participants if p.persona.pk in values]

    event = None
    entries: list[LegendEntry] = []
    if paid:
        from world.societies.services import create_legend_event  # noqa: PLC0415

        event_value = _whole(_event_value(claim, sizes), claim.amount_ceiling)
        event, entries = create_legend_event(
            claim.title[:200],
            claim.source_type,
            event_value or max(values.values()),
            [p.persona for p in paid],
            description=claim.description,
            scene=claim.scene,
            story=claim.story,
            concealed=claim.concealed,
            interaction=claim.interaction,
            crime_kinds=list(claim.crime_kinds) if claim.crime_kinds else None,
            archetypes=list(claim.archetypes) if claim.archetypes else None,
            named_reactions=claim.named_reactions,
            stations_by_persona=stations,
            values_by_persona=values,
        )
    standouts = _mint_standouts(claim=claim, sizes=sizes, target_level=target_level, event=event)
    if not entries and not standouts:
        return SettlementReport(
            minted=False,
            reason=(
                "nobody earned anything: no danger above None, nothing held, "
                "no station, or no standout"
            ),
        )
    return SettlementReport(
        minted=True,
        reason=(
            f"settled at {claim.stage or 'notable foe'}: {len(entries)} participant(s), "
            f"{len(standouts)} standout(s)"
        ),
        event=event,
        entries=list(entries),
        standouts=standouts,
    )


def _clears_standout_bar(participant: SettlementParticipant, min_success_level: int) -> bool:
    """Whether this one contribution was brilliant enough."""
    level = participant.crucial_success_level
    return level is not None and level >= min_success_level


def _mint_standouts(
    *,
    claim: LegendClaim,
    sizes: LegendSizes,
    target_level: int,
    event: LegendEvent | None,
) -> list[LegendEntry]:
    """Solo deeds for crucial contributions resolved brilliantly (rule 6).

    They stack on a won unit and pay on a lost one. A standout is the standout
    fraction of the participant's beat share without the worth factor: the memorable
    act has its own worth, and a lost unit holds nothing to scale by.
    """
    from world.societies.services import create_solo_deed  # noqa: PLC0415

    if claim.foe is not None:
        return []
    fraction, min_success_level = _standout_dials()
    stage_factor = _stage_factor(claim, sizes)
    minted: list[LegendEntry] = []
    for participant in claim.participants:
        if not _clears_standout_bar(participant, min_success_level):
            continue
        station = station_for(participant.level, target_level)
        if station <= 0:
            continue
        danger = sum(
            danger_award(_participant_risk(unit, participant), claim) for unit in claim.units
        )
        value = _whole(danger * stage_factor * fraction, claim.amount_ceiling)
        if value <= 0:
            continue
        deed_title = participant.standout_title or f"{claim.title}: a deed remembered"
        entry = create_solo_deed(
            participant.persona,
            deed_title[:200],
            claim.source_type,
            value,
            scene=claim.scene,
            story=claim.story,
            concealed=claim.concealed,
            earned_at_level=station,
            event=event,
        )
        if entry is not None:
            minted.append(entry)
    return minted


def honor_headroom(*, existing_value: int, original_value: int) -> int:
    """How much more an honor may add: up to double the deed's original value (rule 34)."""
    return max(0, 2 * original_value - existing_value)


def raise_deed_by_honor(deed: LegendEntry, *, added: int) -> int:
    """Raise an existing deed by an honor, capped at double its original value.

    The one pricing path for honors (#4599): they raise a deed the seam already minted
    instead of pricing a new one, so the amount is the level's calibrated ``added``
    and this applies the cap. Returns what was added; 0 means the deed is at its cap.
    """
    amount = min(
        added,
        honor_headroom(existing_value=deed.base_value, original_value=deed.original_base_value),
    )
    if amount > 0:
        deed.base_value += amount
        deed.save(update_fields=["base_value"])
    return amount
