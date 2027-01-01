"""Rows the code finds by an exact name, and the settings that name a row (#5640)."""

from __future__ import annotations

from collections.abc import Mapping

from evennia_extensions.models import RoomSizeTier
from evennia_extensions.seeds import DEFAULT_ROOM_SIZE_NAME, ROOM_SIZE_TIERS
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.models.flows import FlowDefinition, FlowStepDefinition
from flows.models.triggers import TriggerDefinition
from world.areas.positioning.constants import AERIAL_PROPERTY_NAME
from world.battles.constants import BattleOutcome
from world.battles.models import BattleOutcomeMapping
from world.checks.models import CheckCategory, CheckType, CheckTypeSpecialization
from world.combat.constants import (
    UNARMED_STRIKE_CHECK_TYPE_NAME,
    EncounterOutcome,
    RiskLevel,
)
from world.combat.defend_content import (
    SHIELDED_CONDITION_NAME,
    SHIELDED_FILTER,
    SHIELDED_FLOW_NAME,
    SHIELDED_TRIGGER_NAME,
)
from world.combat.models import EncounterOutcomeMapping
from world.companions.content import BIND_ATTEMPT_CHECK_NAME
from world.companions.defeat_content import SAVAGED_CONDITION_NAME, SAVAGED_IC_HOURS
from world.companions.mount_content import MOUNTED_CONDITION_NAME, UNHORSED_CONDITION_NAME
from world.conditions.constants import DurationType
from world.items.constants import (
    ARMOR_SOAK_TARGET_NAME,
    FASHION_PRESENTATION_CHECK_TYPE_NAME,
    FASHION_PRESENTATION_MODIFIER_TARGET_NAME,
    FASHION_REVIEW_CHECK_TYPE_NAME,
    GearArchetype,
)
from world.items.models import WeaponClass
from world.magic.services.technique_training import TECHNIQUE_TRAINING_CHECK_TYPE_NAME
from world.mechanics.constants import (
    BOTCH_IMMUNITY_CATEGORY_NAME,
    CHECK_CATEGORY_NAME,
    CONDITION_FADE_PERCENT_CATEGORY_NAME,
    STAT_CATEGORY_NAME,
)
from world.mechanics.models import ModifierCategory, ModifierTarget, Property, PropertyCategory
from world.room_features.constants import (
    RoomFeatureInstallMechanism,
    RoomFeatureOwnerType,
    RoomFeatureServiceStrategy,
)
from world.room_features.models import RoomFeatureKind, RoomFeatureKindOwnerType
from world.room_features.seeds import SANCTUM_KIND_NAME, SANCTUM_MAX_LEVEL
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    SUCCESS,
    check_category,
    check_trait,
    check_type,
    outcome,
    skill_row,
)
from world.seeds.default_rows.condition_building import category, condition, named_by, trigger_link
from world.seeds.default_rows.specs import DefaultSpec, Relation, RowSpec
from world.skills.models import Skill, Specialization
from world.traits.models import TraitCategory
from world.vitals.constants import OPENS_DREAMSIDE_PROPERTY_NAME
from world.vitals.models import VitalsConsequenceConfig

COMBAT = "Combat"
#: The group of the properties the code reads off a condition. Production has it under a
#: leftover name, which ``corrections`` changes.
CONDITION_EFFECT = "Condition Effect"
LEFTOVER_CONDITION_EFFECT = "PropertyCategory0"
#: The category of the conditions a character may break free of. The game lets her fight off a
#: condition only in a category that is self-shakeable or that changes how she behaves.
STRUGGLE = "Struggle"
#: Puts off a death until the fight ends.
DEATH_DEFERRED = "death_deferred"


def _combat_skills() -> list[DefaultSpec]:
    """A skill for each way to strike, and the checks that roll them."""
    group = "Combat skills"
    ranged, thrown, unarmed = "Ranged Combat", "Thrown Combat", "Unarmed Combat"
    return [
        *(
            skill_row(group, name, TraitCategory.COMBAT, styleable=False)
            for name in (ranged, thrown, unarmed)
        ),
        *(
            check_trait(group, {"name": check, "category__name": COMBAT}, skill, Skill)
            for check, skill in (("Ranged Attack", ranged), ("Thrown Attack", thrown))
        ),
        *check_type(
            group, UNARMED_STRIKE_CHECK_TYPE_NAME, COMBAT, {"strength": "1.00"}, skill=unarmed
        ),
    ]


