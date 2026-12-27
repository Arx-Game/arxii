"""The placeholder techniques every Gift starts with: three on each Path (#5965).

An offense, a defense and a utility for each first-stage Path, the same on every Gift, so
fifteen effects make 240 techniques (owner rulings, 2026-12-26 and 2026-12-27). What differs
between Gifts is the damage type and the name. Staff write the names, the text and each
Gift's own variations over them.

The page that removes the old techniques (``world.seeds.starter_techniques``) waits until
every one of these rows is there.

Every row is found by what this list first called it, so a technique staff renamed is still
the listed one, and one they deleted stays deleted.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import models

from actions.constants import ActionTargetType
from actions.models import ActionTemplate, ConsequencePool
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.models.flows import FlowDefinition, FlowStepDefinition
from flows.models.triggers import TriggerDefinition
from world.areas.positioning.constants import TELEKINESIS_CAPABILITY_NAME
from world.checks.constants import EffectTarget, EffectType as ConsequenceEffectType, ModifierSize
from world.checks.models import CheckType, Consequence, ConsequenceEffect
from world.classes.models import Path
from world.conditions.constants import (
    Allegiance,
    BreakFreeMode,
    DurationType,
    TreatmentTargetKind,
)
from world.conditions.models import (
    CapabilityType,
    ConditionCheckModifier,
    ConditionDamageOverTime,
    ConditionTemplate,
    DamageType,
    TreatmentTemplate,
)
from world.magic.constants import TechniqueCategory, TechniqueFunction
from world.magic.models import EffectType, Gift, PathGiftGrant, Technique
from world.magic.models.techniques import (
    ConditionTargetKind,
    TechniqueAppliedCondition,
    TechniqueCapabilityGrant,
    TechniqueDamageProfile,
    TechniqueFunctionTag,
    TechniqueReach,
    TechniqueTreatment,
)
from world.magic.seeds_cast import TECHNIQUE_CAST_TEMPLATE_NAME
from world.magic.services.technique_effects import invalidate_technique_payload_caches
from world.seeds.default_rows.building import CRITICAL, SUCCESS, outcome, pool_entry
from world.seeds.default_rows.condition_building import (
    by_check,
    by_condition,
    by_damage,
    category,
    check_modifier,
    condition,
    effect,
    trigger_link,
)
from world.seeds.default_rows.condition_rows import DEFENSE, MELEE, RANGED, STACKING_RAGE
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.first_rows import (
    MANCY_GIFTS,
    NAMED_GIFT_SUBSTANCES,
    PATH_WIRING,
)
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    Copy,
    DefaultSpec,
    LinkSpec,
    Relation,
    RowSpec,
)
from world.vitals.constants import WOUND_BLEEDING_NAME

if TYPE_CHECKING:
    from core.identity_map import CacheGuard

TECHNIQUE_GROUP = "Starter techniques"

OFFENSE, DEFENSE_JOB, UTILITY = "Offense", "Defense", "Utility"

_PHYSICAL, _FORCE = "Physical", "Force"
#: The damage each Gift does, by its substance. Air has no ruling, so it takes Force.
DAMAGE_BY_SUBSTANCE: Mapping[str, str] = {
    "fire": "Fire",
    "ice": "Cold",
    "stone": _PHYSICAL,
    "blood": "Blood",
    "the dead": "Deathly",
    "shadow": "Shadow",
    "light": "Radiant",
    "flesh": _PHYSICAL,
    "lightning": "Lightning",
    "venom": "Poison",
    "reflection": "Psychic",
    "ink": _FORCE,
    "beasts": _PHYSICAL,
    "silk": _PHYSICAL,
    "water": "Water",
    "air": _FORCE,
}

HIDDEN = f"{PLACEHOLDER} hidden and hard to hit"
SHARP_SENSES = f"{PLACEHOLDER} sharpened senses"
WARD = f"{PLACEHOLDER} ward"
STRIKING_WARD = f"{PLACEHOLDER} ward that strikes back"
STRONGER_ATTACKS = f"{PLACEHOLDER} stronger attacks"
CHARM = f"{PLACEHOLDER} charm that hurts when it breaks"
CHARM_BREAKS = f"{PLACEHOLDER} the charm breaks and hurts"
MEND_KEY = "placeholder-technique-mend"
_BLEEDING = "Bleeding"

#: How much of a full ward comes back at the start of a round.
_WARD_REFILL_PERCENT = 25
_WARD_STRIKES_BACK = 3
#: A new character has 20 health and a blow does 10 to 15. Small damage is about a third of one.
_SMALL_DAMAGE = 5
_SMALL_DAMAGE_EACH_ROUND = 2

_HANDLERS = "world.magic.services.effect_handlers"
_WARD_SOAKS, _WARD_FILLS = "starter_ward_soaks", "starter_ward_fills"


def lingering_harm(damage: str) -> str:
    """The condition the Voice's offense leaves, one for each damage type: the row that does
    damage each round holds one type."""
    return f"{PLACEHOLDER} lingering {damage} harm"


# --- What one technique does: each builder makes one row that belongs to it. ---

_Lookup = Mapping[str, object]


def _forget_payload(
    part: models.Model, _credit: dict[str, object], _guard: CacheGuard
) -> list[models.Model]:
    """Drop what the technique keeps of its parts, which a new part's save does not."""
    invalidate_technique_payload_caches(part.technique)
    return []


