"""What a cast is typed with, and the one place it becomes what the cast engine reads (#5350).

``CAST_INPUTS`` is what ``CastTechniqueAction`` declares. ``cast_engine_kwargs`` is the single
translation from the bound inputs to the kwargs the cast and the combat declaration read
(``technique_id``, ``focused_opponent_target_id``, ``cast_pull`` and the rest). It runs at the
top of ``execute`` and ``round_declaration``, so a cast that arrives with the engine's own keys
already set (the Soulfray replay, a flow that casts) passes through it unchanged.

The web's combat declarations are COMBAT-backend dispatches that never reach these inputs; their
raw ids (``pull_thread_ids``, ``pull_burn``, ``focused_*_target_id``) are read by the combat
seams as before.
"""

from __future__ import annotations

from typing import Any

from actions.constants import ActionCategory, CombatActionSlot
from actions.definitions.magic_shapes import (
    AnyResonance,
    CastableTechnique,
    CastTarget,
    FuryTierNamed,
    PositionHere,
)
from actions.definitions.pull_inputs import pull_declaration, pull_inputs
from actions.errors import ActionDispatchError
from actions.inputs.kinds import Choice, Flag, InputKind, Number, Pair, Record, Target, Tool
from actions.types import ActionResult
from world.fatigue.constants import EffortLevel

# The passive slot a ``/secondary`` cast declares into, by the technique's action category.
SECONDARY_SLOT: dict[str, str] = {
    ActionCategory.PHYSICAL: CombatActionSlot.PASSIVE_PHYSICAL,
    ActionCategory.SOCIAL: CombatActionSlot.PASSIVE_SOCIAL,
    ActionCategory.MENTAL: CombatActionSlot.PASSIVE_MENTAL,
}

CAST_INPUTS: dict[str, InputKind] = {
    "technique": Tool(CastableTechnique()),
    # Read from the technique: an opponent or a volatile object for an attack in a fight, an
    # ally for the rest, and out of a fight a face that took part in the scene. Not named
    # ``target``: the action lifecycle reads that name as a game object.
    "aim": Target(CastTarget(), optional=True),
    **pull_inputs(),
    # The resonance to give in to, and after the colon the fury tier, by name or depth.
    "givein": Pair(
        Record(AnyResonance(), kwarg_for_web="resonance_id"),
        Record(FuryTierNamed(), kwarg_for_web="tier_id"),
        optional=True,
    ),
    "variant": Record(AnyResonance(), optional=True),
    "position": Target(PositionHere(), optional=True),
    "position_a": Target(PositionHere(), optional=True, label="first position"),
    "position_b": Target(PositionHere(), optional=True, label="second position"),
    "effort": Choice(EffortLevel, optional=True),
    "wound": Number(minimum=1, optional=True),
    "secondary": Flag(),
    "base": Flag(),
    "openly": Flag(),
    "soulfray": Flag(),
}

# The names above; the engine's kwargs never hold them once translated.
DECLARED = frozenset(CAST_INPUTS)


def _target_kwarg(aim: Any) -> tuple[str, int] | None:
    """The engine kwarg that names ``aim``, and its id; None for no aim."""
    from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    if aim is None:
        return None
    if isinstance(aim, CombatOpponent):
        return "focused_opponent_target_id", aim.pk
    if isinstance(aim, CombatParticipant):
        return "focused_ally_target_id", aim.pk
    if isinstance(aim, Persona):
        return "target_persona_id", aim.pk
    return "volatile_object_target_id", aim.pk


def _wound_id(aim: Any, number: int) -> int:
    """The pk of wound ``number`` on the aimed-at ally's ``wounds`` listing.

    Raises:
        ActionDispatchError: ``TARGET_MISSING`` when the cast has no ally aim, and
            ``TARGET_INVALID`` when the number is past the end of the listing.
    """
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.vitals.wounds import listed_wounds_of  # noqa: PLC0415

    if not isinstance(aim, (CombatParticipant, Persona)):
        raise ActionDispatchError(ActionDispatchError.TARGET_MISSING)
    wounds = listed_wounds_of(aim.character_sheet)
    if number > len(wounds):
        raise ActionDispatchError(ActionDispatchError.TARGET_INVALID)
    return wounds[number - 1].pk


def _place_kwargs(kwargs: dict[str, Any]) -> dict[str, Any] | None:
    """The ``position_params`` the typed positions make: one destination, or a pair."""
    first, second, only = kwargs.get("position_a"), kwargs.get("position_b"), kwargs.get("position")
    if first is not None or second is not None:
        if first is None or second is None:
            raise ActionDispatchError(ActionDispatchError.TARGET_MISSING)
        return {"position_a_id": first.pk, "position_b_id": second.pk}
    return None if only is None else {"destination_position_id": only.pk}


def cast_engine_kwargs(
    kwargs: dict[str, Any],
) -> tuple[dict[str, Any], ActionResult | None]:
    """``kwargs`` with the bound inputs read as the cast engine's own keys, or the refusal.

    The engine's keys already in ``kwargs`` win over what an input would write, so a replay
    that carries them is untouched. The inputs themselves are dropped from the result.
    """
    out = {key: value for key, value in kwargs.items() if key not in DECLARED}
    try:
        _write_engine_keys(kwargs, out)
    except ActionDispatchError as error:
        return out, ActionResult(success=False, message=error.user_message)
    return out, None


def _write_engine_keys(kwargs: dict[str, Any], out: dict[str, Any]) -> None:
    technique = kwargs.get("technique")
    if technique is not None:
        out.setdefault("technique_id", technique.pk)
    aim = _target_kwarg(kwargs.get("aim"))
    if aim is not None:
        out.setdefault(*aim)
    if kwargs.get("wound") is not None:
        out.setdefault("focused_wound_id", _wound_id(kwargs.get("aim"), kwargs["wound"]))
    effort = kwargs.get("effort")
    if effort is not None:
        out.setdefault("effort_level", str(effort.value if hasattr(effort, "value") else effort))
    if kwargs.get("secondary") and technique is not None:
        slot = SECONDARY_SLOT.get(technique.action_category)
        if slot is not None:
            out.setdefault("action_slot", slot)
    _write_choices(kwargs, out)


def _write_choices(kwargs: dict[str, Any], out: dict[str, Any]) -> None:
    for flag, key in (
        ("base", "use_base_form"),
        ("openly", "cast_openly"),
        ("soulfray", "confirm_soulfray_risk"),
    ):
        if kwargs.get(flag):
            out[key] = True
    givein = kwargs.get("givein")
    if givein is not None:
        out.setdefault("fury_resonance_id", givein.first.pk)
        out.setdefault("fury_commitment_id", givein.second.pk)
    variant = kwargs.get("variant")
    if variant is not None:
        out.setdefault("preferred_resonance_id", variant.pk)
    places = _place_kwargs(kwargs)
    if places is not None:
        out.setdefault("position_params", places)
    declaration = pull_declaration(kwargs)
    if declaration is not None:
        out.setdefault("cast_pull", declaration)


__all__ = [
    "CAST_INPUTS",
    "DECLARED",
    "SECONDARY_SLOT",
    "cast_engine_kwargs",
]