def modifier_category(group: str, name: str) -> RowSpec:
    """A category modifier targets are filed under."""
    return RowSpec(
        group=group,
        label=f"{name} (modifier category)",
        model=ModifierCategory,
        lookup={"name": name},
        fields={"name": name},
    )


def modifier_target(
    group: str, name: str, category_name: str, *relations: Relation, lookup: Mapping | None = None
) -> RowSpec:
    """A modifier target, found by its name in its category unless ``lookup`` says how."""
    return RowSpec(
        group=group,
        label=f"{name}, in {category_name} (modifier target)",
        model=ModifierTarget,
        lookup=lookup or {"name": name, "category__name": category_name},
        fields={"name": name},
        relations=(Relation("category", ModifierCategory, {"name": category_name}), *relations),
    )


def _named_checks() -> list[DefaultSpec]:
    group = "Named checks"
    fashion = {"name": FASHION_PRESENTATION_CHECK_TYPE_NAME, "category__name": "Social"}
    binding = "Companion Binding"
    return [
        *check_type(group, FASHION_PRESENTATION_CHECK_TYPE_NAME, "Social", {"presence": "1.00"}),
        *check_type(
            group, FASHION_REVIEW_CHECK_TYPE_NAME, "Social", {"charm": "1.00"}, skill="Persuasion"
        ),
        RowSpec(
            group=group,
            label=f"{FASHION_REVIEW_CHECK_TYPE_NAME}: Propaganda",
            model=CheckTypeSpecialization,
            lookup={
                "check_type__name": FASHION_REVIEW_CHECK_TYPE_NAME,
                "specialization__name": "Propaganda",
            },
            relations=(
                Relation(
                    "check_type",
                    CheckType,
                    {"name": FASHION_REVIEW_CHECK_TYPE_NAME, "category__name": "Social"},
                ),
                Relation(
                    "specialization",
                    Specialization,
                    {"name": "Propaganda", "parent_skill__name": "Persuasion"},
                ),
            ),
        ),
        modifier_target(
            group,
            FASHION_PRESENTATION_MODIFIER_TARGET_NAME,
            CHECK_CATEGORY_NAME,
            Relation("target_check_type", CheckType, fashion),
        ),
        check_category(group, binding),
        *check_type(group, BIND_ATTEMPT_CHECK_NAME, binding, {"presence": "1.00"}),
        *check_type(group, TECHNIQUE_TRAINING_CHECK_TYPE_NAME, "Magic", {"intellect": "1.00"}),
    ]


def _named_conditions() -> list[DefaultSpec]:
    group = "Named conditions"
    mount, companion, defensive = "Mount State", "Companion Injury", "Defensive"
    flow = Relation("flow", FlowDefinition, {"name": SHIELDED_FLOW_NAME})
    return [
        category(group, mount, display_order=50),
        condition(
            group,
            MOUNTED_CONDITION_NAME,
            mount,
            lasts=DurationType.PERMANENT,
            rounds=0,
            is_negative=False,
            can_be_dispelled=False,
        ),
        condition(group, UNHORSED_CONDITION_NAME, mount, rounds=1, is_negative=False),
        category(group, companion, display_order=55),
        condition(
            group,
            SAVAGED_CONDITION_NAME,
            companion,
            lasts=DurationType.INGAME_TIME,
            rounds=SAVAGED_IC_HOURS,
        ),
        category(group, defensive, display_order=10),
        RowSpec(
            group=group,
            label=f"{SHIELDED_FLOW_NAME} (flow)",
            model=FlowDefinition,
            lookup=flow.lookup,
            fields=flow.lookup,
        ),
        RowSpec(
            group=group,
            label=f"{SHIELDED_FLOW_NAME}: halves the damage",
            model=FlowStepDefinition,
            lookup={"flow__name": SHIELDED_FLOW_NAME, "action": FlowActionChoices.MODIFY_PAYLOAD},
            fields={
                "action": FlowActionChoices.MODIFY_PAYLOAD,
                "parameters": {"field": "amount", "op": "multiply", "value": 0.5},
            },
            relations=(flow,),
        ),
        RowSpec(
            group=group,
            label=f"{SHIELDED_TRIGGER_NAME} (trigger)",
            model=TriggerDefinition,
            lookup={"name": SHIELDED_TRIGGER_NAME},
            fields={
                "name": SHIELDED_TRIGGER_NAME,
                "event_name": EventName.DAMAGE_PRE_APPLY,
                "base_filter_condition": SHIELDED_FILTER,
            },
            relations=(Relation("flow_definition", FlowDefinition, flow.lookup),),
        ),
        condition(group, SHIELDED_CONDITION_NAME, defensive, rounds=1, is_negative=False),
        trigger_link(group, SHIELDED_CONDITION_NAME, SHIELDED_TRIGGER_NAME),
        *(
            named_by(group, VitalsConsequenceConfig, "Vitals settings", column, name)
            for column, name in (
                ("bleed_out_condition", "Bleeding Out"),
                ("plummeting_condition", "Plummeting"),
                ("surrounded_condition", "Surrounded"),
            )
        ),
    ]


