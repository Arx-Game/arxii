"""Conditions with their settings filled in, and the rows that name them (#5640).

Nine names are ones the code or the guide already uses. Every other condition is called
``PLACEHOLDER`` and a few words saying what it does, for the owner to rename.

The penalties and bonuses on a stacking condition here are what one stack gives.
"""

from __future__ import annotations

from collections.abc import Mapping

from actions.constants import ActionCategory
from actions.models import ConsequencePool
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.models.flows import FlowDefinition, FlowStepDefinition
from flows.models.triggers import TriggerDefinition
from world.checks.constants import EffectType, InfectionTarget
from world.checks.models import Consequence, ConsequenceEffect
from world.conditions.berserk_content import COMPULSION_RESIST_CHECK_NAME
from world.conditions.constants import (
    BreakFreeMode,
    CompulsionWant,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DurationType,
    FoundationalCapability,
    ResonanceEffectAction,
    SightCapability,
)
from world.conditions.models import (
    BreathHoldConfig,
    BreathHoldDurationAward,
    Compulsion,
    ConditionConditionInteraction,
    ConditionDamageDealtModifier,
    ConditionDamageInteraction,
    ConditionDamageOverTime,
    ConditionModifierEffect,
    ConditionResonanceEffect,
    ConditionStage,
    ConditionStruggleBand,
)
from world.magic.audere import AudereThreshold
from world.magic.constants import (
    AFFINITY_ABYSSAL,
    AFFINITY_CELESTIAL,
    AFFINITY_PRIMAL,
    SOULFRAY_SEED_TEMPLATE_NAME,
)
from world.magic.models import AffinityInteraction, CorruptionConfig, Resonance
from world.mechanics.constants import FATIGUE_REGAIN_CATEGORY_NAME
from world.mechanics.models import ModifierTarget, Property
from world.mechanics.property_reader import forget_listed_properties
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    PARTIAL,
    SUCCESS,
    check_category,
    check_type,
    outcome,
    pool_entry,
    settings_row,
    tier_awards,
)
from world.seeds.default_rows.condition_building import (
    by_check,
    by_condition,
    by_damage,
    capability,
    check_modifier,
    condition,
    effect,
    feelings,
    named_by,
    resistance,
    stage,
    trigger_link,
)
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.first_rows import (
    ABYSSAL_DAMAGE,
    DAMAGE_TYPES,
    DISMAY_CONDITION_NAME,
    HARMFUL_PROPERTY_NAME,
)
from world.seeds.default_rows.named_rows import DEATH_DEFERRED, STRUGGLE
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    DefaultSpec,
    FillSpec,
    LinkSpec,
    Relation,
    RowSpec,
)
from world.vitals.constants import ENDURANCE_CHECK_NAME, SURVIVABILITY_CHECK_CATEGORY
from world.vitals.seeds import BREATH_HOLD_ROUNDS_BY_OUTCOME

COMBAT, SOCIAL, MENTAL, MAGIC, PHYSICAL = "Combat", "Social", "Mental", "Magic", "Physical"
WILLPOWER = ("Willpower", MENTAL)
MELEE = ("Melee Attack", COMBAT)
RANGED = ("Ranged Attack", COMBAT)
DEFENSE = ("Physical Defense", COMBAT)

#: What the code finds these conditions by, or what the guide's cards call them.
SIGNED, UNBOUND = "Signed", "Unbound"
STACKING_DEBUFF = f"{PLACEHOLDER} stacking debuff"
CLASH_LOCK = f"{PLACEHOLDER} clash lock"
GUARDED_ALLY = f"{PLACEHOLDER} guarded ally"
STACKING_RAGE = f"{PLACEHOLDER} stacking rage"
INTANGIBLE_FORM = f"{PLACEHOLDER} intangible form"
COMPULSION = f"{PLACEHOLDER} compulsion"
HARM = f"{PLACEHOLDER} harm from a place"


