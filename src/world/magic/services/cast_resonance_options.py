"""The resonances a cast may be worked in, for the scene cast panel and the combat
declaration (#5231).

One entry per resonance on the caster's thread on the Gift, leading first, and the cast's own
default as the first entry when it is not on that thread (a worn alternate self's resonance).
The default is read from ``cast_resonance_for`` and the kindled strength from the one kindling
read the caller hands in, so the picker can never disagree with the cast that follows it. The
strength an entry is ranked by is ``kindled_cast_strength_here``, the number the kindled cast
power term adds for it where she stands, whether or not the cast pulls. A caster with no
thread on the Gift gets only the default entry. Each entry also carries the lines about a
place that tests casts of its affinity (``place_hint_texts``, #3771).

A caller listing several techniques reads the kindling once with ``kindling_by_resonance`` and
passes it to each call, with one ``lines_cache`` dict, so the list costs no kindling or place
queries per technique.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from world.magic.services.kindled_math import stronger_marks
from world.magic.services.kindling import (
    active_mission_for,
    kindled_resonances,
    kindling_context_for,
)
from world.magic.services.power_terms import (
    kindled_cast_strength_here,
    kindled_level_strength_here,
)
from world.magic.services.surroundings import (
    card_place_tests,
    place_hint_stage,
    place_hint_texts,
)
from world.magic.specialization.services import (
    ALT_RESONANCE_UNSET,
    cast_resonance_for,
    gift_resonances_for,
    gift_threads_for,
)
from world.magic.types.techniques import CastResonanceOption
from world.mechanics.level_terms import holder_level_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Resonance, Technique
    from world.magic.types.kindling import KindledResonance
    from world.magic.types.place_conditions import PlaceTest


def kindling_by_resonance(
    sheet: CharacterSheet, *, resolution: object | None = None
) -> dict[int, KindledResonance]:
    """Resonance id -> the kindling answer for each resonance she holds, read once.

    The reading ``kindled_strength_now`` gives a cast: her live fight and mission with no act,
    or the round the caller already holds as ``resolution`` (her mission is still her newest
    active one). A resonance she does not hold has no entry, so it counts as not kindled.
    """
    if resolution is None:
        context = kindling_context_for(sheet)
        resolution, mission = context.resolution, context.mission
    else:
        mission = active_mission_for(sheet)
    return {
        answer.resonance.pk: answer
        for answer in kindled_resonances(sheet, resolution=resolution, mission=mission)
    }


def cast_resonance_options(  # noqa: PLR0913 - the caller hands in what it reads once per list
    # the thread handler and sheet lookups take the character
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    technique: Technique,
    *,
    sheet: CharacterSheet | None = None,
    kindling: Mapping[int, KindledResonance] | None = None,
    alt_resonance: Resonance | None | object = ALT_RESONANCE_UNSET,
    lines_cache: dict | None = None,
) -> list[CastResonanceOption]:
    """Every resonance a cast of ``technique`` may be worked in, the default first if off-thread.

    Empty for a technique with no Gift and for a caster with no character sheet. A caster with
    no thread on the Gift gets only her default entry. The thread's resonances follow in order,
    leading first. An entry is kindled only when she holds the
    resonance, the test the cast itself applies. ``stronger`` is true for the single entry
    with the highest kindled cast power, when that is above the default entry's; a tie for the
    highest marks none.

    A caller that lists several techniques passes the ``sheet`` it holds, the ``kindling``
    it read once (``kindling_by_resonance``), the worn alternate self's resonance
    (``alt_resonance``, None for none worn) and one ``lines_cache`` dict; left out, they are
    read for this call alone.
    """
    from world.magic.services.techniques import _get_character_sheet  # noqa: PLC0415

    if technique.gift_id is None:
        return []
    if sheet is None:
        sheet = _get_character_sheet(character)
    if sheet is None:
        return []
    default = cast_resonance_for(character, technique, sheet=sheet, alt_resonance=alt_resonance)
    # A caster with no thread on the Gift has no choice to make (#5231): her only entry is the
    # default, so no picker shows and nothing offered would be refused.
    has_thread = bool(gift_threads_for(character, technique.gift))
    resonances = (
        list(gift_resonances_for(character, technique.gift, sheet=sheet)) if has_thread else []
    )
    # A worn alternate self's resonance is the default without being on the Gift's thread: it is
    # its own entry, first, because choosing it is the same as naming nothing.
    if default is not None and all(resonance.pk != default.pk for resonance in resonances):
        resonances.insert(0, default)
    if not resonances:
        return []
    if kindling is None:
        kindling = kindling_by_resonance(sheet)
    if lines_cache is None:
        lines_cache = {}
    strengths = [
        _strength_here(sheet, resonance, kindling.get(resonance.pk), lines_cache)
        for resonance in resonances
    ]
    tests = card_place_tests(character, lines_cache)
    return _options_for(resonances, default, kindling, strengths, tests)


def _strength_here(
    sheet: CharacterSheet,
    resonance: Resonance,
    answer: KindledResonance | None,
    lines_cache: dict,
) -> int:
    """The cast power ``resonance`` adds where she stands, read once per ``lines_cache``."""
    if answer is None:
        return 0
    key = ("kindled_cast_strength", sheet.pk, resonance.pk)
    if key not in lines_cache:
        # A sized strength is a share of a level, not flat power: rank it by hundredths of a
        # level so a sized strength still outranks a weaker one (#5424).
        levels = kindled_level_strength_here(sheet, answer, holder_level=holder_level_of(sheet))
        lines_cache[key] = kindled_cast_strength_here(sheet, answer) + round(levels * 100)
    return lines_cache[key]


def _options_for(
    resonances: list[Resonance],
    default: Resonance | None,
    kindling: Mapping[int, KindledResonance],
    strengths: list[int],
    tests: list[PlaceTest],
) -> list[CastResonanceOption]:
    answers = [kindling.get(resonance.pk) for resonance in resonances]
    tiers = [answer.tier if answer is not None else None for answer in answers]
    default_index = next(
        (i for i, resonance in enumerate(resonances) if default and resonance.pk == default.pk),
        None,
    )
    default_strength = strengths[default_index] if default_index is not None else 0
    stronger = stronger_marks(strengths, [default_strength] * len(strengths))
    return [
        CastResonanceOption(
            resonance=resonance,
            is_default=i == default_index,
            kindled_strength=tiers[i],
            reasons=answers[i].reasons if answers[i] is not None and tiers[i] is not None else (),
            stronger=stronger[i],
            adds_corruption=resonance.affinity.corruption_coefficient > 0,
            place_hints=place_hint_texts(tests, resonance),
            place_hint_stage=place_hint_stage(tests, resonance),
        )
        for i, resonance in enumerate(resonances)
    ]