def _rooms() -> list[DefaultSpec]:
    group = "Sanctum and room size"
    sanctum = Relation("feature_kind", RoomFeatureKind, {"name": SANCTUM_KIND_NAME})
    return [
        RowSpec(
            group=group,
            label=f"{SANCTUM_KIND_NAME} (room feature)",
            model=RoomFeatureKind,
            lookup=sanctum.lookup,
            or_lookup={"service_strategy": RoomFeatureServiceStrategy.SANCTUM},
            fields={
                "name": SANCTUM_KIND_NAME,
                "service_strategy": RoomFeatureServiceStrategy.SANCTUM,
                "max_level": SANCTUM_MAX_LEVEL,
                "install_mechanism": RoomFeatureInstallMechanism.RITUAL,
            },
        ),
        *(
            RowSpec(
                group=group,
                label=f"{SANCTUM_KIND_NAME}: {owner.label}",
                model=RoomFeatureKindOwnerType,
                lookup={"feature_kind__name": SANCTUM_KIND_NAME, "owner_type": owner},
                fields={"owner_type": owner},
                relations=(sanctum,),
            )
            for owner in (RoomFeatureOwnerType.PERSONA, RoomFeatureOwnerType.ORGANIZATION_COVENANT)
        ),
        *(
            RowSpec(
                group=group,
                label=f"{name} (room size)",
                model=RoomSizeTier,
                lookup={"name": name},
                fields={"name": name, "units": units},
            )
            for name, units in ROOM_SIZE_TIERS
            if name == DEFAULT_ROOM_SIZE_NAME
        ),
    ]


_CATEGORIES = "Properties and categories"
_TRAVEL = "travel"


def modifier_categories() -> list[DefaultSpec]:
    """These come first of all: saving a new skill makes the ``stat`` category by itself, and
    a press that made it there could not make it again here."""
    names = (
        STAT_CATEGORY_NAME,
        CHECK_CATEGORY_NAME,
        BOTCH_IMMUNITY_CATEGORY_NAME,
        CONDITION_FADE_PERCENT_CATEGORY_NAME,
        _TRAVEL,
    )
    return [modifier_category(_CATEGORIES, name) for name in names]


def _properties_and_targets() -> list[DefaultSpec]:
    group = _CATEGORIES
    faith, movement = "Faith", "movement"
    stealth = {"name": "Stealth", "category__name": "Physical"}
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{CONDITION_EFFECT} (property category)",
            model=PropertyCategory,
            lookup={"name": CONDITION_EFFECT},
            fields={"name": CONDITION_EFFECT},
            or_lookup={"name": LEFTOVER_CONDITION_EFFECT},
        ),
        RowSpec(
            group=group,
            label=f"{movement} (property category)",
            model=PropertyCategory,
            lookup={"name": movement},
            fields={"name": movement},
        ),
    ]
    specs += [
        RowSpec(
            group=group,
            label=f"{name} (property)",
            model=Property,
            lookup={"name": name},
            fields={"name": name},
            relations=(Relation("category", PropertyCategory, {"name": kind}),),
        )
        for name, kind in (
            (DEATH_DEFERRED, CONDITION_EFFECT),
            (OPENS_DREAMSIDE_PROPERTY_NAME, CONDITION_EFFECT),
            (AERIAL_PROPERTY_NAME, movement),
        )
    ]
    return [
        *specs,
        modifier_target(group, "travel_speed", _TRAVEL),
        modifier_target(group, ARMOR_SOAK_TARGET_NAME, STAT_CATEGORY_NAME),
        modifier_target(
            group,
            "stealth",
            CHECK_CATEGORY_NAME,
            Relation("target_check_type", CheckType, stealth),
        ),
        category(group, STRUGGLE, self_shakeable=True),
        check_category(group, faith),
        modifier_target(
            group,
            "faith",
            BOTCH_IMMUNITY_CATEGORY_NAME,
            Relation("target_check_category", CheckCategory, {"name": faith}),
        ),
    ]