@dataclass(frozen=True)
class _Made:
    """The technique a part belongs to."""

    label: str
    lookup: _Lookup
    damage: str

    def part(
        self,
        model: type,
        says: str,
        fields: _Lookup,
        *about: Relation,
        key: _Lookup | None = None,
    ) -> RowSpec:
        """A row of ``model`` on the technique, found by it, what it is ``about`` and ``key``."""
        lookup = {f"technique__{name}": value for name, value in self.lookup.items()}
        for row in about:
            lookup |= {f"{row.field}__{name}": value for name, value in row.lookup.items()}
        return RowSpec(
            group=TECHNIQUE_GROUP,
            label=f"{self.label}: {says}",
            model=model,
            lookup=lookup | dict(key or {}),
            fields={**(key or {}), **fields},
            relations=(Relation("technique", Technique, self.lookup), *about),
            after_create=_forget_payload,
        )


_Part = Callable[[_Made], RowSpec]


def _damage(size: ModifierSize, *, weapon: bool = False) -> _Part:
    return lambda made: made.part(
        TechniqueDamageProfile,
        f"{size.label} {made.damage} damage",
        {"damage_size": size, "uses_equipped_weapon": weapon},
        by_damage(made.damage),
    )


def _applies(  # noqa: PLR0913 - one condition and the numbers it lands with
    name: str,
    kind: ConditionTargetKind,
    *,
    size: ModifierSize | None,
    rounds: int | None = None,
    severity: int = 1,
    power: str = "1.00",
) -> _Part:
    fields = {
        "base_severity": severity,
        "severity_intensity_multiplier": Decimal(power),
        "base_duration_rounds": rounds,
        "modifier_size": size,
    }

    def build(made: _Made) -> RowSpec:
        applied = name.format(damage=made.damage)
        return made.part(
            TechniqueAppliedCondition,
            f"applies {applied}",
            fields,
            by_condition(applied),
            key={"target_kind": kind},
        )

    return build


def _mends(kind: ConditionTargetKind, share: str) -> _Part:
    return lambda made: made.part(
        TechniqueTreatment,
        f"mends a wound up to {share} of it",
        {"target_kind": kind, "mend_cap_fraction": Decimal(share)},
        Relation("treatment_template", TreatmentTemplate, {"key": MEND_KEY}),
    )


def _grants(capability: str, value: int, power: str) -> _Part:
    return lambda made: made.part(
        TechniqueCapabilityGrant,
        f"grants {capability}",
        {"base_value": value, "intensity_multiplier": Decimal(power)},
        Relation("capability", CapabilityType, {"name": capability}),
    )


@dataclass(frozen=True)
class StarterEffect:
    """One of the fifteen: what the technique with this job does on this Path."""

    path: str
    job: str
    effect_type: str
    #: Intensity, control and anima cost.
    numbers: tuple[int, int, int]
    functions: tuple[TechniqueFunction, ...]
    parts: tuple[_Part, ...]
    target: ActionTargetType = ActionTargetType.SELF
    reach: TechniqueReach = TechniqueReach.ANY


