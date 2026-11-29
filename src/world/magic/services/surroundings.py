"""A technique that needs surroundings its own gift does not make (#5018, slice 4).

A DESIGN ``Restriction`` may name a room reading and bounds (wet air for a storm
technique). It is never a refusal: unmet, the cast's roll takes one heavy, named
"Surroundings" penalty, sized as a share of a typical roll at the caster's level. On a
technique whose own gift's substance is that reading it does nothing, since every cast of
that gift already needs its substance (``world.magic.services.substance``).

``cast_surroundings_lines`` is what the cast card shows under its cost: the substance
plan's lines, any unmet restriction, and a warning when the place tests casts of the
default resonance's affinity (#3771). ``place_hint_texts`` is that warning's wording, shared
with the cast options and the pull picker. It names the affinity and the stage, never a
resonance or a difficulty.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.checks.constants import ModifierSourceKind
from world.checks.types import ModifierContribution
from world.locations.constants import StatKey
from world.locations.services import felt_exposure
from world.magic.constants import AffinityInteractionKind, PlaceStage, RestrictionKind
from world.magic.specialization.services import (
    ALT_RESONANCE_UNSET,
    SHEET_UNSET,
    cast_resonance_for,
)
from world.magic.types.substance import SurroundingsKind, SurroundingsLine

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Resonance, Restriction, Technique
    from world.magic.types.place_conditions import PlaceTest
    from world.magic.types.substance import SubstancePlan

_PLACE_DANGEROUS_LINE = "This place is dangerous to {affinity} casting."
_PLACE_SECOND_LINE = "{affinity} casting has grown even more dangerous here."
_PLACE_ADDS_LINE = "You may be touched by the Abyss if you persist."
_PLACE_HARMS_LINE = "You may be devoured by the Abyss if you persist."
_PLACE_FORTIFIED_LINE = "You are Fortified: this place does not test this cast."


@dataclass(frozen=True)
class UnmetSurroundings:
    """One surroundings restriction the room does not meet."""

    restriction: Restriction
    reading: int


def _reading_word(stat_key: StatKey, value: int) -> str:
    """A plain word for where the reading sits, for the roll line."""
    if stat_key == StatKey.LIGHTING:
        return {-2: "pitch dark", -1: "dim", 0: "ordinary light", 1: "bright", 2: "blinding"}.get(
            value, str(value)
        )
    if value == 0:
        return {StatKey.WET: "dry", StatKey.WIND: "still air"}.get(stat_key, "none")
    return f"{stat_key.label.lower()} {value}"


def unmet_surroundings(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a caster
    technique: Technique,
) -> list[UnmetSurroundings]:
    """The technique's surroundings restrictions the caster's room fails. Never raises."""
    from world.magic.services.substance import substance_for_gift  # noqa: PLC0415

    restrictions = [
        r
        for r in technique.cached_restrictions
        if r.kind == RestrictionKind.DESIGN and r.surroundings_stat
    ]
    room = character.location
    if not restrictions or room is None:
        return []
    own = substance_for_gift(technique.gift)
    unmet: list[UnmetSurroundings] = []
    for restriction in restrictions:
        if own is not None and own.stat_key == restriction.surroundings_stat:
            continue
        value = felt_exposure(room, stat_key=StatKey(restriction.surroundings_stat))
        low, high = restriction.surroundings_min, restriction.surroundings_max
        if (low is not None and value < low) or (high is not None and value > high):
            unmet.append(UnmetSurroundings(restriction=restriction, reading=value))
    return unmet


def _penalty(character: ObjectDB) -> int:  # noqa: OBJECTDB_PARAM - a caster
    """One typical roll at her level (baseline plus tier jump), times the configured percent.

    A negative number.
    """
    from world.checks.services import level_strength  # noqa: PLC0415
    from world.magic.services.resonance_environment import (  # noqa: PLC0415
        get_resonance_environment_config,
    )
    from world.magic.services.techniques import _get_character_sheet  # noqa: PLC0415

    sheet = _get_character_sheet(character)
    level = sheet.current_level if sheet is not None else 1
    baseline = level_strength(level)
    pct = get_resonance_environment_config().unmet_surroundings_penalty_pct
    return -round(baseline * pct / 100)


def surroundings_contributions(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a caster
    technique: Technique | None,
) -> list[ModifierContribution]:
    """The roll lines for unmet surroundings: one SCENE ("Surroundings") line each."""
    if technique is None:
        return []
    unmet = unmet_surroundings(character, technique)
    if not unmet:
        return []
    penalty = _penalty(character)
    return [
        ModifierContribution(
            source_kind=ModifierSourceKind.SCENE,
            source_label=(
                f"Surroundings: {item.restriction.name} (here: "
                f"{_reading_word(StatKey(item.restriction.surroundings_stat), item.reading)})"
            ),
            value=penalty,
        )
        for item in unmet
    ]


def card_place_tests(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a caster
    lines_cache: dict | None = None,
) -> list[PlaceTest]:
    """``place_tests`` for the cards and pickers, read once per ``lines_cache``."""
    from world.magic.services.place_conditions import place_tests  # noqa: PLC0415

    if lines_cache is None:
        return place_tests(character)
    key = ("place_tests", character.pk)
    if key not in lines_cache:
        lines_cache[key] = place_tests(character)
    return lines_cache[key]


def place_hint_lines(
    tests: Sequence[PlaceTest],
    resonance: Resonance | None,
    *,
    own_cast: bool = True,
) -> tuple[tuple[str, PlaceStage], ...]:
    """What a player reads before working ``resonance`` where ``tests`` apply (#3771), each
    line with the stage it speaks about, which the web colours it by.

    Empty with no resonance or no test of its affinity. A test at the second stage also says
    what a failed resist does, unless that effect is switched off on the charge step.

    Args:
        tests: The places that test the character now.
        resonance: The resonance the cast or pull would use.
        own_cast: False for a pull picker. A pull's own roll never adds to a cast, so that
            line is left to the cast card; harm is said either way.
    """
    if resonance is None:
        return ()
    lines: dict[str, PlaceStage] = {}
    for test in tests:
        if test.pairing.source_affinity_id != resonance.affinity_id:
            continue
        affinity = test.pairing.source_affinity.name
        texts: list[str] = []
        if test.stage == PlaceStage.FORTIFIED:
            texts.append(_PLACE_FORTIFIED_LINE)
        elif test.stage == PlaceStage.FIRST:
            texts.append(_PLACE_DANGEROUS_LINE.format(affinity=affinity))
        else:
            texts.append(_PLACE_SECOND_LINE.format(affinity=affinity))
            if test.pairing.kind == AffinityInteractionKind.CORRUPT:
                if own_cast and test.step.kindled_strength_id is not None:
                    texts.append(_PLACE_ADDS_LINE)
            elif test.pairing.harm_condition_id is not None and (
                test.step.failure_harm or test.step.botch_harm
            ):
                texts.append(_PLACE_HARMS_LINE)
        for text in texts:
            lines.setdefault(text, PlaceStage(test.stage))
    return tuple(lines.items())


def place_hint_texts(
    tests: Sequence[PlaceTest],
    resonance: Resonance | None,
    *,
    own_cast: bool = True,
) -> tuple[str, ...]:
    """The words of ``place_hint_lines``."""
    return tuple(text for text, _stage in place_hint_lines(tests, resonance, own_cast=own_cast))


def place_hint_stage(
    tests: Sequence[PlaceTest],
    resonance: Resonance | None,
) -> PlaceStage | None:
    """The stage the hints for ``resonance`` speak about, the worst first; None with none."""
    stages = {stage for _text, stage in place_hint_lines(tests, resonance)}
    order = (PlaceStage.SECOND, PlaceStage.FIRST, PlaceStage.FORTIFIED)
    return next((stage for stage in order if stage in stages), None)


def cast_surroundings_lines(  # noqa: PLR0913 - the caller hands in what it reads once per list
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a caster
    technique: Technique,
    plan: SubstancePlan,
    *,
    lines_cache: dict | None = None,
    sheet: CharacterSheet | None | object = SHEET_UNSET,
    alt_resonance: Resonance | None | object = ALT_RESONANCE_UNSET,
) -> list[SurroundingsLine]:
    """Everything the cast card shows under its cost about where she stands (#5018, #3771).

    The Primum lines, then any unmet surroundings restriction, then the place's warning for
    the resonance the cast uses when none is named. ``lines_cache`` is the dict a caller
    pricing a whole list keeps. Such a caller also passes the ``sheet`` and worn alternate
    self's resonance (``alt_resonance``, None for none worn) it read once.
    """
    from world.magic.services.substance import surroundings_lines  # noqa: PLC0415

    lines = surroundings_lines(plan)
    for item in unmet_surroundings(character, technique):
        lines.append(
            SurroundingsLine(
                kind=SurroundingsKind.NEEDS,
                text=f"{item.restriction.name}: very heavy penalty here",
                amount=_penalty(character),
            )
        )
    tests = card_place_tests(character, lines_cache)
    if tests:
        default = cast_resonance_for(character, technique, sheet=sheet, alt_resonance=alt_resonance)
        lines.extend(
            SurroundingsLine(kind=SurroundingsKind.HINT, text=text, stage=stage)
            for text, stage in place_hint_lines(tests, default)
        )
    return lines