def _new_conditions(facts: Facts) -> list[DefaultSpec]:
    group = "New conditions"
    until_fight_ends = {"lasts": DurationType.UNTIL_END_OF_COMBAT, "rounds": 1}
    shaken_off = {"break_free_mode": BreakFreeMode.SELF_INITIATED}
    # The types staff wrote, and the ones the first rows make.
    listed = {name.casefold() for name in DAMAGE_TYPES}
    damage_types = [(name, None) for name in DAMAGE_TYPES]
    damage_types += [
        (row.name, row.pk) for row in facts.damage_types if row.name.casefold() not in listed
    ]
    return [
        condition(
            group,
            "Drowning",
            STRUGGLE,
            relations=(by_check(("Athletics", "Exploration"), "break_free_check_type"),),
            **shaken_off,
        ),
        effect(
            group,
            "Drowning",
            ConditionDamageOverTime,
            by_damage("Water"),
            {"base_damage": 2, "scales_with_severity": True},
            "2 Water damage each round, for each severity",
        ),
        capability(
            group,
            "Drowning",
            FoundationalCapability.SPEECH,
            "-3 for each severity",
            value=-3,
            level_tenths=-6,
            scales_with_severity=True,
        ),
        effect(
            group,
            "Drowning",
            ConditionDamageInteraction,
            by_damage("Lightning"),
            {"damage_modifier_percent": 50},
            "Lightning damage +50 percent",
        ),
        condition(group, "Despair", "Debuff", rounds=2),
        *(check_modifier(group, "Despair", kind, -1, scales=True) for kind in (COMBAT, SOCIAL)),
        check_modifier(group, "Despair", MENTAL, -1, scales=True),
        condition(group, "Doubt", "Debuff", rounds=10),
        check_modifier(group, "Doubt", SOCIAL, -1, scales=True),
        condition(group, "Cowed", MENTAL, rounds=2),
        *(check_modifier(group, "Cowed", attack, -1, scales=True) for attack in (MELEE, RANGED)),
        condition(group, "Craving", MENTAL),
        check_modifier(group, "Craving", ("Composure", SOCIAL), -1, scales=True),
        check_modifier(group, "Craving", WILLPOWER, -1, scales=True),
        condition(group, UNBOUND, "Buff", rounds=7, is_negative=False),
        stage(group, UNBOUND, 1, rounds_to_next=3),
        stage(group, UNBOUND, 2, rounds_to_next=2),
        stage(group, UNBOUND, 3),
        check_modifier(group, (UNBOUND, 1), DEFENSE, -2),
        *(
            effect(
                group,
                (UNBOUND, 1),
                ConditionDamageDealtModifier,
                by_damage(name, pk),
                {"modifier_percent": 25},
                f"{name} damage dealt +25 percent",
            )
            for name, pk in damage_types
        ),
        check_modifier(group, (UNBOUND, 2), COMBAT, -1),
        check_modifier(group, (UNBOUND, 3), COMBAT, -2),
        LinkSpec(
            group=group,
            label=f"delighted on {UNBOUND} stage 1",
            model=ConditionStage,
            lookup={"condition__name": UNBOUND, "stage_order": 1},
            target=Relation("properties", Property, {"name": "delighted"}),
            on_link=forget_listed_properties,
        ),
        condition(group, SIGNED, "Debuff", max_stacks=5, **until_fight_ends),
        *(check_modifier(group, SIGNED, attack, -1) for attack in (MELEE, RANGED)),
        condition(
            group, "Halo", "Buff", rounds=2, is_negative=False, draws_aggro=True, aggro_priority=1
        ),
        condition(group, "Betrayed", MENTAL, rounds=2),
        check_modifier(group, "Betrayed", DEFENSE, -2, scales=True),
        condition(group, STACKING_DEBUFF, "Debuff", max_stacks=3),
        *(check_modifier(group, STACKING_DEBUFF, check, -1) for check in (MELEE, DEFENSE)),
        condition(
            group,
            CLASH_LOCK,
            "Control",
            is_clash_lock=True,
            clash_lock_strength=2,
            relations=(by_check(WILLPOWER, "break_free_check_type"),),
            **shaken_off,
        ),
        condition(
            group,
            GUARDED_ALLY,
            "Reactive",
            is_negative=False,
            source_guards_bearer=True,
            relations=(by_condition(SIGNED, "retaliation_condition"),),
        ),
        condition(
            group,
            STACKING_RAGE,
            "Emotional",
            is_negative=False,
            max_stacks=3,
            draws_aggro=True,
            aggro_priority=1,
            **until_fight_ends,
        ),
        resistance(group, STACKING_RAGE, PHYSICAL, 1),
        condition(group, INTANGIBLE_FORM, "Incorporeal", is_negative=False, holds_breath=True),
        resistance(group, INTANGIBLE_FORM, PHYSICAL, 3),
        *_held_breath(group),
        *feelings(group, STACKING_DEBUFF, "enthralled", HARMFUL_PROPERTY_NAME),
        *feelings(group, CLASH_LOCK, "bound", HARMFUL_PROPERTY_NAME),
        *feelings(group, STACKING_RAGE, "furious"),
    ]