STEEL, WHISPERS, VOICE, TOMES, CHOSEN = (path for path, _, _ in PATH_WIRING)
_ARENA = {path: arena for path, arena, _ in PATH_WIRING}
_FAVORS = {OFFENSE: "sword", DEFENSE_JOB: "shield", UTILITY: "crown"}
_SELF, _ALLY, _ENEMY = (
    ConditionTargetKind.SELF,
    ConditionTargetKind.ALLY,
    ConditionTargetKind.ENEMY,
)
_Fn, _Size, _Target = TechniqueFunction, ModifierSize, ActionTargetType
_WEAPON, _BUFF, _WARDING, _BLAST = (
    "Weapon Enhancement",
    "Buff",
    "Force Field",
    "Ranged Attack",
)

#: The fifteen effects (owner, 2026-12-27). Every number is a starting value to tune.
STARTER_EFFECTS: tuple[StarterEffect, ...] = (
    StarterEffect(
        STEEL,
        OFFENSE,
        _WEAPON,
        (6, 4, 10),
        (_Fn.STRIKE,),
        (_damage(_Size.LARGE, weapon=True),),
        _Target.SINGLE,
        TechniqueReach.SAME,
    ),
    StarterEffect(
        STEEL,
        DEFENSE_JOB,
        _BUFF,
        (4, 6, 5),
        (_Fn.DEFENSE_BUFF,),
        (_applies(STACKING_RAGE, _SELF, size=_Size.LARGE),),
    ),
    StarterEffect(STEEL, UTILITY, _BUFF, (4, 6, 10), (_Fn.MEND,), (_mends(_SELF, "0.50"),)),
    StarterEffect(
        WHISPERS,
        OFFENSE,
        _WEAPON,
        (5, 5, 10),
        (_Fn.STRIKE,),
        (
            _damage(_Size.MODERATE, weapon=True),
            _applies(_BLEEDING, _ENEMY, size=_Size.MODERATE, rounds=2, power="0.50"),
        ),
        _Target.SINGLE,
        TechniqueReach.SAME,
    ),
    StarterEffect(
        WHISPERS,
        DEFENSE_JOB,
        "Defense",
        (4, 6, 10),
        (_Fn.CONCEALMENT, _Fn.DEFENSE_BUFF),
        (_applies(HIDDEN, _SELF, size=_Size.LARGE, rounds=2),),
    ),
    StarterEffect(
        WHISPERS,
        UTILITY,
        _BUFF,
        (4, 6, 10),
        (_Fn.PERCEPTION,),
        (_applies(SHARP_SENSES, _SELF, size=_Size.LARGE, rounds=3),),
    ),
    StarterEffect(
        VOICE,
        OFFENSE,
        "Debuff",
        (5, 5, 10),
        (_Fn.WEAKEN,),
        (
            _applies(
                lingering_harm("{damage}"), _ENEMY, size=_Size.MODERATE, rounds=3, power="0.50"
            ),
        ),
        _Target.SINGLE,
    ),
    StarterEffect(
        VOICE,
        DEFENSE_JOB,
        _WARDING,
        (4, 6, 5),
        (_Fn.BARRIER,),
        (_applies(WARD, _SELF, size=None),),
    ),
    StarterEffect(
        VOICE,
        UTILITY,
        "Compulsion",
        (5, 5, 10),
        (_Fn.CHARM,),
        (_applies(CHARM, _ENEMY, size=None, rounds=3, severity=2, power="0.50"),),
        _Target.SINGLE,
    ),
    StarterEffect(
        TOMES, OFFENSE, _BLAST, (6, 4, 10), (_Fn.STRIKE,), (_damage(_Size.LARGE),), _Target.SINGLE
    ),
    StarterEffect(
        TOMES,
        DEFENSE_JOB,
        _WARDING,
        (4, 6, 5),
        (_Fn.BARRIER,),
        (_applies(WARD, _SELF, size=None),),
    ),
    StarterEffect(
        TOMES,
        UTILITY,
        "Telekinesis",
        (4, 6, 5),
        (_Fn.MOBILITY,),
        (_grants(TELEKINESIS_CAPABILITY_NAME, 5, "1.00"),),
    ),
    StarterEffect(
        CHOSEN,
        OFFENSE,
        _BLAST,
        (5, 5, 10),
        (_Fn.STRIKE, _Fn.MEND),
        (_damage(_Size.MODERATE), _mends(_SELF, "0.25")),
        _Target.AREA,
        TechniqueReach.SAME,
    ),
    StarterEffect(
        CHOSEN,
        DEFENSE_JOB,
        _WARDING,
        (4, 6, 5),
        (_Fn.BARRIER,),
        (_applies(STRIKING_WARD, _ALLY, size=None),),
        _Target.SINGLE,
    ),
    StarterEffect(
        CHOSEN,
        UTILITY,
        _BUFF,
        (4, 6, 10),
        (_Fn.MEND, _Fn.DAMAGE_BUFF_ALLY),
        (
            _mends(_ALLY, "0.50"),
            _applies(STRONGER_ATTACKS, _ALLY, size=_Size.MODERATE, rounds=2),
        ),
        _Target.SINGLE,
    ),
)

