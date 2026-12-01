"""The cast panel's power preview and the power rows of a cast result (#5347).

A caster sets her burn on the cast panel and reads, before she casts, what the cast is worth
line by line, how much of the Abyss is safe, and what going past it risks. The preview runs
the same derivation a cast runs (``_derive_power``) with every roll taken at its middle: no
worth roll, no strain roll, so a burn is valued at the most the balances and the one ceiling
let her reach. It writes nothing and tells nobody (a vow perk that fires is counted, not
announced).

After the cast, the result carries one row per part made of the same pieces
(``cast_power_parts``), so the preview and the result name a cast's power the same way.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from world.magic.constants import PowerLineKind
from world.magic.services.edges import (
    CastEdge,
    EdgeLine,
    edge_lines,
    edge_parts_for_cast,
    edge_target_for_cast,
    is_mend_technique,
    wound_source_affinity,
)
from world.magic.types.burn import BurnPartRequest, BurnPartResult, BurnResult
from world.magic.types.pull import CastPowerPreview, PowerPart, PowerPreviewLine

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter
    from world.conditions.models import ConditionInstance
    from world.magic.models import Affinity, Resonance, Technique, Thread
    from world.magic.services.resonance_environment import ResonanceEnvironmentEffect
    from world.magic.types.power_ledger import PowerLedger
    from world.magic.types.pull import CastPullDeclaration

_PERCENT = 100


def _burn_power_shares(
    burn: BurnResult | None, strain_power_bonus: int
) -> list[tuple[BurnPartResult, int]]:
    """Each burned part with its power: the strain power bonus split by strain units.

    The same split the edge reads (``edge_parts_for_cast``), floored, so the shares may fall a
    point short of the bonus and the technique's own line takes the rest. A part worth nothing
    is left out.
    """
    if burn is None or burn.strain_units <= 0 or strain_power_bonus <= 0:
        return []
    shares = [
        (part, strain_power_bonus * part.strain_units // burn.strain_units) for part in burn.parts
    ]
    return [(part, power) for part, power in shares if power > 0]


def cast_power_lines(  # noqa: PLR0913 - one cast's power, every piece named
    *,
    technique_label: str,
    total: int,
    pull: PowerPreviewLine | None,
    kindled: Sequence[PowerPreviewLine],
    burn: BurnResult | None,
    strain_power_bonus: int,
    edges: Sequence[EdgeLine],
    place: Sequence[tuple[str, int]] = (),
) -> tuple[PowerPreviewLine, ...]:
    """The lines of a cast's power, ending in the technique's own, which takes the rest.

    The technique line is ``total`` less every other line, so the lines always add up to the
    total whatever else (a flat modifier, a price) went into it. ``place`` is what the place
    added or took away, one ``(label, power)`` per line (``place_power_lines``).
    """
    named: list[PowerPreviewLine] = []
    if pull is not None and pull.value:
        named.append(pull)
    named.extend(
        PowerPreviewLine(kind=PowerLineKind.PLACE, label=label, value=value)
        for label, value in place
        if value
    )
    named.extend(line for line in kindled if line.value)
    named.extend(
        PowerPreviewLine(
            kind=PowerLineKind.BURN,
            label=f"Stoked {part.resonance.name}",
            value=power,
            name=part.resonance.name,
        )
        for part, power in _burn_power_shares(burn, strain_power_bonus)
    )
    named.extend(
        PowerPreviewLine(
            kind=PowerLineKind.EDGE,
            label=line.label,
            value=line.amount,
            detail=line.detail,
            name=line.affinity_name,
        )
        for line in edges
    )
    technique = PowerPreviewLine(
        kind=PowerLineKind.TECHNIQUE,
        label=technique_label,
        value=total - sum(line.value for line in named),
    )
    return (technique, *named)


def power_parts(lines: Sequence[PowerPreviewLine]) -> tuple[PowerPart, ...]:
    """The rows of a finished cast's power: ``Technique 18``, ``Pull +4``, ``Stoked Cruelty +10``.

    One row for the technique, the pull and the kindled power (each summed over its lines),
    then one for each line the place added or took away, one for each resonance burned and one
    for each edge. A row with no power is left out except the technique's.
    """
    by_kind: dict[str, list[PowerPreviewLine]] = {}
    for line in lines:
        by_kind.setdefault(line.kind, []).append(line)

    def total_of(kind: PowerLineKind) -> int:
        return sum(line.value for line in by_kind.get(kind, ()))

    parts = [PowerPart("Technique", total_of(PowerLineKind.TECHNIQUE))]
    if total_of(PowerLineKind.PULL):
        parts.append(PowerPart("Pull", total_of(PowerLineKind.PULL)))
    if total_of(PowerLineKind.KINDLED):
        parts.append(PowerPart("Kindled", total_of(PowerLineKind.KINDLED)))
    parts.extend(PowerPart(line.label, line.value) for line in by_kind.get(PowerLineKind.PLACE, []))
    parts.extend(
        PowerPart(f"Stoked {line.name}", line.value) for line in by_kind.get(PowerLineKind.BURN, [])
    )
    parts.extend(
        PowerPart(f"{line.name} edge", line.value) for line in by_kind.get(PowerLineKind.EDGE, [])
    )
    return tuple(parts)


#: A ward's row on a fight cast's power (#5347): what penetrating it did to the power.
WARD_POWER_LABEL = "Ward"
#: The pull's row on a cast's power.
PULL_POWER_LABEL = "Pull"


def outcome_power_parts(parts: Sequence[PowerPart], ledger: PowerLedger | None) -> list[PowerPart]:
    """The rows a cast's outcome saves, from its own rows and the ledger the outcome ends on.

    A fight adds stages after the cast's own power: its round's pulls (``COMBAT_PULL``) join
    the Pull row, and a ward (``PENETRATION``) is a "Ward" row of what penetrating it did.
    The technique's row takes the rest of the ledger's total, so the rows always add up to the
    power the outcome used. Empty when the cast has no rows.
    """
    from world.magic.constants import PowerStage  # noqa: PLC0415

    if not parts:
        return []
    if ledger is None:
        return list(parts)
    pull_extra = sum(
        entry.amount for entry in ledger.entries if entry.stage == PowerStage.COMBAT_PULL
    )
    before_ward = next(
        (
            ledger.entries[index - 1].running_total
            for index, entry in enumerate(ledger.entries)
            if entry.stage == PowerStage.PENETRATION and index > 0
        ),
        None,
    )
    ward = ledger.total - before_ward if before_ward is not None else 0
    _technique, *rest = parts
    rows: list[PowerPart] = []
    pull_seen = False
    for part in rest:
        if part.label == PULL_POWER_LABEL:
            rows.append(PowerPart(PULL_POWER_LABEL, part.value + pull_extra))
            pull_seen = True
        else:
            rows.append(part)
    if pull_extra and not pull_seen:
        rows.insert(0, PowerPart(PULL_POWER_LABEL, pull_extra))
    if ward:
        rows.append(PowerPart(WARD_POWER_LABEL, ward))
    rows = [row for row in rows if row.value]
    return [PowerPart("Technique", ledger.total - sum(row.value for row in rows)), *rows]


def power_part_texts(parts: Sequence[PowerPart], total: int) -> tuple[str, ...]:
    """Telnet's lines for a cast's power: one per part (the technique's first), then the total."""
    technique, *rest = parts
    return (
        f"{technique.label} {technique.value}",
        *(f"{part.label} {part.value:+d}" for part in rest),
        f"Power {total}",
    )


def here_label(name: str) -> str:
    """A place row's label: the thing the place holds, with "here" ("Praedari here",
    "Fire here"; owner ruling 2026-11-30)."""
    return f"{name[:1].upper()}{name[1:]} here"


def place_resonance_name(
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the room the cast is made in
    environment: ResonanceEnvironmentEffect | None,
) -> str:
    """The resonance a place's reaction (#639) comes from: the one of the place's affinity the
    room holds most of, else the affinity's own name; blank with no reaction."""
    from world.magic.services.resonance_charge import place_resonance  # noqa: PLC0415

    affinity = environment.environment_affinity if environment is not None else None
    if affinity is None:
        return ""
    resonance = place_resonance(room, affinity) if room is not None else None
    return resonance.name if resonance is not None else affinity.name


def place_power_lines(ledger: PowerLedger, resonance_name: str = "") -> list[tuple[str, int]]:
    """What the place added to or took from a cast's power, one ``(label, power)`` per line.

    The ledger's ENVIRONMENT stage: the place's resonance reaction (#639), named after
    ``resonance_name`` ("Praedari here"), and one line per Primum source her gift draws on,
    whose ledger label already names it ("Fire here", #5125).
    """
    from world.magic.constants import (  # noqa: PLC0415
        RESONANCE_ENVIRONMENT_LEDGER_LABEL,
        LedgerOp,
        PowerStage,
    )

    return [
        (
            here_label(resonance_name)
            if entry.source_label == RESONANCE_ENVIRONMENT_LEDGER_LABEL and resonance_name
            else entry.source_label,
            entry.amount,
        )
        for entry in ledger.entries
        if entry.stage == PowerStage.ENVIRONMENT and entry.op == LedgerOp.ADD and entry.amount
    ]


def cast_power_parts(  # noqa: PLR0913 - one finished cast's power, every piece named
    *,
    total: int,
    pull_power: int,
    kindled_power: int,
    burn: BurnResult | None,
    strain_power_bonus: int,
    cast_edge: CastEdge | None,
    place: Sequence[tuple[str, int]] = (),
) -> tuple[PowerPart, ...]:
    """The rows a cast result carries for its power (``power_parts`` of its lines)."""
    from world.magic.services.power_terms import get_aura_power_config  # noqa: PLC0415

    config = get_aura_power_config() if cast_edge is not None else None
    edges = edge_lines(edge=cast_edge, config=config) if cast_edge and config else ()
    pull = (
        PowerPreviewLine(kind=PowerLineKind.PULL, label="Pull", value=pull_power)
        if pull_power
        else None
    )
    kindled = (
        [PowerPreviewLine(kind=PowerLineKind.KINDLED, label="Kindled", value=kindled_power)]
        if kindled_power
        else []
    )
    return power_parts(
        cast_power_lines(
            technique_label="Technique",
            total=total,
            pull=pull,
            kindled=kindled,
            burn=burn,
            strain_power_bonus=strain_power_bonus,
            edges=edges,
            place=place,
        )
    )


def _kindled_lines(
    sheet: CharacterSheet,
    technique: Technique,
    cast_resonance: Resonance | None,
    threads: tuple[Thread, ...],
) -> tuple[list[PowerPreviewLine], list[tuple[str, int]]]:
    """One free kindled line per resonance, labelled with its name and the power beside it,
    and the place line for what a charged place adds to the cast resonance's own kindling
    ("Praedari here"), which its kindled line leaves out."""
    from world.magic.services.power_terms import (  # noqa: PLC0415
        PowerTermContext,
        kindled_cast_parts,
        kindled_place_power,
    )

    context = PowerTermContext(
        sheet=sheet,
        technique=technique,
        applicable_threads=[],
        cast_resonance=cast_resonance,
        pulled_threads=threads,
    )
    parts = kindled_cast_parts(context)
    place = kindled_place_power(context) if parts else 0
    lines = [
        PowerPreviewLine(
            kind=PowerLineKind.KINDLED,
            label=f"Kindled {part.resonance.name}",
            value=part.power - (place if part.share_percent is None else 0),
            name=part.resonance.name,
        )
        for part in parts
    ]
    here = [(here_label(cast_resonance.name), place)] if place and cast_resonance else []
    return lines, here


def _edge_target(
    technique: Technique,
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the cast's target, any object
    wound: ConditionInstance | None,
) -> tuple[Affinity | None, bool, int]:
    """What the cast's edge is measured against: the named wound for a heal, else the target."""
    if wound is not None and is_mend_technique(technique):
        return wound_source_affinity(wound), True, 0
    return edge_target_for_cast(technique, target)


def _pull_line(cast_pull: CastPullDeclaration, pull_power: int) -> PowerPreviewLine | None:
    """The pull's line: the pulled threads by name and the tier, with the power it adds."""
    from world.magic.crossing.handlers import thread_display_name  # noqa: PLC0415

    if pull_power <= 0 or not cast_pull.threads:
        return None
    names = ", ".join(thread_display_name(thread) for thread in cast_pull.threads)
    return PowerPreviewLine(
        kind=PowerLineKind.PULL, label=f"{names} pull, Tier {cast_pull.tier}", value=pull_power
    )


def preview_cast_power(  # noqa: PLR0913 - one cast's whole derivation, keyword inputs
    sheet: CharacterSheet,
    technique: Technique,
    *,
    cast_pull: CastPullDeclaration,
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the cast's target, any object
    wound: ConditionInstance | None,
    encounter: CombatEncounter | None,
    pull_power: int,
) -> CastPowerPreview:
    """What a cast of ``technique`` with ``cast_pull`` would be worth, safe and cost her.

    Runs ``_derive_power`` with worth 100 and the burn valued at the points the balances and
    the one ceiling cap it to, so no roll happens, nothing is debited and no perk is
    announced. ``pull_power`` is the pull's own intensity (the caller resolved it).
    ``primal_alone_total`` repeats the sum with every burned point moved to the cast's own
    resonance, and is None when no burned part is of another affinity. The surplus is waived
    when ``encounter`` is a fight nobody can die in.
    """
    from world.magic.models.corruption_config import CorruptionConfig  # noqa: PLC0415
    from world.magic.services.burn import capped_burn  # noqa: PLC0415
    from world.magic.services.cast_threads import applicable_threads_for_cast  # noqa: PLC0415
    from world.magic.services.corruption import cast_corruption_part  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.power_terms import get_aura_power_config  # noqa: PLC0415
    from world.magic.services.signature_effects import signature_intensity_delta  # noqa: PLC0415
    from world.magic.services.substance import source_power_lines  # noqa: PLC0415
    from world.magic.services.surplus import safe_amount  # noqa: PLC0415
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        price_paid_for_cast,
    )
    from world.magic.services.techniques import (  # noqa: PLC0415
        _calculate_technique_cost,
        _derive_power,
        _evaluate_cast_environment,
        _strain_power_bonus,
    )
    from world.magic.services.threads import pull_resonance_costs  # noqa: PLC0415
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    character = sheet.character
    threads = tuple(cast_pull.threads)
    cast_resonance = cast_resonance_for(character, technique, None)
    stats, _anima, _cost, effective_strain, plan = _calculate_technique_cost(
        character=character,
        technique=technique,
        strain_commitment=0,
        lethal=True,
        apply_variant=True,
        preferred_resonance=None,
    )
    pull_costs = pull_resonance_costs(cast_pull.tier, threads, cast_pull.payers)
    cast_check = resolve_cast_check(character, technique)
    applicable = applicable_threads_for_cast(
        character, technique, cast_pull=cast_pull, cast_check=cast_check
    )
    _room_profile, environment = _evaluate_cast_environment(
        character, character.location, technique, cast_resonance
    )
    price_payment = price_paid_for_cast(character, technique)
    substance_lines = (
        [(source.label, power) for source, power in source_power_lines(plan)] if plan else []
    )
    target_sheet = target.character_sheet if target is not None else None
    target_affinity, is_wound, skill_rank = _edge_target(technique, target, wound)
    intensity_bonus = max(signature_intensity_delta(character, technique), 0)
    edge_config = get_aura_power_config()
    kindled, kindled_here = _kindled_lines(sheet, technique, cast_resonance, threads)
    environment_name = place_resonance_name(character.location, environment)
    pull = _pull_line(cast_pull, pull_power)

    def priced(
        parts: Sequence[BurnPartRequest],
    ) -> tuple[tuple[PowerPreviewLine, ...], int, BurnResult]:
        burn = capped_burn(
            sheet=sheet,
            parts=parts,
            runtime_intensity=stats.intensity,
            pull_costs=pull_costs,
        )
        strain_bonus = _strain_power_bonus(effective_strain + burn.strain_units, None, True)
        channeled = stats.intensity + intensity_bonus + strain_bonus
        edge_parts = edge_parts_for_cast(
            cast_resonance=cast_resonance,
            channeled_power=channeled,
            strain_power_bonus=strain_bonus,
            burn=burn,
        )
        cast_edge = (
            CastEdge(
                parts=edge_parts,
                target_affinity=target_affinity,
                target_is_wound=is_wound,
                target_skill_rank=skill_rank,
            )
            if target_affinity is not None and edge_parts
            else None
        )
        ledger = _derive_power(
            channeled_intensity=channeled,
            technique=technique,
            character=character,
            applicable_threads=applicable,
            environment=environment,
            target_sheet=target_sheet,
            price_payment=price_payment,
            substance_lines=substance_lines,
            cast_resonance=cast_resonance,
            pulled_threads=threads,
            cast_edge=cast_edge,
            announce=False,
        )
        total = ledger.total + pull_power
        edges = (
            edge_lines(edge=cast_edge, config=edge_config)
            if cast_edge is not None and edge_config is not None
            else ()
        )
        lines = cast_power_lines(
            technique_label=technique.name,
            total=total,
            pull=pull,
            kindled=kindled,
            burn=burn,
            strain_power_bonus=strain_bonus,
            edges=edges,
            place=[*kindled_here, *place_power_lines(ledger, environment_name)],
        )
        return lines, total, burn

    lines, total, burn = priced(cast_pull.burn_parts)
    primal_alone_total = None
    primal_alone_name = None
    if cast_resonance is not None and any(
        part.capped > 0 and part.resonance.affinity_id != cast_resonance.affinity_id
        for part in burn.parts
    ):
        _alone_lines, primal_alone_total, _alone_burn = priced(
            [BurnPartRequest(resonance=cast_resonance, points=burn.capped)]
        )
        primal_alone_name = cast_resonance.affinity.name
    waived = encounter is not None and not encounter.is_lethal
    corruption_config = CorruptionConfig.objects.cached_singleton() or CorruptionConfig()
    place_lines, place_stage, place_forces = _place_warnings(character, cast_resonance)
    return CastPowerPreview(
        lines=lines,
        total=total,
        primal_alone_total=primal_alone_total,
        safe=safe_amount(
            sheet=sheet,
            threads=threads,
            burn=burn,
            control=stats.control,
            intensity=stats.intensity,
            waived=waived,
        ),
        surplus_waived=waived,
        corruption_percent=cast_corruption_part(sheet, corruption_config),
        primal_alone_affinity_name=primal_alone_name,
        primal_alone_points=burn.capped if primal_alone_total is not None else 0,
        place_lines=place_lines,
        place_stage=place_stage,
        place_forces_abyss=place_forces,
    )


def _place_warnings(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster
    cast_resonance: Resonance | None,
) -> tuple[tuple[str, ...], str | None, bool]:
    """``(lines, stage, forces)`` a place that tests this cast gives the preview (#3771, #5347).

    The lines and stage are the cast card's own (``place_hint_lines``). ``forces`` is True at
    the second stage of a corrupting place: a failed resist there forces its Abyss into the
    cast, all of it past the safe margin.
    """
    from world.magic.constants import PlaceStage  # noqa: PLC0415
    from world.magic.services.place_conditions import place_tests  # noqa: PLC0415
    from world.magic.services.surroundings import (  # noqa: PLC0415
        place_hint_lines,
        place_hint_stage,
    )

    if cast_resonance is None:
        return (), None, False
    tests = place_tests(character)
    hints = place_hint_lines(tests, cast_resonance)
    stage = place_hint_stage(tests, cast_resonance)
    forces = any(
        test.pairing.source_affinity_id == cast_resonance.affinity_id
        and test.stage == PlaceStage.SECOND
        and test.adds_on_failure
        for test in tests
    )
    return tuple(text for text, _stage in hints), (str(stage) if stage else None), forces
