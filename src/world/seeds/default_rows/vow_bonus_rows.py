"""How big a strength each vow gives, and the combat rows those strengths land on (#5967).

A vow gives defense, offense and enhancement of other things, and never a kind of defense: the
styles it works with decide that (owner ruling, 2026-12-26). So a vow's one defense size goes
on every combat row that is a defense. The sizes are suggestions for the owner to tune, and a
row staff changed or deleted stays as they left it.

A size counts from the day the vow is sworn, whatever its thread's level.
"""

from __future__ import annotations

from dataclasses import dataclass

from world.checks.constants import ModifierSize
from world.covenants.models import CovenantRoleBonus
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows.named_rows import modifier_category, modifier_target
from world.seeds.default_rows.specs import DefaultSpec, Relation, RowSpec
from world.seeds.default_rows.vow_rows import (
    AMBUSCADE,
    CYNOSURE,
    FRONT_LINE,
    FULMINATION,
    LIFEWARD,
    PATHFINDER,
    SAGE,
    WARDEN,
    by_vow,
)

VOW_BONUS_GROUP = "Vow bonuses"

#: The names ``world.mechanics.level_terms.COVENANT_LEVEL_TARGETS`` reads.
_COMBAT = "combat"
_ATTACK, _DAMAGE, _DEFENSE = "attack", "damage", "defense"
_TOUGHNESS, _HEALING, _WARDS = "toughness", "healing", "barrier"
_TARGETS = (_ATTACK, _DAMAGE, _DEFENSE, _TOUGHNESS, _HEALING, _WARDS)

_LARGE, _FULL, _GREAT = ModifierSize.LARGE, ModifierSize.FULL, ModifierSize.GREAT


@dataclass(frozen=True)
class VowStrength:
    """What one vow gives."""

    vow: str
    defense: ModifierSize
    offense: ModifierSize
    healing: ModifierSize | None = None

    @property
    def sizes(self) -> dict[str, ModifierSize]:
        """The size on each combat row. A ward grows with the defense, so a vow's defense is
        as good to a fighter whose defense is a ward."""
        sizes = {
            _DEFENSE: self.defense,
            _TOUGHNESS: self.defense,
            _WARDS: self.defense,
            _ATTACK: self.offense,
            _DAMAGE: self.offense,
        }
        if self.healing is not None:
            sizes[_HEALING] = self.healing
        return sizes


VOW_STRENGTHS = (
    VowStrength(WARDEN, _GREAT, _LARGE),
    VowStrength(FRONT_LINE, _FULL, _FULL),
    VowStrength(AMBUSCADE, _LARGE, _FULL),
    VowStrength(FULMINATION, _LARGE, _FULL),
    VowStrength(LIFEWARD, _FULL, _LARGE, healing=_GREAT),
    VowStrength(CYNOSURE, _LARGE, _LARGE),
    VowStrength(SAGE, _LARGE, _LARGE),
    VowStrength(PATHFINDER, _LARGE, _LARGE),
)


def vow_bonus_rows() -> list[DefaultSpec]:
    """The combat rows, then each vow's size on them."""
    return [
        modifier_category(VOW_BONUS_GROUP, _COMBAT),
        *(modifier_target(VOW_BONUS_GROUP, name, _COMBAT) for name in _TARGETS),
        *(
            RowSpec(
                group=VOW_BONUS_GROUP,
                label=f"{strength.vow}: {size.label} {target}",
                model=CovenantRoleBonus,
                lookup={
                    "covenant_role__slug": strength.vow,
                    "modifier_target__name": target,
                    "modifier_target__category__name": _COMBAT,
                },
                # The size is what counts. The old per-level number is read only without one.
                fields={"size": size, "bonus_per_level": 0},
                relations=(
                    by_vow(strength.vow),
                    Relation(
                        "modifier_target",
                        ModifierTarget,
                        {"name": target, "category__name": _COMBAT},
                    ),
                ),
            )
            for strength in VOW_STRENGTHS
            for target, size in strength.sizes.items()
        ),
    ]