def _held_breath(group: str) -> list[DefaultSpec]:
    """How long a character can hold a form that lasts while they hold their breath."""
    return [
        check_category(group, SURVIVABILITY_CHECK_CATEGORY),
        *check_type(group, ENDURANCE_CHECK_NAME, SURVIVABILITY_CHECK_CATEGORY, {"stamina": "1.00"}),
        *settings_row(
            group,
            BreathHoldConfig,
            "Breath hold settings",
            relations=(by_check((ENDURANCE_CHECK_NAME, SURVIVABILITY_CHECK_CATEGORY)),),
        ),
        *tier_awards(
            group,
            BreathHoldDurationAward,
            "rounds",
            BREATH_HOLD_ROUNDS_BY_OUTCOME,
            "rounds of held breath",
        ),
    ]


def _forced_burn(group: str, name: str, percents: Mapping[str, int]) -> list[RowSpec]:
    """The share of her burn a failed resist forces into the cast, for each result."""
    return [
        RowSpec(
            group=group,
            label=f"{name}: {tier} forces {percent} percent of the burn",
            model=ConditionStruggleBand,
            lookup={"condition__name": name, "outcome__name": tier},
            fields={"forced_burn_percent": percent},
            relations=(by_condition(name), outcome(tier, "outcome")),
        )
        for tier, percent in percents.items()
    ]


_FORCED_BURN = {CRITICAL_FAILURE: 50, FAILURE: 25, PARTIAL: 10, SUCCESS: 0, CRITICAL: 0}


def _compulsion() -> list[DefaultSpec]:
    group = "Compulsion"
    resist = (COMPULSION_RESIST_CHECK_NAME, "Species")
    return [
        *check_type(
            group,
            COMPULSION_RESIST_CHECK_NAME,
            "Species",
            {"willpower": "1.00", "composure": "0.50"},
        ),
        condition(
            group,
            COMPULSION,
            "Madness",
            lasts=DurationType.SCENE,
            rounds=1,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            relations=(by_check(resist, "break_free_check_type"),),
        ),
        check_modifier(group, COMPULSION, MENTAL, -1, scales=True),
        RowSpec(
            group=group,
            label=f"{COMPULSION} wants her to work the resonance into her magic",
            model=Compulsion,
            lookup={"condition__name": COMPULSION},
            fields={
                "wants": CompulsionWant.WORK_RESONANCE,
                "base_difficulty_level": 1,
                "difficulty_per_severity_tenths": 5,
            },
            relations=(by_condition(COMPULSION), by_check(resist)),
        ),
        *_forced_burn(group, COMPULSION, _FORCED_BURN),
        named_by(
            group, CorruptionConfig, "Corruption settings", "compulsion_condition", COMPULSION
        ),
    ]


