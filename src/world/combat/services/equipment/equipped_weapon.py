"""Equipped weapon selection and profile."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import ModifierSize
from world.combat.services.equipment.combat_target_bonus import _combat_target_bonus

if TYPE_CHECKING:
    from typeclasses.characters import Character
    from world.combat.types import WeaponContribution
    from world.items.models import ItemInstance
    from world.magic.models.techniques import AbstractDamageProfile


def _equipped_weapon_archetype(character: Character) -> str | None:
    """The ``gear_archetype`` of character's strongest equipped weapon, or None."""
    inst = _select_equipped_weapon(character)
    if inst is None:
        return None
    return inst.template.gear_archetype


def _select_equipped_weapon(character: Character) -> ItemInstance | None:
    """The character's strongest equipped weapon instance: the highest share of a level.

    The strength is the one the damage level reads (``item_level_share`` of the weapon's
    own level, shifted by its quality, #5424), so the weapon picked is the weapon whose damage
    is counted. A broken weapon, or one with no level of its own, is not a weapon in hand.

    Deterministic: max by that share, tie-break by item_instance pk (lowest pk wins, via
    negating pk in the comparison key).
    """
    from world.combat.services.damage_level import item_level_share  # noqa: PLC0415
    from world.items.constants import WEAPON_ARCHETYPES  # noqa: PLC0415
    from world.mechanics.level_terms import holder_level_of  # noqa: PLC0415

    sheet = character.character_sheet
    holder_level = holder_level_of(sheet) if sheet is not None else 1
    best = None
    for equipped in character.equipped_items:
        inst = equipped.item_instance
        level = inst.template.item_level
        if inst.template.gear_archetype not in WEAPON_ARCHETYPES or level is None:
            continue
        if inst.is_broken:
            continue
        share = item_level_share(inst, ModifierSize.FULL, holder_level)
        if share is None:
            # The check lane has no rows to read a share from, so the weapon's level shifted by
            # its quality orders the weapons the same way.
            share = Decimal(level) * inst._quality_multiplier()  # noqa: SLF001
        if share <= 0:
            continue
        key = (share, -inst.pk)
        if best is None or key > best[0]:
            best = (key, inst)
    return best[1] if best is not None else None


def effective_weapon_profile(character: Character) -> WeaponContribution | None:
    """The character's strongest equipped weapon as a combat contribution."""
    from world.combat.types import WeaponContribution  # noqa: PLC0415

    inst = _select_equipped_weapon(character)
    if inst is None:
        return None
    return WeaponContribution(damage_type=inst.effective_weapon_damage_type)


def weapon_damage_bonus_points(sheet: object) -> int:
    """The points the covenant-role weapon-damage bonus adds to a weapon's part (#5424).

    A bonus authored with a size is a level term (``covenant_role_level_terms``), so this is
    only what is left as flat points. The weapon's own damage is its level, read by the
    damage level, not a number here.
    """
    from world.items.constants import WEAPON_DAMAGE_TARGET_NAME  # noqa: PLC0415

    return _combat_target_bonus(sheet, WEAPON_DAMAGE_TARGET_NAME)


def splits_weapon_part(profile: AbstractDamageProfile, weapon: WeaponContribution | None) -> bool:
    """Whether ``profile`` deals the equipped weapon's damage as a part of its own (#5026):
    a typed weapon profile with a weapon in hand."""
    return profile.uses_equipped_weapon and weapon is not None and profile.damage_type is not None


def _wear_equipped_weapon(character: Character) -> None:
    """Apply one point of durability wear to the character's strongest weapon.

    Called once per landed weapon-based attack (not once per damage profile), so
    a multi-component technique does not double-wear the weapon.
    """
    weapon_inst = _select_equipped_weapon(character)
    if weapon_inst is None:
        return
    from world.items.services.durability import decrement_item_durability  # noqa: PLC0415

    decrement_item_durability(item_instance=weapon_inst)
