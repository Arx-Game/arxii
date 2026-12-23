"""How the fighting styles and the Traditions are set, and what a Tradition's training gives.

The authoring guide gives each of these in full (#5669). A style staff have not named yet is
found by the name of its skill. Renaming a style in admin renames that skill too, so a style
renamed there before the press is not found: the page lists its links as blocked.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from evennia_extensions.cached_property import pop_cached_rows
from world.character_creation.constants import (
    CG_MODIFIER_CATEGORY,
    MAGIC_TRAINING_POINTS_TARGET,
    TraditionState,
)
from world.character_creation.models import SchoolingLine, TraditionStateLine
from world.covenants.models import CombatStyle, CombatStyleGear
from world.distinctions.models import Distinction, DistinctionEffect
from world.items.constants import GearArchetype
from world.magic.constants import AFFINITY_ABYSSAL, AFFINITY_CELESTIAL, AFFINITY_PRIMAL
from world.magic.models import Affinity, Gift, TechniqueStyle, Tradition, TraditionGiftGrant
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows.building import change_values
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    ChangeSpec,
    DefaultSpec,
    FillSpec,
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
from world.traits.models import Trait

_STYLES = "Fighting style settings"
_LIGHT, _MEDIUM, _SHIELD, _UNARMED, _ONE_HAND, _TWO_HAND, _RANGED, _THROWN = (
    GearArchetype.LIGHT_ARMOR,
    GearArchetype.MEDIUM_ARMOR,
    GearArchetype.SHIELD,
    GearArchetype.UNARMED,
    GearArchetype.MELEE_ONE_HAND,
    GearArchetype.MELEE_TWO_HAND,
    GearArchetype.RANGED,
    GearArchetype.THROWN,
)


@dataclass(frozen=True)
class _Style:
    """What one style takes. ``share`` and ``stat`` are an old value and a new one."""

    lookup: Mapping[str, object]
    called: str
    taught_by: tuple[str, ...]
    vows: tuple[str, ...]
    share: tuple[int, int] | None = None
    stat: tuple[str, str] | None = None
    #: Each gear kind the style is made with and the kind that takes its place.
    swaps: tuple[tuple[GearArchetype, GearArchetype], ...] = ()
    adds: tuple[GearArchetype, ...] = ()


def _unnamed(  # noqa: PLR0913 - a style's name in the seed and each setting the guide gives it
    kind: str,
    number: int,
    taught_by: tuple[str, ...],
    vows: tuple[str, ...],
    *,
    share: tuple[int, int] | None = None,
    stat: tuple[str, str] | None = None,
    swaps: tuple[tuple[GearArchetype, GearArchetype], ...] = (),
    adds: tuple[GearArchetype, ...] = (),
) -> _Style:
    name = f"Placeholder {kind} Style {number}"
    return _Style({"skill__name": name}, name, taught_by, vows, share, stat, swaps, adds)


_DEADLY_DANCE = {"name": "The Deadly Dance"}
_FIGHTING_STYLES = (
    # Staff wrote this one: its Traditions, its armor share and its gear are theirs.
    _Style(_DEADLY_DANCE, "The Deadly Dance", (), (WARDEN, AMBUSCADE, FRONT_LINE)),
    _unnamed(
        "Mitigation",
        1,
        ("Furyborn", "Oath of the First Children", "Metallic Order"),
        (WARDEN, FRONT_LINE),
        share=(6, 10),
        adds=(_SHIELD,),
    ),
    _unnamed(
        "Mitigation",
        2,
        ("The Red Feast", "Furyborn"),
        (LIFEWARD, FRONT_LINE, WARDEN),
        share=(6, 8),
        swaps=((_ONE_HAND, _TWO_HAND), (_SHIELD, _UNARMED)),
    ),
    _unnamed(
        "Mitigation",
        3,
        ("Order of the Lys", "Lesser Church of Luxen", "The Vigil", "The Lumenaires"),
        (LIFEWARD, WARDEN),
        share=(7, 10),
        swaps=((_TWO_HAND, _SHIELD),),
    ),
    _unnamed(
        "Barrier",
        1,
        ("Umbral Web", "Envalan", "Masque"),
        (CYNOSURE, SAGE, LIFEWARD),
        swaps=((_SHIELD, _LIGHT),),
        adds=(_ONE_HAND,),
    ),
    _unnamed(
        "Barrier",
        2,
        (
            "Sanguinus",
            "Late Cardian",
            "Metallic Order",
            "Fractals of the Abyss",
            "The Lumenaires",
        ),
        (FULMINATION, SAGE),
        share=(5, 4),
        stat=("presence", "intellect"),
        swaps=((_LIGHT, _ONE_HAND),),
    ),
    _unnamed(
        "Barrier",
        3,
        ("Envalan", "Fractals of the Abyss", "The Vigil"),
        (CYNOSURE, SAGE, FULMINATION),
        share=(5, 4),
        swaps=((_MEDIUM, _LIGHT),),
    ),
    _unnamed(
        "Barrier",
        4,
        ("Masque", "Unbound"),
        (SAGE, CYNOSURE, LIFEWARD),
        share=(6, 4),
        stat=("presence", "charm"),
        swaps=((_ONE_HAND, _LIGHT),),
    ),
    _unnamed(
        "Evasion",
        2,
        ("Masque", "La Chasse", "Unbound"),
        (SAGE, PATHFINDER, AMBUSCADE),
        share=(4, 3),
        swaps=((_ONE_HAND, _UNARMED),),
    ),
    _unnamed(
        "Evasion",
        3,
        ("Umbral Web", "Late Cardian", "La Chasse"),
        (FULMINATION, PATHFINDER, SAGE),
        stat=("agility", "perception"),
        swaps=((_ONE_HAND, _RANGED),),
    ),
    _unnamed(
        "Evasion",
        4,
        ("Masque", "Unbound"),
        (AMBUSCADE, PATHFINDER),
        share=(5, 4),
        swaps=((_RANGED, _ONE_HAND),),
    ),
    _unnamed(
        "Evasion",
        5,
        ("Oath of the First Children", "La Chasse", "Unbound"),
        (WARDEN, AMBUSCADE, FRONT_LINE),
        share=(5, 4),
        swaps=((_THROWN, _UNARMED),),
    ),
)


def _by_stat(name: str) -> Relation:
    return Relation("hit_stat", Trait, {"name": name})


def _style_gear(style: _Style) -> list[DefaultSpec]:
    where = {f"style__{column}": value for column, value in style.lookup.items()}
    specs: list[DefaultSpec] = [
        ChangeSpec(
            group=_STYLES,
            label=f"{style.called}: gear",
            model=CombatStyleGear,
            lookup={**where, "gear_archetype": old},
            old={"gear_archetype": old},
            new={"gear_archetype": new},
        )
        for old, new in style.swaps
    ]
    specs += [
        RowSpec(
            group=_STYLES,
            label=f"{style.called} fights with {kind.label}",
            model=CombatStyleGear,
            lookup={**where, "gear_archetype": kind},
            fields={"gear_archetype": kind},
            relations=(Relation("style", CombatStyle, style.lookup),),
        )
        for kind in style.adds
    ]
    return specs


def _fighting_styles() -> list[DefaultSpec]:
    specs: list[DefaultSpec] = [
        FillSpec(
            group=_STYLES,
            label="The Deadly Dance: agility",
            model=CombatStyle,
            lookup=_DEADLY_DANCE,
            column="hit_stat",
            target=_by_stat("agility"),
        )
    ]
    for style in _FIGHTING_STYLES:
        if style.share is not None:
            specs += change_values(
                _STYLES,
                CombatStyle,
                style.lookup,
                style.called,
                {"armor_share_tenths": style.share},
            )
        if style.stat is not None:
            old, new = style.stat
            specs.append(
                ChangeSpec(
                    group=_STYLES,
                    label=f"{style.called}: hit stat",
                    model=CombatStyle,
                    lookup=style.lookup,
                    old={"hit_stat__name": old},
                    targets=(_by_stat(new),),
                )
            )
        specs += _style_gear(style)
        links = [
            *(Relation("taught_by", Tradition, {"name": name}) for name in style.taught_by),
            *(by_vow(slug, "compatible_roles") for slug in style.vows),
        ]
        for link in links:
            (linked,) = link.lookup.values()
            says = "taught by" if link.model is Tradition else "works with"
            specs.append(
                LinkSpec(
                    group=_STYLES,
                    label=f"{style.called}: {says} {linked}",
                    model=CombatStyle,
                    lookup=style.lookup,
                    target=link,
                )
            )
    return specs


#: By Tradition: the affinities and the Gifts it favors, a Gift by its substance.
_FAVORED = {
    "Umbral Web": ((AFFINITY_ABYSSAL,), ("silk", "shadow")),
    "The Fearful Odds": ((AFFINITY_ABYSSAL, AFFINITY_PRIMAL), ("shadow", "lightning")),
    "Smiling Shadows": ((AFFINITY_ABYSSAL,), ("shadow",)),
    "Masque": ((AFFINITY_PRIMAL, AFFINITY_ABYSSAL), ("reflection", "air")),
    "Furyborn": ((AFFINITY_PRIMAL,), ("stone", "beasts")),
    "Sanguinus": ((AFFINITY_PRIMAL, AFFINITY_ABYSSAL), ("blood", "flesh")),
    "The Red Feast": ((AFFINITY_ABYSSAL,), ("flesh", "blood")),
    "Envalan": ((AFFINITY_ABYSSAL,), ("venom", "water")),
    "Fractals of the Abyss": ((AFFINITY_ABYSSAL,), ("reflection", "ice")),
    "Late Cardian": ((AFFINITY_PRIMAL,), ("fire", "ink")),
    "Metallic Order": ((AFFINITY_PRIMAL,), ("stone", "lightning", "ink")),
    "Oath of the First Children": ((AFFINITY_PRIMAL,), ("air", "lightning", "beasts")),
    "The Vigil": ((AFFINITY_CELESTIAL, AFFINITY_PRIMAL), ("the dead", "ink")),
    "Lesser Church of Luxen": ((AFFINITY_CELESTIAL,), ("light", "ink")),
    "Order of the Lys": ((AFFINITY_CELESTIAL,), ("light", "stone")),
    "The Lumenaires": ((AFFINITY_CELESTIAL,), ("light", "flesh")),
    "La Chasse": ((AFFINITY_PRIMAL, AFFINITY_CELESTIAL), ("beasts", "air")),
}


def _tradition_fit() -> list[DefaultSpec]:
    group = "Tradition fit"
    specs: list[DefaultSpec] = []
    for name, (affinities, substances) in _FAVORED.items():
        tradition = {"name": name}
        specs += [
            LinkSpec(
                group=group,
                label=f"{name} favors {affinity}",
                model=Tradition,
                lookup=tradition,
                target=Relation("favored_affinities", Affinity, {"name": affinity}),
            )
            for affinity in affinities
        ]
        specs += [
            RowSpec(
                group=group,
                label=f"{name} favors the Gift of {substance}",
                model=TraditionGiftGrant,
                lookup={"tradition__name": name, "gift__substance__name": substance},
                relations=(
                    Relation("tradition", Tradition, tradition),
                    Relation("gift", Gift, {"substance__name": substance}),
                ),
            )
            for substance in substances
        ]
    return specs


_TRAINING_SLUG = "tradition-training"
#: By state: the drawback its line carries, and the few words the line reads.
_STATE_LINES = {
    TraditionState.LIVING_MASTERS: ("", "its teachers are alive"),
    TraditionState.TEACHERS_GONE: ("orphaned-tradition", "its teachers are gone"),
    TraditionState.SELF_TAUGHT: ("unbound", "nobody taught the character"),
}
_SCHOOLING_LINES = ("no training", "some training", "full training")


def _forget_effects(
    effect: DistinctionEffect, _credit: dict[str, object], _guard: object
) -> list[DistinctionEffect]:
    """Drop the list of effects its distinction keeps, which an effect's save does not."""
    pop_cached_rows(Distinction, effect.distinction_id, "cached_effects")
    return []