def _healing() -> list[DefaultSpec]:
    """A heal that pushes a Celestial resonance, and one that leaves Abyssal corruption."""
    group = "Healing conditions"
    kinds = (
        (f"{PLACEHOLDER} redeeming heal", "Misera", ResonanceEffectAction.PUSH_AURA, False),
        (
            f"{PLACEHOLDER} corrupting heal",
            "Insidia",
            ResonanceEffectAction.ACCRUE_CORRUPTION,
            True,
        ),
    )
    specs: list[DefaultSpec] = []
    for name, resonance, action, negative in kinds:
        relation = Relation("resonance", Resonance, {"name": resonance})
        specs += [
            condition(
                group,
                name,
                "Charm",
                is_negative=negative,
                break_free_mode=BreakFreeMode.SELF_INITIATED,
                relations=(by_check(WILLPOWER, "break_free_check_type"),),
            ),
            effect(
                group,
                name,
                ConditionResonanceEffect,
                relation,
                {"action": action, "amount": 3, "rounds_to_take_hold": 2},
                f"{resonance}, {action.label.casefold()} 3 after 2 rounds",
            ),
        ]
    return specs


#: A harm condition is spent as it lands, so the trigger answers an Until Used condition only.
#: The condition's own name is not in the filter, so renaming the condition changes nothing.
_HARM_FILTER = {
    "and": [
        {"path": "target", "op": "==", "value": "self"},
        {
            "path": "instance.condition.default_duration_type",
            "op": "==",
            "value": DurationType.UNTIL_USED.value,
        },
    ]
}
#: The casters a charged Abyssal place tests, with the penalty of each of the two stages. The
#: Celestial one is slightly worse, as the guide asks. The numbers are proposed.
_PLACES = ((AFFINITY_PRIMAL, -5, -10), (AFFINITY_CELESTIAL, -6, -12))
#: An Abyssal place corrupts a Primal caster and rejects a Celestial one, and only a place that
#: corrupts forces a burn.
_FORCED_INTO = frozenset({AFFINITY_PRIMAL})


def _place_conditions() -> list[DefaultSpec]:
    group = "Place conditions"
    flow = "place_harm"
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{flow} (flow)",
            model=FlowDefinition,
            lookup={"name": flow},
            fields={"name": flow},
        ),
        RowSpec(
            group=group,
            label=f"{flow}: deals {ABYSSAL_DAMAGE} damage that never kills",
            model=FlowStepDefinition,
            lookup={"flow__name": flow, "variable_name": "deal_condition_harm"},
            fields={
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "variable_name": "deal_condition_harm",
                "parameters": {"payload": "@payload", "damage_type": ABYSSAL_DAMAGE},
            },
            relations=(Relation("flow", FlowDefinition, {"name": flow}),),
            needs=(by_damage(ABYSSAL_DAMAGE),),
        ),
        RowSpec(
            group=group,
            label="place_harm_on_condition_applied (trigger)",
            model=TriggerDefinition,
            lookup={"name": "place_harm_on_condition_applied"},
            fields={
                "name": "place_harm_on_condition_applied",
                "event_name": EventName.CONDITION_APPLIED,
                "base_filter_condition": _HARM_FILTER,
            },
            relations=(Relation("flow_definition", FlowDefinition, {"name": flow}),),
        ),
        condition(group, HARM, "Magical", lasts=DurationType.UNTIL_USED, rounds=1),
        trigger_link(group, HARM, "place_harm_on_condition_applied"),
    ]
    for affinity, first, second in _PLACES:
        specs += _place_pairing(group, affinity, first, second)
    return specs


