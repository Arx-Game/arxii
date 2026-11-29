"""The forced burn: a failed resist against a resonance Compulsion burns part of her reach (#5347).

A Compulsion whose want is ``WORK_RESONANCE`` presses a resonance into the next cast she makes
with a pulled thread. The cast rolls the Compulsion's resist check. The band that roll lands in
says what share of her burn reach goes into the cast whether she meant it or not. That share is
one more burn part, marked ``forced``. It rides the cast's one ceiling and one strain roll like
every other part, it earns corruption like every other burn, and it counts toward the surplus.

A cast with no pulled thread is never forced, because the forced part is carried by the pull.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from django.db import transaction

from world.magic.constants import ImpulseKind
from world.magic.exceptions import ConversionMappingError
from world.magic.models.impulse import ImpulseShown
from world.magic.types.burn import BurnPartRequest

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.conditions.models import CompulsionResistBand, ConditionInstance
    from world.magic.models import Resonance
    from world.magic.types.burn import BurnResult
    from world.scenes.models import Scene

#: A place, monster or scar Compulsion (one that names its own resonance) begins forcing a
#: burn at this stage of its condition. Corruption's Compulsion forces from the first cast.
_FIRST_FORCING_STAGE_OF_OWN_RESONANCE = 2


@dataclass(frozen=True)
class ForcedBurn:
    """What a failed resist against a resonance Compulsion forces into one cast.

    ``points`` is the share of her burn reach the band names (0 when she resisted). ``band``
    is the band the roll landed in, None when staff authored none for the outcome. ``line``
    is the sentence she is told when something was forced, empty otherwise.
    """

    resonance: Resonance
    points: int
    check_result: CheckResult
    band: CompulsionResistBand | None
    line: str


def _forcing_stage_reached(compulsion_names_resonance: bool, instance: ConditionInstance) -> bool:
    """Whether the Compulsion's condition has reached the stage that forces a burn.

    Corruption's Compulsion (it reads the resonance from her corruption) forces from the first
    cast after it lands. One that names its own resonance forces from its second stage.
    """
    if not compulsion_names_resonance:
        return True
    stage = instance.current_stage
    return stage is not None and stage.stage_order >= _FIRST_FORCING_STAGE_OF_OWN_RESONANCE


def _compelled_resonance(
    compulsion_resonance: Resonance | None, sheet: CharacterSheet, scene: Scene | None
) -> Resonance | None:
    """The resonance the Compulsion presses: its own, else the one laid in this scene."""
    if compulsion_resonance is not None:
        return compulsion_resonance
    if scene is None:
        return None
    laid = (
        ImpulseShown.objects.filter(character_sheet=sheet, scene=scene, kind=ImpulseKind.LAID)
        .select_related("resonance__affinity")
        .order_by("-created_at", "-pk")
        .first()
    )
    return laid.resonance if laid is not None else None


def _can_be_priced(sheet: CharacterSheet, resonance: Resonance) -> bool:
    """Whether a burn of ``resonance`` can be valued: a hasty fall needs an authored Fall pair."""
    from world.magic.services.burn import value_burn  # noqa: PLC0415

    try:
        value_burn(sheet, resonance, 0)
    except ConversionMappingError:
        return False
    return True


def compelled_burn(
    sheet: CharacterSheet, *, runtime_intensity: int, scene: Scene | None
) -> ForcedBurn | None:
    """Roll her resist against the resonance Compulsion on her and say what it forces.

    None when nothing can be forced: no resonance Compulsion on her, a non-player character
    (NPCs never roll), a place or monster Compulsion still on its first stage, no resonance
    to press, no strain check designated (a burn would refuse the cast), or a burn of that
    resonance that cannot be valued. Otherwise she rolls the Compulsion's check and the band
    it lands in names the share of ``burn_ceiling(runtime_intensity)`` that is forced.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.combat.compulsion import compulsion_band  # noqa: PLC0415
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415
    from world.conditions.control_loss import (  # noqa: PLC0415
        active_resonance_compulsion,
        compulsion_difficulty,
    )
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
    resonance = _compelled_resonance(compulsion.resonance, sheet, scene)
    config = get_strain_config()
    if resonance is None or config.strain_check_type_id is None:
        return None
    if not _can_be_priced(sheet, resonance):
        return None
    result = perform_check_with_modifiers(
        character,
        compulsion.check_type,
        target_difficulty=compulsion_difficulty(compulsion, instance, None),
    )
    band = compulsion_band(compulsion, result.outcome)
    percent = band.forced_burn_percent if band is not None else 0
    points = burn_ceiling(runtime_intensity, config) * percent // 100
    return ForcedBurn(
        resonance=resonance,
        points=points,
        check_result=result,
        band=band,
        line=f"You failed to resist the {resonance.affinity.name}." if points > 0 else "",
    )


def with_forced_part(
    parts: Sequence[BurnPartRequest], forced: ForcedBurn | None
) -> tuple[BurnPartRequest, ...]:
    """``parts`` with the forced burn added: a part of its resonance is raised, else appended."""
    if forced is None or forced.points <= 0:
        return tuple(parts)
    merged: list[BurnPartRequest] = []
    found = False
    for part in parts:
        if part.resonance.pk == forced.resonance.pk:
            part = replace(part, points=part.points + forced.points, forced=True)  # noqa: PLW2901
            found = True
        merged.append(part)
    if not found:
        merged.append(BurnPartRequest(forced.resonance, forced.points, forced=True))
    return tuple(merged)


def announce_forced_burn(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's character, as announce_burn takes
    forced: ForcedBurn | None,
    result: BurnResult,
) -> None:
    """Tell the caster what was forced into her cast, once the cast commits.

    The first sentence is true whatever the strain roll let through. The second says how much
    of the forced share reached the cast, and is left out when none did.
    """
    if forced is None or forced.points <= 0:
        return
    part = result.part_for(forced.resonance.pk)
    reached = min(forced.points, part.reached) if part is not None else 0
    line = forced.line
    if reached > 0:
        line = f"{line} It burned {reached} of your reach into this cast. You did not choose it."

    transaction.on_commit(lambda: character.msg(line))
