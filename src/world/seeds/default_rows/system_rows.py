"""Covenant levels, honored deeds, standoffs, conjured walls and four smaller settings (#5662).

Each table here is read by a feature that was built and stayed off, because production held
no row in it. Every number is a starting point for the owner to tune.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from actions.models import ConsequencePool
from world.areas.positioning.constants import CONJURED_BARRIER_CHALLENGE_NAME
from world.checks.models import Consequence
from world.companions.factories_combat import (
    COMPANION_DEFEAT_POOL_NAME,
    COMPANION_DIE_LABEL,
    COMPANION_RECOVER_LABEL,
    COMPANION_STAY_INCAPACITATED_LABEL,
)
from world.conditions.constants import DurationType
from world.conditions.models import CapabilityType
from world.covenants.models import CovenantLevelThreshold
from world.magic.constants import ParticipationRule, RitualExecutionKind
from world.magic.models import LevelPowerConfig, Ritual
from world.mechanics.constants import CHECK_CATEGORY_NAME, ChallengeType, ResolutionType
from world.mechanics.models import (
    Application,
    ChallengeApproach,
    ChallengeCategory,
    ChallengeTemplate,
    ChallengeTemplateConsequence,
    ChallengeTemplateProperty,
    ModifierTarget,
    Property,
)
from world.seeds.default_rows.building import (
    FAILURE,
    PARTIAL,
    SUCCESS,
    outcome,
    pool_entry,
    settings_row,
)
from world.seeds.default_rows.condition_building import by_check, by_condition, condition
from world.seeds.default_rows.named_rows import modifier_target
from world.seeds.default_rows.specs import PLACEHOLDER, DefaultSpec, Relation, RowSpec
from world.societies.honors import HONORS_SERVICE_PATH
from world.societies.models import LegendLevelCalibration
from world.standoffs.constants import TermsEffect
from world.standoffs.models import StandoffApproach, StandoffConfig, StandoffTerms

#: The Legend a covenant's members must have earned between them to reach each level.
COVENANT_LEVELS = {
    1: 0,
    2: 100,
    3: 300,
    4: 600,
    5: 1000,
    6: 1500,
    7: 2100,
    8: 2800,
    9: 3600,
    10: 4500,
}
#: The rite a player performs to honor a deed.
RITE_OF_HONORS = f"{PLACEHOLDER} rite of honors"
#: The highest level a class level can hold.
_HIGHEST_LEVEL = 30


def _covenant_levels() -> list[DefaultSpec]:
    return [
        RowSpec(
            group="Covenant levels",
            label=f"Covenant level {level} takes {legend} Legend",
            model=CovenantLevelThreshold,
            lookup={"level": level},
            fields={"level": level, "required_legend": legend},
        )
        for level, legend in COVENANT_LEVELS.items()
    ]


def _honored_deeds() -> list[DefaultSpec]:
    """The rite, and one row for every level from 0: a level with no row refuses the honor.

    The rite is found by the function it runs, as the code finds it, so one staff already
    made under another name gets no twin.
    """
    specs: list[DefaultSpec] = [
        RowSpec(
            group="Honored deeds",
            label=f"{RITE_OF_HONORS} (ritual)",
            model=Ritual,
            lookup={"service_function_path": HONORS_SERVICE_PATH},
            fields={
                "service_function_path": HONORS_SERVICE_PATH,
                "name": RITE_OF_HONORS,
                "description": PLACEHOLDER,
                "narrative_prose": PLACEHOLDER,
                "execution_kind": RitualExecutionKind.SERVICE,
                "participation_rule": ParticipationRule.SINGLE_ACTOR,
                "client_hosted": True,
                "hedge_accessible": False,
                "glimpse_eligible": False,
            },
        )
    ]
    for level in range(_HIGHEST_LEVEL + 1):
        step = max(level, 1)
        added, title = 10 * step, 50 * (step + 1)
        specs.append(
            RowSpec(
                group="Honored deeds",
                label=f"Level {level}: an honor adds {added} Legend, a title takes {title}",
                model=LegendLevelCalibration,
                lookup={"level": level},
                fields={
                    "level": level,
                    "honor_hares_required": 1,
                    "honor_value_added": added,
                    "deed_title_threshold": title,
                },
            )
        )
    return specs


@dataclass(frozen=True)
class _Approach:
    """One way to press a group: what is rolled, and what it draws on."""

    name: str
    check: str
    capability: str
    sway: str = ""
    verbal: bool = True
    damages_morale: bool = False
    casts_technique: bool = False


#: The two that need no words work on a creature that speaks no language.
_APPROACHES = (
    _Approach(
        "threat without words",
        "Intimidation",
        "intimidation",
        sway="menace",
        verbal=False,
        damages_morale=True,
    ),
    _Approach("persuasion", "Persuasion", "persuasion"),
    _Approach("charm", "Seduction", "charm", sway="allure"),
    _Approach("bluff", "Deceive", "deception"),
    _Approach(
        "display of a technique",
        "Intimidation",
        "intimidation",
        sway="menace",
        verbal=False,
        damages_morale=True,
        casts_technique=True,
    ),
)
#: What a group can be offered, and what a critical success gives instead.
_TERMS = (
    ("they let the party pass", TermsEffect.PASS, TermsEffect.TURN),
    ("they leave", TermsEffect.FLEE, ""),
)
LETS_PASS = f"{PLACEHOLDER} lets the party pass"
TURNED = f"{PLACEHOLDER} turned to the party's side"


def _standoff_approach(group: str, order: int, approach: _Approach) -> RowSpec:
    name = {"name": f"{PLACEHOLDER} {approach.name}"}
    relations = (
        by_check((approach.check, "Social")),
        Relation("capability", CapabilityType, {"name": approach.capability}),
    )
    if approach.sway:
        sway = {"name": approach.sway, "category__name": "roll_modifier"}
        relations += (Relation("sway_target", ModifierTarget, sway),)
    return RowSpec(
        group=group,
        label=f"{name['name']} rolls {approach.check} (standoff approach)",
        model=StandoffApproach,
        lookup=name,
        fields={
            **name,
            "is_verbal": approach.verbal,
            "damages_morale": approach.damages_morale,
            "casts_technique": approach.casts_technique,
            "display_order": order,
        },
        relations=relations,
    )


def _standoff_terms(
    group: str, order: int, name: str, effect: TermsEffect, critical: TermsEffect | str
) -> RowSpec:
    lookup = {"name": f"{PLACEHOLDER} {name}"}
    return RowSpec(
        group=group,
        label=f"{lookup['name']} (standoff terms)",
        model=StandoffTerms,
        lookup=lookup,
        fields={**lookup, "effect": effect, "critical_effect": critical, "display_order": order},
    )


def _standoffs() -> list[DefaultSpec]:
    group = "Standoffs"
    return [
        *(
            condition(group, name, "Social", lasts=DurationType.SCENE, rounds=1, is_negative=False)
            for name in (LETS_PASS, TURNED)
        ),
        *settings_row(
            group,
            StandoffConfig,
            "Standoff settings",
            relations=(
                by_check(("Insight", "Mental"), "read_check_type"),
                by_check(("Persuasion", "Social"), "terms_check_type"),
                by_condition(LETS_PASS, "pass_condition"),
                by_condition(TURNED, "turn_condition"),
            ),
        ),
        *(_standoff_approach(group, order, row) for order, row in enumerate(_APPROACHES, 1)),
        *(_standoff_terms(group, order, *row) for order, row in enumerate(_TERMS, 1)),
    ]


def _conjured_walls() -> list[DefaultSpec]:
    """The challenge a wall-raising technique mints, and one way past it: a climb."""
    group = "Conjured walls"
    wall = {"name": CONJURED_BARRIER_CHALLENGE_NAME}
    of_wall = Relation("challenge_template", ChallengeTemplate, wall)
    kind = {"name": "Environmental"}
    passed = {"label": f"{PLACEHOLDER} the wall is passed"}
    climb = {"name": "Ascend", "capability__name": "traversal"}
    return [
        RowSpec(
            group=group,
            label=f"{kind['name']} (challenge category)",
            model=ChallengeCategory,
            lookup=kind,
            fields=kind,
        ),
        RowSpec(
            group=group,
            label=f"{wall['name']} (challenge)",
            model=ChallengeTemplate,
            lookup=wall,
            fields={**wall, "severity_level": 2, "challenge_type": ChallengeType.INHIBITOR},
            relations=(Relation("category", ChallengeCategory, kind),),
        ),
        RowSpec(
            group=group,
            label=f"{wall['name']} is elevated",
            model=ChallengeTemplateProperty,
            lookup={"challenge_template__name": wall["name"], "property__name": "elevated"},
            fields={"value": 1},
            relations=(of_wall, Relation("property", Property, {"name": "elevated"})),
        ),
        RowSpec(
            group=group,
            label=f"{SUCCESS}: {passed['label']} (consequence)",
            model=Consequence,
            lookup=passed,
            fields={**passed, "weight": 1},
            relations=(outcome(SUCCESS),),
        ),
        RowSpec(
            group=group,
            label=f"{wall['name']}: a success takes the wall down",
            model=ChallengeTemplateConsequence,
            lookup={
                "challenge_template__name": wall["name"],
                "consequence__label": passed["label"],
            },
            fields={"resolution_type": ResolutionType.DESTROY},
            relations=(of_wall, Relation("consequence", Consequence, passed)),
        ),
        RowSpec(
            group=group,
            label=f"{wall['name']}: climbed with Athletics",
            model=ChallengeApproach,
            lookup={"challenge_template__name": wall["name"], "application__name": "Ascend"},
            fields={"display_name": f"{PLACEHOLDER} climb over"},
            relations=(
                of_wall,
                Relation("application", Application, climb),
                by_check(("Athletics", "Exploration")),
            ),
        ),
    ]


def _companion_defeat() -> list[DefaultSpec]:
    """What becomes of a companion beaten in a fight that can kill."""
    group = "Companion defeat"
    pool = {"name": COMPANION_DEFEAT_POOL_NAME}
    drawn: tuple[tuple[str, str, Mapping[str, object]], ...] = (
        (SUCCESS, COMPANION_RECOVER_LABEL, {"weight": 2}),
        (PARTIAL, COMPANION_STAY_INCAPACITATED_LABEL, {"weight": 3}),
        (FAILURE, COMPANION_DIE_LABEL, {"weight": 1, "character_loss": True}),
    )
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{pool['name']} (consequence pool)",
            model=ConsequencePool,
            lookup=pool,
            fields=pool,
        )
    ]
    for tier, label, fields in drawn:
        lookup = {"label": label}
        specs += [
            RowSpec(
                group=group,
                label=f"{tier}: {label} (consequence)",
                model=Consequence,
                lookup=lookup,
                fields={**lookup, **fields},
                relations=(outcome(tier),),
            ),
            pool_entry(group, pool["name"], label),
        ]
    return specs


def system_rows() -> list[DefaultSpec]:
    """Covenant levels, honored deeds, standoffs, walls, companions, foes and level power."""
    return [
        *_covenant_levels(),
        *_honored_deeds(),
        *_standoffs(),
        *_conjured_walls(),
        *_companion_defeat(),
        modifier_target("Sizing up a foe", "consider_bias_direction", CHECK_CATEGORY_NAME),
        *settings_row(
            "Level in magic",
            LevelPowerConfig,
            "Level power settings",
            fields={"character_level_bonus": 1, "technique_level_bonus": 1},
        ),
    ]