def _tradition_training() -> list[DefaultSpec]:
    group = "Tradition training"
    training = {"slug": _TRAINING_SLUG}
    points = {
        "name": MAGIC_TRAINING_POINTS_TARGET,
        "category__name": CG_MODIFIER_CATEGORY,
    }
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label="Tradition Training: 20 points for magic skills at each rank",
            model=DistinctionEffect,
            lookup={
                "distinction__slug": _TRAINING_SLUG,
                **{f"target__{column}": value for column, value in points.items()},
            },
            fields={"value_per_rank": 20},
            relations=(
                Relation("distinction", Distinction, training),
                Relation("target", ModifierTarget, points),
            ),
            after_create=_forget_effects,
        )
    ]
    for state, (drawback, says) in _STATE_LINES.items():
        carries = (Relation("carries", Distinction, {"slug": drawback}),) if drawback else ()
        specs.append(
            RowSpec(
                group=group,
                label=f"State line: {state.label}",
                model=TraditionStateLine,
                lookup={"state": state},
                fields={"state": state, "entry_line": f"{PLACEHOLDER} {says}"},
                relations=carries,
            )
        )
    for rank, says in enumerate(_SCHOOLING_LINES):
        specs.append(
            RowSpec(
                group=group,
                label=f"Schooling line {rank}: {says}",
                model=SchoolingLine,
                lookup={"rank": rank},
                fields={
                    "rank": rank,
                    "name": f"{PLACEHOLDER} {says}",
                    "player_line": f"{PLACEHOLDER} what {says} means",
                },
                relations=(Relation("grants", Distinction, training),) if rank else (),
            )
        )
    return specs


def style_rows() -> list[DefaultSpec]:
    """Every write about fighting, casting and what a Tradition gives."""
    return [
        *_fighting_styles(),
        *_tradition_fit(),
        *_tradition_training(),
        *change_values(
            "Unseen casting",
            TechniqueStyle,
            {"name": "Susurration"},
            "Susurration",
            {"cast_concealment": (0, 2)},
        ),
    ]