def _place_pairing(group: str, affinity: str, first: int, second: int) -> list[DefaultSpec]:
    """What an Abyssal place does to casters of ``affinity``, and the shield from it."""
    place = f"{PLACEHOLDER} {affinity} caster in an Abyssal place"
    shield = f"{PLACEHOLDER} {affinity} caster fortified"
    pairing = {
        "source_affinity__name": affinity,
        "environment_affinity__name": AFFINITY_ABYSSAL,
    }
    interactions = (
        (
            ConditionInteractionTrigger.ON_SELF_APPLIED,
            ConditionInteractionOutcome.REMOVE_OTHER,
            "ends the place condition",
        ),
        (
            ConditionInteractionTrigger.ON_OTHER_APPLIED,
            ConditionInteractionOutcome.PREVENT_OTHER,
            "keeps the place condition off",
        ),
    )
    specs: list[DefaultSpec] = [
        condition(
            group,
            place,
            STRUGGLE,
            lasts=DurationType.UNTIL_CURED,
            rounds=0,
            can_be_dispelled=False,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_tenths_per_severity=10,
            relations=(by_check(WILLPOWER, "break_free_check_type"),),
        ),
        stage(group, place, 1, severity_threshold=1),
        stage(group, place, 2, severity_threshold=2),
        check_modifier(group, (place, 1), MAGIC, first),
        check_modifier(group, (place, 2), MAGIC, second),
        condition(
            group,
            shield,
            "Magical",
            lasts=DurationType.SCENE,
            rounds=1,
            is_negative=False,
            can_be_dispelled=False,
        ),
    ]
    specs += [
        RowSpec(
            group=group,
            label=f"{shield}: {says}",
            model=ConditionConditionInteraction,
            lookup={
                "condition__name": shield,
                "other_condition__name": place,
                "trigger": trigger,
            },
            fields={"trigger": trigger, "outcome": result},
            relations=(by_condition(shield), by_condition(place, "other_condition")),
        )
        for trigger, result, says in interactions
    ]
    if affinity in _FORCED_INTO:
        specs += _forced_burn(group, place, _FORCED_BURN)
    page = f"{affinity} casters in Abyssal places"
    specs += [
        named_by(group, AffinityInteraction, page, column, name, pairing)
        for column, name in (
            ("place_condition", place),
            ("fortified_condition", shield),
            ("harm_condition", HARM),
        )
    ]
    return specs


def _sights() -> list[DefaultSpec]:
    group = "Sights"
    specs: list[DefaultSpec] = []
    for sight in (
        SightCapability.AURA_SIGHT,
        SightCapability.SCAR_SIGHT,
        SightCapability.PERK_SIGHT,
        SightCapability.TRUE_SIGHT,
    ):
        name = f"{PLACEHOLDER} {sight.replace('_', ' ')}"
        specs += [
            condition(group, name, "Buff", lasts=DurationType.SCENE, rounds=1, is_negative=False),
            capability(group, name, sight, "at one level", level_tenths=10),
        ]
    return specs


def _audere() -> list[DefaultSpec]:
    group = "Audere conditions"
    names = {
        "audere_condition": f"{PLACEHOLDER} Audere",
        "audere_majora_condition": f"{PLACEHOLDER} Audere Majora",
    }
    specs: list[DefaultSpec] = []
    for column, name in names.items():
        specs += [
            condition(
                group,
                name,
                "Magical",
                lasts=DurationType.UNTIL_END_OF_COMBAT,
                rounds=1,
                is_negative=False,
                can_be_dispelled=False,
            ),
            *feelings(group, name, DEATH_DEFERRED),
            named_by(group, AudereThreshold, "Audere threshold", column, name),
        ]
    return specs


#: The stages of a drink or a drug with the penalty each lays, and the checks it lays it on.
_INTOXICANTS = (
    ("Intoxicated", (-1, -2, -4, -6), (PHYSICAL, MENTAL)),
    ("Dusted", (-1, -2, -4, -6), (MENTAL, COMBAT)),
    ("Hazed", (-1, -3), (MENTAL, PHYSICAL)),
)
_EMOTIONS = (
    ("Embarrassed", SOCIAL, -1),
    ("Humiliated", SOCIAL, -3),
    ("Shamed", SOCIAL, -2),
    ("Angry", MENTAL, -2),
)


