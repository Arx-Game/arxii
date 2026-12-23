"""The values a press changes once, from a listed old one (#5640, #5662).

These are columns that still hold the value the game made the row with, and the factory
leftovers of #4389. Every change names its old value, and a row that holds anything else is
left as it is.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.db import models

from world.character_creation.models import Beginnings
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.conditions.constants import DurationType
from world.conditions.models import ConditionCategory, ConditionStage, ConditionTemplate
from world.magic.constants import (
    AFFINITY_ABYSSAL,
    AFFINITY_CELESTIAL,
    AFFINITY_PRIMAL,
    SOULFRAY_SEED_TEMPLATE_NAME,
)
from world.magic.models import (
    Affinity,
    KindledStrengthTier,
    Resonance,
    ResonanceChargeStep,
    SoulfrayConfig,
)
from world.magic.models.soulfray import AnimaRitualBudgetAward
from world.mechanics.models import PropertyCategory
from world.npc_services.models import TrainOfferDetails
from world.seeds.default_rows.building import CRITICAL, PARTIAL, SUCCESS
from world.seeds.default_rows.condition_building import category
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.named_rows import CONDITION_EFFECT, LEFTOVER_CONDITION_EFFECT
from world.seeds.default_rows.specs import (
    ChangeSpec,
    DefaultSpec,
    FillSpec,
    LinkSpec,
    Relation,
    column_name,
)
from world.seeds.modifier_values import ANIMA_POOL_BY_LEVEL
from world.species.models import Species
from world.worship.constants import FavorAwardKind
from world.worship.models import FavorOutcomeAward


def _change(
    group: str,
    model: type[models.Model],
    lookup: Mapping[str, object],
    subject: str,
    changes: Mapping[str, tuple[object, object]],
) -> list[ChangeSpec]:
    """One change for each column of ``changes``, which gives its old value and its new one."""
    return [
        ChangeSpec(
            group=group,
            label=f"{subject}: {column_name(model, column)}",
            model=model,
            lookup=lookup,
            old={column: old},
            new={column: new},
        )
        for column, (old, new) in changes.items()
    ]


#: The color each resonance was made with, and the color it takes.
_LEFTOVER_COLOR = "#8C8C8C"
_COLORS = (
    ("Arderi", "#f3680f"),
    ("Sereni", "#67c0d5"),
    ("Audax", "#f14445"),
    ("Medita", "#7973ca"),
    ("Fera", "#37a643"),
    ("Civitas", "#cda448"),
    ("Firma", "#9b673b"),
    ("Vola", "#0dcbc3"),
    ("Bene", "#ffefb1"),
    ("Liberare", "#bcf8fe"),
    ("Fidelis", "#d2e9ff"),
    ("Misera", "#ffdbf1"),
    ("Fortis", "#ffe897"),
    ("Honoris", "#f6f3dc"),
    ("Verax", "#e8f8ff"),
    ("Copperi", "#c0fdcc"),
    ("Praedari", "#3d0005"),
    ("Dominari", "#1d0638"),
    ("Perfidus", "#00280b"),
    ("Maligna", "#2f0118"),
    ("Tremora", "#03102c"),
    ("Saevus", "#490000"),
    ("Insidia", "#002225"),
    ("Despari", "#080b14"),
)

#: What each kindled strength gives, by its rank.
_STRENGTHS = {
    1: {
        "min_severity": 1,
        "pull_levels": 5,
        "dig_deep_scale_percent": 10,
        "earn_percent": 50,
        "cast_power": 1,
    },
    2: {
        "min_severity": 2,
        "pull_levels": 10,
        "dig_deep_scale_percent": 25,
        "earn_percent": 100,
        "cast_power": 3,
    },
    3: {
        "min_severity": 3,
        "pull_levels": 20,
        "dig_deep_scale_percent": 50,
        "earn_percent": 150,
        "cast_power": 6,
    },
}

_AFFINITY_NUMBERS = {
    AFFINITY_ABYSSAL: {"gain_fatigue": (0, 1), "spend_worth_floor_percent": (0, 110)},
    AFFINITY_CELESTIAL: {"gain_fatigue": (0, 1), "other_affinity_gain_floor_percent": (100, 10)},
    AFFINITY_PRIMAL: {"gain_fatigue": (0, 1)},
}

#: By rank: how hard the charge is to resist, the strength it kindles at, what it adds to the
#: Abyssal share, and the harm of a failed resist and of a critical failure.
_CHARGE_STEPS = (
    (1, 1, None, 0, 0, 1),
    (2, 2, 1, 5, 1, 2),
    (3, 3, 2, 10, 2, 3),
    (4, 4, 3, 20, 3, 4),
)


def _magic_values(facts: Facts) -> list[DefaultSpec]:
    specs: list[DefaultSpec] = []
    for name, color in _COLORS:
        specs += _change(
            "Resonance colors",
            Resonance,
            {"name": name},
            name,
            {"color_hex": (_LEFTOVER_COLOR, color)},
        )
    for rank, values in _STRENGTHS.items():
        specs += _change(
            "Kindled strengths",
            KindledStrengthTier,
            {"rank": rank},
            f"Strength {rank}",
            {column: (0, value) for column, value in values.items()},
        )
    for name, changes in _AFFINITY_NUMBERS.items():
        specs += _change("Affinity numbers", Affinity, {"name": name}, name, changes)
    for name in ("Elf", "Vampire"):
        specs += _change(
            "Eternal youth", Species, {"name": name}, name, {"eternal_youth": (False, True)}
        )
    for lesson in facts.academy_lessons:
        specs += _change(
            "Academy lessons",
            TrainOfferDetails,
            {"pk": lesson.pk},
            lesson.name,
            {"instruction_bonus": (0, 5)},
        )
    return specs


def _charge_steps() -> list[DefaultSpec]:
    group = "Charge steps"
    specs: list[DefaultSpec] = []
    for rank, difficulty, strength, share, failure, botch in _CHARGE_STEPS:
        lookup = {"rank": rank}
        blanks = {
            "resist_difficulty_level": difficulty,
            "failure_harm": failure,
            "botch_harm": botch,
        }
        specs += [
            FillSpec(
                group=group,
                label=f"Step {rank}: {column_name(ResonanceChargeStep, column)} {value}",
                model=ResonanceChargeStep,
                lookup=lookup,
                column=column,
                value=value,
            )
            for column, value in blanks.items()
        ]
        if strength is not None:
            specs.append(
                FillSpec(
                    group=group,
                    label=f"Step {rank}: kindled strength {strength}",
                    model=ResonanceChargeStep,
                    lookup=lookup,
                    column="kindled_strength",
                    target=Relation("kindled_strength", KindledStrengthTier, {"rank": strength}),
                )
            )
        if share:
            specs += _change(
                group,
                ResonanceChargeStep,
                lookup,
                f"Step {rank}",
                {"added_share": (0, share)},
            )
    return specs


def _layered_species() -> list[DefaultSpec]:
    """What #5612 needs: Vampire and Dhampir sit on a species the character had before."""
    group = "Layered species"
    dhampir = {"name": "Dhampir"}
    return [
        *_change(group, Species, {"name": "Vampire"}, "Vampire", {"is_layered": (False, True)}),
        # Together, because only a layered species may be born into its layer.
        ChangeSpec(
            group=group,
            label="Dhampir: layered, and born to a vampire",
            model=Species,
            lookup=dhampir,
            old={"is_layered": False, "base_from_parent": False},
            new={"is_layered": True, "base_from_parent": True},
        ),
        ChangeSpec(
            group=group,
            label="Dhampir: no longer a kind of Vampire",
            model=Species,
            lookup=dhampir,
            old={"parent__name": "Vampire"},
            new={"parent": None},
        ),
        LinkSpec(
            group=group,
            label="Peerage of Ariwn: Human before undeath",
            model=Beginnings,
            lookup={"name": "Peerage of Ariwn"},
            target=Relation("allowed_base_species", Species, {"name": "Human"}),
        ),
    ]


