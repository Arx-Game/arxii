"""The forced burn: a failed resist burns part of her reach into a cast (#5347, #3771).

Two things can force a burn, and both force it the same way. A Compulsion whose want is
``WORK_RESONANCE`` presses a resonance into the next cast she makes with a pulled thread; a
corrupting place she stands at the second stage of presses its own resonance into any
deliberate cast (``place_conditions.place_forced_burn``). The share of her burn reach the
roll's outcome forces is one more burn part, marked ``forced``. It rides the cast's one ceiling
and one strain roll like every other part, it earns corruption like every other burn, and it
counts toward the surplus. A place's part is ``from_place``: the place supplies the resonance,
so she need hold none of it and nothing is debited. Both are told with ``FORCED_LINE``, which
names the resonance.

One resist roll per cast: when a place tested the cast, its roll is the one roll, and the
Compulsion reads its band from that outcome instead of rolling (``compelled_burn(place_roll=)``).
The two shares add (owner ruling 2026-11-30): a cast takes both forced parts. A Compulsion's
part is carried by the pull, so a cast with no pulled thread is forced only by a place.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from django.db import transaction

from world.magic.exceptions import ConversionMappingError
from world.magic.types.burn import BurnPartRequest

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.conditions.models import ConditionInstance, ConditionStruggleBand
    from world.magic.models import Resonance
    from world.scenes.models import Scene

#: What the caster is told when a resist forces a burn into her cast, a Compulsion's or a place's.
FORCED_LINE = "You fail to resist. {resonance} floods into your cast."

#: A place, monster or scar Compulsion (one that names its own resonance) begins forcing a
#: burn at this stage of its condition. Corruption's Compulsion forces from the first cast.
_FIRST_FORCING_STAGE_OF_OWN_RESONANCE = 2


@dataclass(frozen=True)
class ForcedBurn:
    """What a failed resist against a resonance Compulsion forces into one cast.

    ``points`` is the share of her burn reach the band names (0 when she resisted). ``band``
    is the band the roll landed in, None when staff authored none for the outcome (or for a
    place). ``line`` is the sentence she is told when something was forced, empty otherwise.
    ``from_place`` is True when a place supplied the resonance: she need not hold it, and
    nothing is debited.
    """

    resonance: Resonance
    points: int
    check_result: CheckResult
    band: ConditionStruggleBand | None
    line: str
    from_place: bool = False


def _forcing_stage_reached(compulsion_names_resonance: bool, instance: ConditionInstance) -> bool:
    """Whether the Compulsion's condition has reached the stage that forces a burn.

    Corruption's Compulsion (it reads the resonance from her corruption) forces from the first
    cast after it lands. One that names its own resonance forces from its second stage.
    """
    if not compulsion_names_resonance:
        return True
    stage = instance.current_stage
    return stage is not None and stage.stage_order >= _FIRST_FORCING_STAGE_OF_OWN_RESONANCE


def compelled_resonance(
    compulsion_resonance: Resonance | None, sheet: CharacterSheet, scene: Scene | None
) -> Resonance | None:
    """The resonance the Compulsion presses: its own, else the one her corruption presses."""
    from world.magic.services.impulses import pressing_resonance  # noqa: PLC0415

    if compulsion_resonance is not None:
        return compulsion_resonance
    return pressing_resonance(sheet, scene)


def _can_be_priced(sheet: CharacterSheet, resonance: Resonance) -> bool:
    """Whether a burn of ``resonance`` can be valued: a hasty fall needs an authored Fall pair."""
    from world.magic.services.burn import value_burn  # noqa: PLC0415

    try:
        value_burn(sheet, resonance, 0)
    except ConversionMappingError:
        return False
    return True


def compelled_burn(
    sheet: CharacterSheet,
    *,
    runtime_intensity: int,
    scene: Scene | None,
    place_roll: CheckResult | None = None,
) -> ForcedBurn | None:
    """Her resist against the resonance Compulsion on her, and what it forces.

    None when nothing can be forced: no resonance Compulsion on her, a non-player character
    (NPCs never roll), a place or monster Compulsion still on its first stage, no resonance
    to press, no strain check designated (a burn would refuse the cast), or a burn of that
    resonance that cannot be valued. Otherwise the condition's struggle band for the outcome
    names the share of ``burn_ceiling(runtime_intensity)`` that is forced. ``place_roll`` is
    the roll a place made against this cast: it is the one roll, and the Compulsion reads its
    band from that outcome instead of rolling its own.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415
    from world.conditions.control_loss import (  # noqa: PLC0415
        active_resonance_compulsion,
        compulsion_difficulty,
    )
    from world.conditions.struggle_outcomes import condition_band_for  # noqa: PLC0415
    from world.magic.services.burn import burn_ceiling  # noqa: PLC0415
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    character = sheet.character
    if character is None or not is_player_character(sheet):
        return None
    found = active_resonance_compulsion(character)
    if found is None:
        return None
    compulsion, instance = found
    if not _forcing_stage_reached(compulsion.resonance_id is not None, instance):
        return None
    resonance = compelled_resonance(compulsion.resonance, sheet, scene)
    config = get_strain_config()
    if resonance is None or config.strain_check_type_id is None:
        return None
    if not _can_be_priced(sheet, resonance):
        return None
    result = place_roll or perform_check_with_modifiers(
        character,
        compulsion.check_type,
        target_difficulty=compulsion_difficulty(compulsion, instance, None),
    )
    band = condition_band_for(compulsion.condition_id, result.outcome)
    percent = band.forced_burn_percent if band is not None else 0
    points = burn_ceiling(runtime_intensity, config) * percent // 100
    return ForcedBurn(
        resonance=resonance,
        points=points,
        check_result=result,
        band=band,
        line=FORCED_LINE.format(resonance=resonance.name) if points > 0 else "",
    )