def _penalties() -> list[DefaultSpec]:
    group = "Penalties on existing conditions"
    mental_regain = Relation(
        "modifier_target",
        ModifierTarget,
        {"name": ActionCategory.MENTAL.value, "category__name": FATIGUE_REGAIN_CATEGORY_NAME},
    )
    return [
        *(check_modifier(group, name, checks, value) for name, checks, value in _EMOTIONS),
        *(
            check_modifier(group, (name, order), checks, value)
            for name, values, kinds in _INTOXICANTS
            for order, value in enumerate(values, start=1)
            for checks in kinds
        ),
        resistance(group, "Shocked", "Lightning", -2, scales=True),
        *(
            effect(
                group,
                (DISMAY_CONDITION_NAME, order),
                ConditionModifierEffect,
                mental_regain,
                {"value": -percent},
                f"mental fatigue recovery {-percent} percent",
            )
            for order, percent in ((1, 25), (2, 50), (3, 100))
        ),
    ]


#: The share of a cast's surplus each result spreads on the first stage, and what each later
#: stage adds. The numbers are proposed.
_INFECTION = {CRITICAL_FAILURE: 40, FAILURE: 25, PARTIAL: 10}


def _soulfray_pools() -> list[DefaultSpec]:
    """A pool for each Soulfray stage, one consequence a result. None of them can kill."""
    group = "Soulfray stage pools"
    specs: list[DefaultSpec] = []
    for order in range(1, 6):
        pool = f"{PLACEHOLDER} Soulfray stage {order}"
        specs.append(
            RowSpec(
                group=group,
                label=f"{pool} (pool)",
                model=ConsequencePool,
                lookup={"name": pool},
                fields={"name": pool},
            )
        )
        for tier in (CRITICAL_FAILURE, FAILURE, PARTIAL, SUCCESS, CRITICAL):
            label = f"{pool}: {tier}"
            drawn = Relation("consequence", Consequence, {"label": label})
            specs += [
                RowSpec(
                    group=group,
                    label=f"{label} (consequence)",
                    model=Consequence,
                    lookup=drawn.lookup,
                    fields={"label": label},
                    relations=(outcome(tier),),
                ),
                pool_entry(group, pool, label),
            ]
            if tier in _INFECTION:
                percent = _INFECTION[tier] + 10 * (order - 1)
                specs.append(
                    RowSpec(
                        group=group,
                        label=f"{label} spreads {percent} percent of the surplus into threads",
                        model=ConsequenceEffect,
                        lookup={
                            "consequence__label": label,
                            "effect_type": EffectType.INFECT_FROM_SURPLUS,
                        },
                        fields={
                            "effect_type": EffectType.INFECT_FROM_SURPLUS,
                            "infection_target": InfectionTarget.THREADS,
                            "surplus_percent": percent,
                        },
                        relations=(drawn,),
                    )
                )
        specs.append(
            FillSpec(
                group=group,
                label=f"{SOULFRAY_SEED_TEMPLATE_NAME} stage {order} draws from {pool}",
                model=ConditionStage,
                lookup={"condition__name": SOULFRAY_SEED_TEMPLATE_NAME, "stage_order": order},
                column="consequence_pool",
                target=Relation("consequence_pool", ConsequencePool, {"name": pool}),
            )
        )
    return specs


#: The damage each deadly Soulfray stage deals a level 1 character each round. Proposed numbers.
_SOULFRAY_DAMAGE = {3: 5, 4: 10, 5: 20}


def _soulfray_damage() -> list[DefaultSpec]:
    return [
        effect(
            "Soulfray stage damage",
            (SOULFRAY_SEED_TEMPLATE_NAME, order),
            ConditionDamageOverTime,
            by_damage("Psychic"),
            {
                "base_damage": damage,
                "scales_with_severity": False,
                "scales_with_stacks": False,
                "scales_with_level": True,
            },
            f"{damage} Psychic damage each round at level 1, more at higher levels",
        )
        for order, damage in _SOULFRAY_DAMAGE.items()
    ]


def condition_rows(facts: Facts) -> list[DefaultSpec]:
    """The conditions, in the order a press makes them."""
    return [
        *_new_conditions(facts),
        *_compulsion(),
        *_healing(),
        *_place_conditions(),
        *_sights(),
        *_audere(),
        *_penalties(),
        *_soulfray_pools(),
        *_soulfray_damage(),
    ]
