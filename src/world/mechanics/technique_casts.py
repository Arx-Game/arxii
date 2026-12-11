"""A roll a technique's capability opened is a cast of that technique (#5503, ADR-5503).

Knowing a technique gives none of its capabilities. When a technique source opens a roll
(a challenge approach, a mission option, a support move), taking it casts the technique:
``use_technique`` pays the anima (out of a fight her control usually brings it to 0, and a
shortfall overspends into Soulfray, never a refusal), and the roll runs as the cast's
``resolve_fn``. The grant's value at the cast's power is what the roll adds for the
capability, so a pulled thread counts. Movement uses and dodges are casts the same way
(``world.combat.services.movement_use``, #5066).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.magic.models import TechniqueCapabilityGrant
    from world.magic.types.power_ledger import PowerLedger


@dataclass
class CapabilityCast[RollResult]:
    """The ``resolve_fn`` ``use_technique`` runs once the cast is paid: make the roll.

    ``roll`` is called with the grant's value at this cast's power and the cast's pull
    bonus, and returns what the roll returns (a ``ChallengeResolutionResult``, a
    ``CheckResult``); ``use_technique`` reads its ``check_result`` for a control mishap.
    """

    grant: TechniqueCapabilityGrant | None
    roll: Callable[[int, int], RollResult]
    result: RollResult | None = None

    def __call__(
        self,
        *,
        power: int,  # noqa: ARG002 - the ledger carries it
        ledger: PowerLedger,
        extra_modifiers: int = 0,
    ) -> RollResult:
        value = (
            self.grant.calculate_value(effective_power=ledger.total)
            if self.grant is not None
            else 0
        )
        self.result = self.roll(value, extra_modifiers)
        return self.result


def cast_for_roll[RollResult](
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object, as use_technique
    technique_id: int,
    capability_id: int,
    roll: Callable[[int, int], RollResult],
) -> RollResult:
    """Cast technique ``technique_id`` and make ``roll`` as the cast.

    In a fight the cast takes the encounter's stakes (a player who is not connected is
    never at lethal risk, "AFK never kills") and the round's context; out of one it is
    non-lethal, as a scene cast is. The cast always goes: lack of anima overspends into
    Soulfray (owner ruling 2026-11-08). A cast a ``TECHNIQUE_PRE_CAST`` trigger cancels
    gives nothing: the attempt is still made, with no capability value, so every caller
    (a web dispatch, a round's declarations, a reaction, a stunt) gets its result.
    """
    from world.combat.services.movement_use import player_is_present  # noqa: PLC0415
    from world.magic.models import Technique, TechniqueCapabilityGrant  # noqa: PLC0415
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    technique = Technique.objects.get(pk=technique_id)
    grant = TechniqueCapabilityGrant.objects.filter(
        technique=technique, capability_id=capability_id
    ).first()
    lethal, surplus_waived, situation_ctx = _cast_stakes(character)
    cast: CapabilityCast[RollResult] = CapabilityCast(grant=grant, roll=roll)
    use = use_technique(
        character=character,
        technique=technique,
        resolve_fn=cast,
        lethal=lethal and player_is_present(character),
        surplus_waived=surplus_waived,
        cast_check=resolve_cast_check(character, technique),
        situation_ctx=situation_ctx,
    )
    if not use.confirmed or cast.result is None:
        return roll(0, 0)
    return cast.result


def cast_link_points(check_type: CheckType, capability_id: int, value: int) -> int:
    """What a cast's capability ``value`` adds to a roll of ``check_type`` through its links.

    A roll with no capability term of its own (a mission option, a support move) counts a
    capability only through the check type's ``CheckTypeCapabilityModifier`` rows, which read
    the standing value. A cast's value is not standing, so it is weighted here the same way:
    ``int(sum of weight x value)``, truncated toward zero.
    """
    weighted = sum(
        (
            row.weight * value
            for row in check_type.cached_capability_rows
            if row.capability_id == capability_id
        ),
        Decimal(0),
    )
    return int(weighted)


def _cast_stakes(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object
) -> tuple[bool, bool, object | None]:
    """``(lethal, surplus_waived, situation_ctx)`` for a cast ``character`` makes now."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    try:
        sheet = character.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return False, False, None
    combat = resolve_combat_round_context(sheet)
    if combat is None:
        return False, False, None
    lethal = combat.participant.encounter.is_lethal
    return lethal, not lethal, combat