#: What a missing effect type is made as. One staff wrote is used as it is.
_EFFECT_TYPES: Mapping[str, tuple[TechniqueCategory, int | None]] = {
    _WEAPON: (TechniqueCategory.ATTACK, 10),
    _BLAST: (TechniqueCategory.ATTACK, 10),
    "Defense": (TechniqueCategory.DEFENSE, 10),
    _WARDING: (TechniqueCategory.DEFENSE, None),
    _BUFF: (TechniqueCategory.BUFF, None),
    "Debuff": (TechniqueCategory.DEBUFF, None),
    "Compulsion": (TechniqueCategory.DEBUFF, None),
    "Telekinesis": (TechniqueCategory.UTILITY, None),
}


def technique_name(effect: StarterEffect, gift: str) -> str:
    """What the owner asked a placeholder technique to be called."""
    return f"{PLACEHOLDER} {effect.path} {effect.job} {gift} Technique"


def technique_lookup(effect: StarterEffect, gift: str, substance: str) -> dict[str, object]:
    """The natural key a starter technique is found under, whatever staff call it since."""
    return {"gift__substance__name": substance, "name": technique_name(effect, gift)}


#: Every Gift with the substance it is found by, under the name this list first gave it.
STARTER_GIFTS: tuple[tuple[str, str], ...] = (*NAMED_GIFT_SUBSTANCES, *MANCY_GIFTS)


def _technique_rows(
    effect: StarterEffect, gift: str, substance: str, called: str
) -> list[DefaultSpec]:
    """One technique, its parts and its place on its Path's list. ``called`` is the Gift's
    name in the database, which the technique shows."""
    lookup = technique_lookup(effect, gift, substance)
    name = technique_name(effect, called)
    made = _Made(name, lookup, DAMAGE_BY_SUBSTANCE[substance])
    by_gift = Relation("gift", Gift, {"substance__name": substance})
    grant = {"path__name": effect.path, "gift__substance__name": substance}
    intensity, control, anima = effect.numbers
    return [
        RowSpec(
            group=TECHNIQUE_GROUP,
            label=name,
            model=Technique,
            lookup=lookup,
            fields={
                "name": name,
                "description": f"{PLACEHOLDER} {effect.job.lower()} for the {effect.path}",
                "level": 1,
                "intensity": intensity,
                "control": control,
                "anima_cost": anima,
                "action_category": _ARENA[effect.path],
                "archetype_alignment": _FAVORS[effect.job],
                "target_type": effect.target,
                "reach": effect.reach,
            },
            relations=(
                by_gift,
                Relation("effect_type", EffectType, {"name": effect.effect_type}),
                Relation("action_template", ActionTemplate, {"name": TECHNIQUE_CAST_TEMPLATE_NAME}),
            ),
        ),
        *(part(made) for part in effect.parts),
        *(
            made.part(TechniqueFunctionTag, function.label, {}, key={"function": function})
            for function in effect.functions
        ),
        LinkSpec(
            group=TECHNIQUE_GROUP,
            label=f"{name}: on the {effect.path} list",
            model=PathGiftGrant,
            lookup=grant,
            target=Relation("starter_techniques", Technique, lookup),
        ),
    ]


def _grant_rows() -> list[DefaultSpec]:
    return [
        RowSpec(
            group=TECHNIQUE_GROUP,
            label=f"{path} may take {gift}",
            model=PathGiftGrant,
            lookup={"path__name": path, "gift__substance__name": substance},
            relations=(
                Relation("path", Path, {"name": path}),
                Relation("gift", Gift, {"substance__name": substance}),
            ),
        )
        for gift, substance in STARTER_GIFTS
        for path in _ARENA
    ]