_LEFTOVERS = "Factory leftovers"
_COOLDOWN = "Cooldown"
_TETHER_STRAIN, _TETHER_ACTIVE = "Tether Strain", "Soul Tether Active"
_CORRUPTED = ("Corrupted by Arderi", "Corrupted by Despari")
#: The five buffs of the vows with the category each was made in.
_OATHBOUND = {
    "Oathbound Resolve": "Category 17",
    "Oathbound Fury I": "Category 18",
    "Oathbound Fury II": "Category 19",
    "Oathbound Bulwark": "Category 20",
    "Oathbound Grace": "Category 21",
}
#: Each condition with the category it was made in and the one it belongs in.
_RECATEGORIZED = (
    (SOULFRAY_SEED_TEMPLATE_NAME, "Category 0", "Magical"),
    (_TETHER_STRAIN, "Category 15", "Magical"),
    (_TETHER_ACTIVE, "Category 16", "Magical"),
    ("Corrupted by Arderi", "Category 0", "Corruption"),
    ("Corrupted by Despari", "Category 1", "Corruption"),
    ("Divine Intervention Cooldown", "Category 0", _COOLDOWN),
    *((name, old, "Buff") for name, old in _OATHBOUND.items()),
)
_LEFTOVER_ROUNDS = 2


def _factory_leftovers() -> list[DefaultSpec]:
    """What a test factory left on rows production uses (#4389)."""
    specs: list[DefaultSpec] = [
        ChangeSpec(
            group=_LEFTOVERS,
            label=f"{name}: lasts until cured",
            model=ConditionTemplate,
            lookup={"name": name},
            old={"default_duration_type": DurationType.ROUNDS, "default_duration_value": 3},
            new={"default_duration_type": DurationType.UNTIL_CURED},
        )
        for name in (SOULFRAY_SEED_TEMPLATE_NAME, _TETHER_STRAIN, _TETHER_ACTIVE, *_CORRUPTED)
    ]
    for name in (_TETHER_STRAIN, *_CORRUPTED):
        for order in range(1, 6):
            specs += _change(
                _LEFTOVERS,
                ConditionStage,
                {"condition__name": name, "stage_order": order},
                f"{name} stage {order}",
                {"rounds_to_next": (_LEFTOVER_ROUNDS, None)},
            )
    for name in _OATHBOUND:
        specs += _change(
            _LEFTOVERS,
            ConditionTemplate,
            {"name": name},
            name,
            {"is_negative": (True, False)},
        )
    specs += _change(
        _LEFTOVERS,
        PropertyCategory,
        {"name": CONDITION_EFFECT},
        "Property category",
        {"name": (LEFTOVER_CONDITION_EFFECT, CONDITION_EFFECT)},
    )
    specs.append(category(_LEFTOVERS, _COOLDOWN))
    specs += [
        ChangeSpec(
            group=_LEFTOVERS,
            label=f"{name}: category {new}",
            model=ConditionTemplate,
            lookup={"name": name},
            old={"category__name": old},
            targets=(Relation("category", ConditionCategory, {"name": new}),),
        )
        for name, old, new in _RECATEGORIZED
    ]
    return specs


