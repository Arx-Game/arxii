"""How the Traditions are set, and what a Tradition's training gives.

The authoring guide gives each of these in full (#5669). The fighting styles are in
``fighting_style_rows``.
"""

from __future__ import annotations

from evennia_extensions.cached_property import pop_cached_rows
from world.character_creation.constants import (
    CG_MODIFIER_CATEGORY,
    MAGIC_TRAINING_POINTS_TARGET,
    TraditionState,
)
from world.character_creation.models import SchoolingLine, TraditionStateLine
from world.distinctions.models import Distinction, DistinctionEffect
from world.magic.constants import AFFINITY_ABYSSAL, AFFINITY_CELESTIAL, AFFINITY_PRIMAL
from world.magic.models import Affinity, Gift, TechniqueStyle, Tradition, TraditionGiftGrant
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows.building import change_values
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    DefaultSpec,
    LinkSpec,
    Relation,
    RowSpec,
)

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
    """Every write about casting and what a Tradition gives."""
    return [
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