def forcing(*forced: ForcedBurn | None) -> tuple[ForcedBurn, ...]:
    """Every forced part a cast takes: the place's and the Compulsion's add (owner ruling
    2026-11-30, "logically it should probably be cumulative"). Those that force nothing drop."""
    return tuple(row for row in forced if row is not None and row.points > 0)


def with_forced_part(
    parts: Sequence[BurnPartRequest], forced: Sequence[ForcedBurn]
) -> tuple[BurnPartRequest, ...]:
    """``parts`` with each forced burn added: her own part of its resonance is raised, else a
    part is appended. A place's part is never hers, so it stays its own part (nothing is
    debited for it), and a Compulsion's part never joins it."""
    merged = list(parts)
    for row in forced:
        if row.points <= 0:
            continue
        index = next(
            (
                i
                for i, part in enumerate(merged)
                if part.resonance.pk == row.resonance.pk
                and not part.from_place
                and not row.from_place
            ),
            None,
        )
        if index is None:
            merged.append(
                BurnPartRequest(row.resonance, row.points, forced=True, from_place=row.from_place)
            )
        else:
            part = merged[index]
            merged[index] = replace(part, points=part.points + row.points, forced=True)
    return tuple(merged)


def forced_lines(forced: Sequence[ForcedBurn]) -> tuple[str, ...]:
    """What the caster is told of what was forced: one line per resonance, in order."""
    named: dict[int, str] = {}
    for row in forced:
        if row.points > 0:
            named.setdefault(row.resonance.pk, FORCED_LINE.format(resonance=row.resonance.name))
    return tuple(named.values())


def announce_forced_burn(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's character, as announce_burn takes
    forced: Sequence[ForcedBurn],
) -> None:
    """Tell the caster what was forced into her cast, once the cast commits: one line per
    resonance, so a place and a Compulsion forcing the same one read as one line."""
    lines = forced_lines(forced)
    if not lines:
        return

    transaction.on_commit(lambda: [character.msg(line) for line in lines])
