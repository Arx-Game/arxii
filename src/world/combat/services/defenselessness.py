"""One question, "can this target defend itself", and the blow that needs no roll (#5350).

A blow is made with no attack roll in two cases: the target cannot defend itself, or the attack
is ranged and the target stands at the shooter's own position (point blank). Skipping the roll is
never a penalty to the attacker. Only a target that cannot defend itself is struck as a critical
hit (owner ruling 2026-12-16, "Critical only if defenseless"); a point-blank blow at a target that
can still defend skips the roll and lands as an ordinary hit, the outcome a plain success gives.

"Cannot defend itself" is read from capabilities alone: awareness is 0, or movement and limb
use are both 0. A boss held by its lock condition is defenseless only when that condition
carries the movement and limb use rows; nothing here names a boss.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL, SUCCESS_TIER_MIN_LEVEL
from world.checks.types import CheckResult
from world.combat.constants import DEFENSE_AVOIDS_HIT_LEVEL
from world.conditions.constants import FoundationalCapability

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.conditions.models import CapabilityType

#: A defender who made no roll counts as missing by two steps: the lowest defense level that
#: ``npc_attack_grade`` turns into an NPC crit. A barrier still soaks the blow as it does a miss.
UNDEFENDED_LEVEL = DEFENSE_AVOIDS_HIT_LEVEL - 2

#: A defender who made no roll against a point-blank missile counts as missing by one step: the
#: defense level ``npc_attack_grade`` turns into an ordinary NPC hit, never a crit.
POINT_BLANK_LEVEL = DEFENSE_AVOIDS_HIT_LEVEL - 1


def cannot_defend(target: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - a character or an opponent
    """Whether ``target`` cannot defend itself: no awareness, or no movement and no limb use.

    A target with a sheet is read by the sheet's capability oracle, any other object by its
    innate levels and conditions. A foundational capability nobody has authored a row for
    cannot have been lowered, so it never makes a target defenseless.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        capability_level_from_conditions,
        get_effective_capability_level,
    )

    sheet = CharacterSheet.objects.filter(character=target).first()

    def level(capability: CapabilityType) -> Decimal:
        if sheet is not None:
            return get_effective_capability_level(sheet, capability)
        return capability_level_from_conditions(target, capability)

    rows = {
        row.name: row
        for row in CapabilityType.objects.filter(
            name__in=(
                FoundationalCapability.AWARENESS,
                FoundationalCapability.MOVEMENT,
                FoundationalCapability.LIMB_USE,
            )
        )
    }
    awareness = rows.get(FoundationalCapability.AWARENESS)
    if awareness is not None and level(awareness) <= 0:
        return True
    movement = rows.get(FoundationalCapability.MOVEMENT)
    limbs = rows.get(FoundationalCapability.LIMB_USE)
    return movement is not None and limbs is not None and level(movement) <= 0 and level(limbs) <= 0


def point_blank(
    attacker: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a character or an opponent
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a character or an opponent, as position_of takes
) -> bool:
    """Whether both hold the same position. A side with no position is never point blank."""
    from world.areas.positioning.services import position_of  # noqa: PLC0415

    if attacker is None:
        return False
    origin = position_of(attacker)
    spot = position_of(target)
    return origin is not None and spot is not None and origin.pk == spot.pk


def needs_no_attack_roll(
    attacker: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a character or an opponent
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a character or an opponent
    *,
    ranged: bool,
) -> bool:
    """Whether the blow from ``attacker`` at ``target`` lands with no attack roll."""
    return cannot_defend(target) or (ranged and point_blank(attacker, target))


def undefended_level(
    attacker: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a character or an opponent
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a character or an opponent
    *,
    ranged: bool,
) -> int | None:
    """The defense level a defender counts as having when she is asked for no defense roll.

    ``UNDEFENDED_LEVEL`` (a critical blow) when she cannot defend herself, ``POINT_BLANK_LEVEL``
    (an ordinary hit) when she can but the blow is a ranged one from her own position, and None
    when she is rolled against as always.
    """
    if cannot_defend(target):
        return UNDEFENDED_LEVEL
    if ranged and point_blank(attacker, target):
        return POINT_BLANK_LEVEL
    return None


def landed_without_roll(
    check_type: CheckType,
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a character or an opponent
) -> CheckResult:
    """The synthetic result of a blow at ``target`` that skipped its attack roll: a critical hit
    when the target cannot defend itself, else an ordinary hit (``landed_as_hit``)."""
    if cannot_defend(target):
        return landed_as_critical(check_type)
    return landed_as_hit(check_type)


def landed_as_critical(check_type: CheckType) -> CheckResult:
    """A result at the lowest critical tier with no roll behind it.

    The synthetic result of a blow that skipped its attack roll against something that cannot
    defend: every reader of the outcome (the impact roll's floor, the damage multiplier) sees a
    critical hit, and nothing is recorded as rolled. With no outcome tier at the critical level
    there is nothing to land it as, which is a configuration error, never a blow that quietly
    lands as something less (the Required content page lists the tier).
    """
    return _landed_at(check_type, CRITICAL_SUCCESS_TIER_MIN_LEVEL, "critical")


def landed_as_hit(check_type: CheckType) -> CheckResult:
    """A result at the lowest plain-success tier with no roll behind it: what a point-blank blow
    at a target that can still defend lands as. Like the critical, an absent tier is a
    configuration error."""
    return _landed_at(check_type, SUCCESS_TIER_MIN_LEVEL, "success")


def _landed_at(check_type: CheckType, level: int, word: str) -> CheckResult:
    """A roll-less result at the lowest outcome tier from ``level`` up, or a configuration error."""
    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    outcome = (
        CheckOutcome.objects.filter(success_level__gte=level).order_by("success_level").first()
    )
    if outcome is None:
        msg = (
            f"No check outcome at the {word} success level "
            f"({level}) to land a blow that needs no roll as."
        )
        raise ModifierConfigError(msg)
    return CheckResult(  # noqa: OWNED_OUTPUT a blow that skips its roll has no roll to own
        check_type=check_type,
        outcome=outcome,
        chart=None,
        roller_rank=None,
        target_rank=None,
        rank_difference=0,
        trait_points=0,
        aspect_bonus=0,
        total_points=0,
    )