def _ward_flow(
    name: str, event: EventName, handler: str, says: str, **more: object
) -> list[DefaultSpec]:
    """A flow of one step that calls ``handler`` on the ward's bearer, and its trigger."""
    flow = Relation("flow", FlowDefinition, {"name": name})
    call = f"{_HANDLERS}.{handler}"
    return [
        RowSpec(
            group=TECHNIQUE_GROUP,
            label=f"{name} (flow)",
            model=FlowDefinition,
            lookup={"name": name},
            fields={"name": name},
        ),
        RowSpec(
            group=TECHNIQUE_GROUP,
            label=f"{name}: {says}",
            model=FlowStepDefinition,
            lookup={"flow__name": name, "variable_name": call},
            fields={
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "variable_name": call,
                "parameters": {"payload": "@payload", **more},
            },
            relations=(flow,),
        ),
        RowSpec(
            group=TECHNIQUE_GROUP,
            label=f"{name} (trigger)",
            model=TriggerDefinition,
            lookup={"name": name},
            fields={
                "name": name,
                "event_name": event,
                "base_filter_condition": {"path": "target", "op": "==", "value": "self"},
                # A blow is dodged or turned aside before a ward soaks what is left of it.
                "priority": 10,
            },
            relations=(Relation("flow_definition", FlowDefinition, {"name": name}),),
        ),
    ]


def _ward(name: str, **settings: object) -> list[DefaultSpec]:
    return [
        condition(
            TECHNIQUE_GROUP,
            name,
            "Reactive",
            lasts=DurationType.UNTIL_END_OF_COMBAT,
            rounds=1,
            is_negative=False,
            reactive_anima_cost=1,
            barrier_refill_percent=_WARD_REFILL_PERCENT,
            **settings,
        ),
        trigger_link(TECHNIQUE_GROUP, name, _WARD_SOAKS),
        trigger_link(TECHNIQUE_GROUP, name, _WARD_FILLS),
    ]


def _charm() -> list[DefaultSpec]:
    """A charm that hurts its bearer when somebody's blow breaks it, never as it is laid."""
    pool = Relation("settle_consequence_pool", ConsequencePool, {"name": CHARM_BREAKS})
    specs: list[DefaultSpec] = [
        RowSpec(
            group=TECHNIQUE_GROUP,
            label=f"{CHARM_BREAKS} (pool)",
            model=ConsequencePool,
            lookup=pool.lookup,
            fields={"name": CHARM_BREAKS},
        ),
        condition(
            TECHNIQUE_GROUP,
            CHARM,
            "Charm",
            rounds=3,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            relations=(by_check(("Persuasion", "Social"), "allegiance_break_check_type"), pool),
        ),
    ]
    for tier in (SUCCESS, CRITICAL):
        label = f"{CHARM_BREAKS}: {tier}"
        drawn = Relation("consequence", Consequence, {"label": label})
        specs += [
            RowSpec(
                group=TECHNIQUE_GROUP,
                label=f"{label} (consequence)",
                model=Consequence,
                lookup=drawn.lookup,
                fields={"label": label},
                relations=(outcome(tier),),
            ),
            pool_entry(TECHNIQUE_GROUP, CHARM_BREAKS, label),
            RowSpec(
                group=TECHNIQUE_GROUP,
                label=f"{label} does {_SMALL_DAMAGE} Psychic damage",
                model=ConsequenceEffect,
                lookup={
                    "consequence__label": label,
                    "effect_type": ConsequenceEffectType.DEAL_DAMAGE,
                },
                fields={
                    "effect_type": ConsequenceEffectType.DEAL_DAMAGE,
                    "target": EffectTarget.TARGET,
                    "damage_amount": _SMALL_DAMAGE,
                },
                relations=(drawn, by_damage("Psychic")),
            ),
        ]
    return specs


def _named_check(name: str) -> Relation:
    """A check the code finds by its name alone."""
    return Relation("check_type", CheckType, {"name": name})