def _anima_pools() -> list[DefaultSpec]:
    """Each level still at 100 a level takes the steep table (#5664)."""
    lane = ModifierLane.ANIMA_POOL
    specs: list[DefaultSpec] = []
    for level, pool in ANIMA_POOL_BY_LEVEL:
        if pool != 100 * level:
            specs += _change(
                "Anima pools",
                ModifierLevelBaseline,
                {"lane": lane, "level": level},
                f"Anima pool level {level}",
                {"baseline": (100 * level, pool)},
            )
    return specs


def _anima_percentages() -> list[DefaultSpec]:
    """The ritual's numbers, read as percentages of maximum anima (#5664). They are one group,
    so one press covers them all. A value staff have already changed is skipped, and the others
    still change."""
    group = "Anima ritual percentages"
    specs: list[DefaultSpec] = []
    for tier, old, new in ((CRITICAL, 10, 100), (SUCCESS, 6, 50), (PARTIAL, 3, 25)):
        specs += _change(
            group,
            AnimaRitualBudgetAward,
            {"outcome_tier__name": tier},
            f"Ritual on {tier}",
            {"budget": (old, new)},
        )
    specs += _change(
        group,
        SoulfrayConfig,
        {"pk": 1},
        "Soulfray settings",
        {"ritual_severity_cost_per_point": (1, 8)},
    )
    for tier, old, new in ((SUCCESS, 5, 40), (PARTIAL, 3, 25)):
        specs += _change(
            group,
            FavorOutcomeAward,
            {"config__pk": 1, "kind": FavorAwardKind.CHOSEN_ANIMA, "outcome_tier__name": tier},
            f"Chosen anima on {tier}",
            {"amount": (old, new)},
        )
    return specs


def corrections(facts: Facts) -> list[DefaultSpec]:
    """The listed changes, and the blanks of the charge steps that go with one of them."""
    return [
        *_magic_values(facts),
        *_charge_steps(),
        *_layered_species(),
        *_factory_leftovers(),
        *_anima_pools(),
        *_anima_percentages(),
    ]