#: The result a fight gives the mission or story it belongs to. The two worst dangers raise a
#: win and deepen a loss.
_DEADLY = (RiskLevel.EXTREME, RiskLevel.LETHAL)
_FIGHTS = {
    EncounterOutcome.VICTORY: (SUCCESS, CRITICAL),
    EncounterOutcome.DEFEAT: (FAILURE, CRITICAL_FAILURE),
    EncounterOutcome.FLED: (FAILURE, FAILURE),
    EncounterOutcome.ABANDONED: (FAILURE, FAILURE),
}
#: A battle's result names the side that won, and one table serves every battle, so these
#: take the player characters to be the attackers.
_BATTLES = {
    BattleOutcome.ATTACKER_DECISIVE: CRITICAL,
    BattleOutcome.ATTACKER_MARGINAL: SUCCESS,
    BattleOutcome.DEFENDER_MARGINAL: FAILURE,
    BattleOutcome.DEFENDER_DECISIVE: CRITICAL_FAILURE,
}


def _fight_results() -> list[DefaultSpec]:
    group = "Fight results"
    specs: list[DefaultSpec] = []
    for result, (usual, deadly) in _FIGHTS.items():
        for risk in RiskLevel:
            tier = deadly if risk in _DEADLY else usual
            specs.append(
                RowSpec(
                    group=group,
                    label=f"{result.label} at {risk.label} risk: {tier}",
                    model=EncounterOutcomeMapping,
                    lookup={"outcome": result, "risk_level": risk},
                    fields={"outcome": result, "risk_level": risk},
                    relations=(outcome(tier, "check_outcome"),),
                )
            )
    specs += [
        RowSpec(
            group=group,
            label=f"Battle, {result.value.replace('_', ' ')}: {tier}",
            model=BattleOutcomeMapping,
            lookup={"outcome": result},
            fields={"outcome": result},
            relations=(outcome(tier, "check_outcome"),),
        )
        for result, tier in _BATTLES.items()
    ]
    return specs


#: The first three are the repo's seeds. The other five are proposed: name, strength's share
#: in tenths, gear kind, damage.
_WEAPON_CLASSES = (
    ("Balanced blade", 5, "", 5),
    ("Heavy blade", 7, "", 7),
    ("Hunting bow", 5, "", 4),
    ("Light blade", 3, GearArchetype.MELEE_ONE_HAND, 4),
    ("Great weapon", 9, GearArchetype.MELEE_TWO_HAND, 9),
    ("Polearm", 6, GearArchetype.MELEE_TWO_HAND, 7),
    ("Crossbow", 0, GearArchetype.RANGED, 6),
    ("Throwing blade", 4, GearArchetype.THROWN, 4),
)


def _weapon_classes() -> list[DefaultSpec]:
    return [
        RowSpec(
            group="Weapon classes",
            label=f"{name}: strength {strength} tenths, damage {damage}",
            model=WeaponClass,
            lookup={"name": name},
            fields={
                "name": name,
                "strength_tenths": strength,
                "gear_archetype": gear,
                "default_damage": damage,
            },
        )
        for name, strength, gear, damage in _WEAPON_CLASSES
    ]


def named_rows() -> list[DefaultSpec]:
    """These come before ``condition_rows``, which uses the properties."""
    return [
        *_combat_skills(),
        *_named_checks(),
        *_properties_and_targets(),
        *_named_conditions(),
        *_rooms(),
        *_fight_results(),
        *_weapon_classes(),
    ]