def _conditions() -> list[DefaultSpec]:
    group = TECHNIQUE_GROUP
    specs: list[DefaultSpec] = [
        category(group, "Concealed", conceals_from_perception=True),
        category(group, "Reactive"),
        category(group, "Charm", alters_behavior=True),
        condition(group, HIDDEN, "Concealed", rounds=2, is_negative=False),
        check_modifier(group, HIDDEN, DEFENSE, 2),
        condition(group, SHARP_SENSES, "Buff", rounds=3, is_negative=False),
        *(_sense_bonus(sense) for sense in ("Perception", "Search")),
        condition(group, STRONGER_ATTACKS, "Buff", rounds=2, is_negative=False),
        *(check_modifier(group, STRONGER_ATTACKS, attack, 2) for attack in (MELEE, RANGED)),
        *_ward_flow(
            _WARD_SOAKS, EventName.DAMAGE_PRE_APPLY, "absorb_pool", "the ward soaks a blow"
        ),
        *_ward_flow(
            _WARD_FILLS,
            EventName.CONDITION_APPLIED,
            "init_absorb_buffer",
            "a new ward is as full as its caster's level makes it",
            buffer=0,
        ),
        *_ward(WARD),
        *_ward(STRIKING_WARD, retaliation_damage=_WARD_STRIKES_BACK),
        *_charm(),
    ]
    for damage in sorted(set(DAMAGE_BY_SUBSTANCE.values())):
        harm = lingering_harm(damage)
        specs += [
            condition(group, harm, "Debuff", rounds=3, max_stacks=3),
            effect(
                group,
                harm,
                ConditionDamageOverTime,
                by_damage(damage),
                {
                    "base_damage": _SMALL_DAMAGE_EACH_ROUND,
                    "scales_with_severity": False,
                    "scales_with_stacks": False,
                },
                f"{_SMALL_DAMAGE_EACH_ROUND} {damage} damage each round",
            ),
            *(check_modifier(group, harm, check, -1) for check in (MELEE, DEFENSE)),
        ]
    return specs


def _sense_bonus(sense: str) -> RowSpec:
    return effect(
        TECHNIQUE_GROUP,
        SHARP_SENSES,
        ConditionCheckModifier,
        _named_check(sense),
        {"modifier_value": 2},
        f"{sense} +2",
    )


def _shared_rows() -> list[DefaultSpec]:
    """The rows the techniques point at that a database may lack."""
    group = TECHNIQUE_GROUP
    return [
        *(
            RowSpec(
                group=group,
                label=f"{name} (effect type)",
                model=EffectType,
                lookup={"name": name},
                fields={
                    "name": name,
                    "category": kind,
                    "base_power": power,
                    "has_power_scaling": power is not None,
                },
            )
            for name, (kind, power) in _EFFECT_TYPES.items()
        ),
        RowSpec(
            group=group,
            label=f"{_FORCE} (damage type)",
            model=DamageType,
            lookup={"name": _FORCE},
            fields={"name": _FORCE},
            copies=Copy(DamageType, {"name": _PHYSICAL}, ("wound_pool", "death_pool")),
        ),
        RowSpec(
            group=group,
            label=f"{TELEKINESIS_CAPABILITY_NAME} (capability)",
            model=CapabilityType,
            lookup={"name": TELEKINESIS_CAPABILITY_NAME},
            fields={"name": TELEKINESIS_CAPABILITY_NAME},
        ),
        # A heal a technique casts takes its amount from its level. The mend column only says
        # that this treatment mends, and first aid by hand with it is worth one point.
        RowSpec(
            group=group,
            label=f"{PLACEHOLDER} mending a wound (treatment)",
            model=TreatmentTemplate,
            lookup={"key": MEND_KEY},
            fields={
                "key": MEND_KEY,
                "name": f"{PLACEHOLDER} mending a wound",
                "target_kind": TreatmentTargetKind.PRIMARY,
                "scene_required": False,
                "once_per_scene_per_helper": False,
                "once_per_wound_per_helper": True,
                "mend_on_crit": 1,
                "mend_on_success": 1,
                "mend_on_partial": 1,
            },
            relations=(
                Relation("target_condition", ConditionTemplate, {"name": WOUND_BLEEDING_NAME}),
                _named_check("Medicine"),
            ),
        ),
    ]


def starter_technique_rows(facts: Facts) -> list[DefaultSpec]:
    """Every row, in the order a press makes them. A technique shows what the database calls
    its Gift; a Gift it lacks takes the name ``first_rows.mancy_gifts`` makes it with."""
    return [
        *_shared_rows(),
        *_conditions(),
        *_grant_rows(),
        *(
            row
            for gift, substance in STARTER_GIFTS
            for called in (facts.gift_names.get(substance, gift),)
            for effect in STARTER_EFFECTS
            for row in _technique_rows(effect, gift, substance, called)
        ),
    ]
