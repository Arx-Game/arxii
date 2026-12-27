"""The fighting styles the game starts with (#5961).

Each one is a way of fighting a player can picture, never a free mix of a weapon and a
defense (owner ruling, 2026-12-26). Two of them can be learned with either of two
defenses. A ``CombatStyle`` holds one defense and one skill, so those two take two rows.

Every Tradition teaches every style. That is a ruling for the start, and staff may add
styles only one Tradition teaches later. A press ticks each Tradition on each style once, so
one that staff untick stays unticked, and one added later is ticked by the next press.

Which vows a style can be used with is a suggestion and not a ruling (#5967). A vow a style
does not list gives a character who fights that way nothing at all, so a vow this list has no
suggestion for is ticked on every style. Staff change the ticks on the style.

A style that lists no weapon kind fights with magic: a technique cast with nothing in hand
keeps its skill.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from world.covenants.constants import DefenseStyle
from world.covenants.models import CombatStyle, CombatStyleGear, CovenantRole
from world.items.constants import GearArchetype
from world.items.crafting.models import AccentArchetypeAllowance
from world.magic.models import Tradition
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows.building import skill_row
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    DefaultSpec,
    LinkSpec,
    Relation,
    RowSpec,
)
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
from world.skills.models import Skill
from world.traits.models import Trait, TraitCategory, TraitType

STYLE_GROUP = "Fighting styles"

_EVASION, _MITIGATION, _BARRIER = (
    DefenseStyle.EVASION,
    DefenseStyle.GEAR_SOAK,
    DefenseStyle.BARRIER,
)
#: "light armor/robes is fine" (owner, 2026-12-26): a style that lists one lists both.
_LIGHT_OR_ROBE = (GearArchetype.LIGHT_ARMOR, GearArchetype.ROBE)
#: Light armor is not here: a mitigation fighter in light armor or none has her own style.
_ARMORED = (GearArchetype.MEDIUM_ARMOR, GearArchetype.HEAVY_ARMOR)

#: The vows whose suggested styles are listed here.
SUGGESTED_VOWS = (
    WARDEN,
    FRONT_LINE,
    AMBUSCADE,
    FULMINATION,
    LIFEWARD,
    CYNOSURE,
    SAGE,
    PATHFINDER,
)


def _all_but(*vows: str) -> tuple[str, ...]:
    return tuple(vow for vow in SUGGESTED_VOWS if vow not in vows)


#: The three that fight in heavy armor.
_ARMORED_VOWS = (WARDEN, FRONT_LINE, LIFEWARD)


@dataclass(frozen=True)
class FightingStyle:
    """One style row. ``fights`` describes it until staff write its name."""

    fights: str
    defense: DefenseStyle
    weapons: tuple[GearArchetype, ...]
    armor: tuple[GearArchetype, ...]
    armor_share_tenths: int
    vows: tuple[str, ...]
    #: The stat a Strike hits with. Blank for magic, whose techniques bring their own.
    hit_stat: str = ""

    @property
    def name(self) -> str:
        return f"{PLACEHOLDER} {self.fights}, {self.defense.label.lower()}"

    @property
    def lookup(self) -> Mapping[str, object]:
        return {"name": self.name}

    @property
    def gear(self) -> tuple[GearArchetype, ...]:
        return (*self.weapons, *self.armor)


_ONE_HANDED = "larger one-handed weapon"
_UNARMED = "unarmed or claws"
_MAGIC = "fights with magic"

FIGHTING_STYLES = (
    FightingStyle(
        "small or thrown weapons",
        _EVASION,
        (GearArchetype.MELEE_SMALL, GearArchetype.THROWN),
        _LIGHT_OR_ROBE,
        3,
        _all_but(WARDEN),
        "agility",
    ),
    FightingStyle(
        _ONE_HANDED,
        _EVASION,
        (GearArchetype.MELEE_ONE_HAND,),
        _LIGHT_OR_ROBE,
        3,
        _all_but(FULMINATION),
        "agility",
    ),
    FightingStyle(
        _ONE_HANDED,
        _MITIGATION,
        (GearArchetype.MELEE_ONE_HAND,),
        _ARMORED,
        10,
        _ARMORED_VOWS,
        "strength",
    ),
    FightingStyle(
        "weapon and shield",
        _MITIGATION,
        (GearArchetype.MELEE_ONE_HAND, GearArchetype.SHIELD),
        _ARMORED,
        10,
        _ARMORED_VOWS,
        "strength",
    ),
    FightingStyle(
        "big two-handed weapon",
        _MITIGATION,
        (GearArchetype.MELEE_TWO_HAND,),
        _ARMORED,
        10,
        _ARMORED_VOWS,
        "strength",
    ),
    FightingStyle(
        "lance", _MITIGATION, (GearArchetype.LANCE,), _ARMORED, 10, _ARMORED_VOWS, "strength"
    ),
    FightingStyle(
        _UNARMED,
        _EVASION,
        (GearArchetype.UNARMED,),
        _LIGHT_OR_ROBE,
        3,
        _all_but(FULMINATION),
        "agility",
    ),
    # What makes this one tough is her vow and her techniques, never the style itself
    # (owner, 2026-12-26). Without them she is weaker than a fighter in armor.
    FightingStyle(
        "light or no armor",
        _MITIGATION,
        (
            GearArchetype.UNARMED,
            GearArchetype.MELEE_SMALL,
            GearArchetype.MELEE_ONE_HAND,
            GearArchetype.MELEE_TWO_HAND,
            GearArchetype.LANCE,
            GearArchetype.SHIELD,
        ),
        _LIGHT_OR_ROBE,
        3,
        _all_but(FULMINATION),
        "strength",
    ),
    FightingStyle(
        "bow or crossbow",
        _EVASION,
        (GearArchetype.RANGED,),
        _LIGHT_OR_ROBE,
        3,
        _all_but(WARDEN, FRONT_LINE),
        "agility",
    ),
    FightingStyle(
        _MAGIC,
        _BARRIER,
        (),
        _LIGHT_OR_ROBE,
        4,
        _all_but(FRONT_LINE, AMBUSCADE, PATHFINDER),
    ),
    FightingStyle(_MAGIC, _EVASION, (), _LIGHT_OR_ROBE, 3, _all_but(FRONT_LINE)),
)


def _works_with(style: FightingStyle, label: str, vow: Relation) -> LinkSpec:
    return LinkSpec(
        group=STYLE_GROUP,
        label=f"{style.name}: works with {label}",
        model=CombatStyle,
        lookup=style.lookup,
        target=vow,
    )


def _vow_ticks(style: FightingStyle, facts: Facts) -> list[DefaultSpec]:
    """The vows the style starts ticked with: its suggested ones, and every vow with no
    suggestion, which would otherwise give nothing to anyone."""
    field = "compatible_roles"
    return [
        *(_works_with(style, slug, by_vow(slug, field)) for slug in style.vows),
        *(
            _works_with(style, vow.name, Relation(field, CovenantRole, {"pk": vow.pk}))
            for vow in facts.vows
            if vow.slug not in SUGGESTED_VOWS
        ),
    ]


def _tradition_ticks(style: FightingStyle, facts: Facts) -> list[DefaultSpec]:
    """Every Tradition in play, each ticked once: one that staff untick stays so."""
    return [
        LinkSpec(
            group=STYLE_GROUP,
            label=f"{style.name}: taught by {tradition.name}",
            model=CombatStyle,
            lookup=style.lookup,
            target=Relation("taught_by", Tradition, {"pk": tradition.pk}),
        )
        for tradition in facts.traditions
    ]


def _style(style: FightingStyle, facts: Facts) -> list[DefaultSpec]:
    hits = (
        (Relation("hit_stat", Trait, {"name": style.hit_stat, "trait_type": TraitType.STAT}),)
        if style.hit_stat
        else ()
    )
    return [
        skill_row(STYLE_GROUP, style.name, TraitCategory.MAGIC, styleable=True),
        RowSpec(
            group=STYLE_GROUP,
            label=style.name,
            model=CombatStyle,
            lookup=style.lookup,
            fields={
                **style.lookup,
                "defense_style": style.defense,
                "armor_share_tenths": style.armor_share_tenths,
            },
            relations=(Relation("skill", Skill, {"name": style.name}), *hits),
        ),
        *(
            RowSpec(
                group=STYLE_GROUP,
                label=f"{style.name}: {kind.label}",
                model=CombatStyleGear,
                lookup={"style__name": style.name, "gear_archetype": kind},
                fields={"gear_archetype": kind},
                relations=(Relation("style", CombatStyle, style.lookup),),
            )
            for kind in style.gear
        ),
        *_tradition_ticks(style, facts),
        *_vow_ticks(style, facts),
    ]


def _small_weapon_accents() -> list[DefaultSpec]:
    """The two accents every other weapon kind takes, so a dagger moved to the small kind
    can still be crafted with them. An accent with no rows goes on anything, so the row is made
    only for one that already lists one-handed weapons: a first row would narrow it."""
    return [
        RowSpec(
            group=STYLE_GROUP,
            label=f"Small weapons can be crafted with {accent}",
            model=AccentArchetypeAllowance,
            lookup={"target__name": accent, "gear_archetype": GearArchetype.MELEE_SMALL},
            fields={"gear_archetype": GearArchetype.MELEE_SMALL},
            relations=(Relation("target", ModifierTarget, {"name": accent}),),
            needs=(
                Relation(
                    "one_handed",
                    AccentArchetypeAllowance,
                    {"target__name": accent, "gear_archetype": GearArchetype.MELEE_ONE_HAND},
                ),
            ),
        )
        for accent in ("menace", "majesty")
    ]


def fighting_style_rows(facts: Facts) -> list[DefaultSpec]:
    """The styles with their skills, gear and vows, and what small weapons can be crafted
    with."""
    return [
        *(spec for style in FIGHTING_STYLES for spec in _style(style, facts)),
        *_small_weapon_accents(),
    ]
