"""Rows a part of play waits on: taunt, worship, looking, languages, level 2, styles (#5640),
and the NPC who teaches the first anima ritual (#5603)."""

from __future__ import annotations

from actions.constants import EnhancementSourceType, Pipeline
from actions.models import (
    ActionEnhancement,
    ActionTemplate,
    ConsequencePool,
)
from actions.models.effect_configs import RemoveConditionOnCheckConfig
from world.checks.constants import EffectTarget, EffectType
from world.checks.models import CheckType, Consequence, ConsequenceEffect
from world.classes.models import CharacterClass
from world.combat.models import SocialManeuverConfig
from world.combat.social_combat_content import INSPIRED_SEED_TEMPLATE_NAME
from world.conditions.berserk_content import BERSERK_SEED_TEMPLATE_NAME
from world.conditions.constants import BreakFreeMode
from world.consent.constants import ConsentMode
from world.consent.models import SocialConsentCategory
from world.covenants.constants import DefenseStyle
from world.covenants.models import CombatStyle, CombatStyleGear
from world.forms.models import LookOutcomeAward
from world.items.constants import GearArchetype
from world.npc_services.constants import OfferKind
from world.npc_services.models import AnimaRitualOfferDetails, NPCRole, NPCServiceOffer
from world.progression.models import ClassLevelUnlock, ClassXPCost, XPCostChart, XPCostEntry
from world.progression.models.unlocks import LegendRequirement
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    PARTIAL,
    SUCCESS,
    outcome,
    pool_entry,
    settings_row,
    skill_row,
    tier_awards,
)
from world.seeds.default_rows.condition_building import (
    by_condition,
    check_modifier,
    condition,
)
from world.seeds.default_rows.facts import SECOND_LEVEL, Facts
from world.seeds.default_rows.named_rows import STRUGGLE, modifier_category, modifier_target
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    DefaultSpec,
    FillSpec,
    Relation,
    RowSpec,
)
from world.seeds.social_actions import POOL_CONSEQUENCES, POOL_PREFIX
from world.seeds.worship_content import CEREMONY_CHECK_TYPE, FAVOR_AWARD_DEFAULTS
from world.skills.models import Skill
from world.traits.models import Trait, TraitCategory, TraitType
from world.worship.models import DevotionConfig, FavorOutcomeAward

SOCIAL = "Social"
#: The two conditions a social attack leaves.
TAUNTED = f"{PLACEHOLDER} taunted"
INTIMIDATED = f"{PLACEHOLDER} intimidated"


def _social_check(name: str, column: str = "check_type") -> Relation:
    return Relation(column, CheckType, {"name": name, "category__name": SOCIAL})


def _consent_group(  # noqa: PLR0913 - one consent group's settings
    group: str,
    key: str,
    name: str,
    order: int,
    mode: ConsentMode,
    *,
    asks: bool = False,
    parent: str = "",
) -> RowSpec:
    above = (Relation("parent", SocialConsentCategory, {"key": parent}),) if parent else ()
    return RowSpec(
        group=group,
        label=f"{name} (consent group)",
        model=SocialConsentCategory,
        lookup={"key": key},
        fields={
            "key": key,
            "name": name,
            "display_order": order,
            "default_mode": mode,
            "asks_before_acting": asks,
        },
        relations=above,
    )


def _taunt() -> list[DefaultSpec]:
    group = "Taunt"
    pool = {"name": f"{POOL_PREFIX}: Taunt"}
    by_pool = Relation("consequence_pool", ConsequencePool, pool)
    specs: list[DefaultSpec] = [
        _consent_group(
            group, "taunt", "Taunting", 21, ConsentMode.ALL_BUT_BLACKLIST, parent="antagonism"
        ),
        *(
            condition(
                group,
                name,
                STRUGGLE,
                break_free_mode=BreakFreeMode.SELF_INITIATED,
                relations=(_social_check("Composure", "break_free_check_type"),),
            )
            for name in (TAUNTED, INTIMIDATED)
        ),
        check_modifier(group, TAUNTED, ("Composure", SOCIAL), -1, scales=True),
        check_modifier(group, INTIMIDATED, ("Willpower", "Mental"), -1, scales=True),
        RowSpec(
            group=group,
            label=f"{pool['name']} (consequence pool)",
            model=ConsequencePool,
            lookup=pool,
            fields=pool,
        ),
    ]
    for tier, label, weight in POOL_CONSEQUENCES["Taunt"]:
        drawn = {"label": label}
        specs += [
            RowSpec(
                group=group,
                label=f"{tier}: {label} (consequence)",
                model=Consequence,
                lookup=drawn,
                fields={"label": label, "weight": weight},
                relations=(outcome(tier),),
            ),
            pool_entry(group, pool["name"], label),
        ]
    specs += [
        RowSpec(
            group=group,
            label="Taunt (social action)",
            model=ActionTemplate,
            lookup={"key": "taunt"},
            fields={
                "key": "taunt",
                "name": "Taunt",
                "attempt_phrase": "taunt {target}",
                "pipeline": Pipeline.SINGLE,
                "target_type": "single",
                "icon": "target",
                "category": "social",
            },
            relations=(
                _social_check("Taunt"),
                by_pool,
                Relation("consent_category", SocialConsentCategory, {"key": "taunt"}),
            ),
        ),
        *settings_row(
            group,
            SocialManeuverConfig,
            "Social maneuver settings",
            relations=(
                _social_check("Taunt", "taunt_check_type"),
                _social_check("Demoralize", "demoralize_check_type"),
                _social_check("Parley", "parley_check_type"),
                by_condition(INSPIRED_SEED_TEMPLATE_NAME, "rally_success_condition"),
                by_condition(TAUNTED, "taunt_success_condition"),
            ),
        ),
        _intimidate_leaves_its_condition(group),
    ]
    return specs


def _intimidate_leaves_its_condition(group: str) -> RowSpec:
    success = next(label for tier, label, _ in POOL_CONSEQUENCES["Intimidate"] if tier == SUCCESS)
    return RowSpec(
        group=group,
        label=f"A successful Intimidate leaves {INTIMIDATED}",
        model=ConsequenceEffect,
        lookup={
            "consequence__label": success,
            "effect_type": EffectType.APPLY_CONDITION,
            "condition_template__name": INTIMIDATED,
        },
        fields={
            "effect_type": EffectType.APPLY_CONDITION,
            "target": EffectTarget.TARGET,
            "condition_severity": 1,
        },
        relations=(
            Relation("consequence", Consequence, {"label": success}),
            by_condition(INTIMIDATED, "condition_template"),
        ),
    )


def _calm() -> list[DefaultSpec]:
    """What Calm lifts: Berserk, and the two conditions a social attack leaves."""
    group = "Calm"
    enhancement = {"base_action_key": "restore_sense", "variant_name": "Restore to Sense"}
    return [
        RowSpec(
            group=group,
            label="Calm lifts conditions (action enhancement)",
            model=ActionEnhancement,
            lookup=enhancement,
            fields={**enhancement, "source_type": EnhancementSourceType.CONDITION},
            relations=(by_condition(BERSERK_SEED_TEMPLATE_NAME),),
        ),
        *(
            RowSpec(
                group=group,
                label=f"Calm lifts {name}",
                model=RemoveConditionOnCheckConfig,
                lookup={
                    **{f"enhancement__{column}": value for column, value in enhancement.items()},
                    "condition__name": name,
                },
                relations=(
                    Relation("enhancement", ActionEnhancement, enhancement),
                    by_condition(name),
                    _social_check("Persuasion"),
                ),
            )
            for name in (BERSERK_SEED_TEMPLATE_NAME, TAUNTED, INTIMIDATED)
        ),
    ]


def _worship() -> list[DefaultSpec]:
    group = "Worship awards"
    config = Relation("config", DevotionConfig, {"pk": 1})
    return [
        *settings_row(
            group,
            DevotionConfig,
            "Devotion settings",
            # By name alone: "Ceremony Rites" (the group) moves it out of the Social checks.
            relations=(
                Relation("invocation_check_type", CheckType, {"name": CEREMONY_CHECK_TYPE}),
            ),
        ),
        *(
            RowSpec(
                group=group,
                label=f"{kind.label}, {tier}: {amount}",
                model=FavorOutcomeAward,
                lookup={"config__pk": 1, "kind": kind, "outcome_tier__name": tier},
                fields={"kind": kind, "amount": amount},
                relations=(config, outcome(tier)),
            )
            for kind, amounts in FAVOR_AWARD_DEFAULTS.items()
            for tier, amount in amounts.items()
        ),
    ]


def _languages(facts: Facts) -> list[DefaultSpec]:
    group, language = "Languages", "language"
    return [
        modifier_category(group, language),
        *(
            modifier_target(
                group,
                row.name,
                language,
                Relation("target_trait", Trait, {"pk": row.pk}),
                lookup={"target_trait__pk": row.pk, "category__name": language},
            )
            for row in facts.languages
        ),
    ]


#: What level 2 asks for. Both are proposed: the Legend one Moderate danger pays, and as much
#: XP as the first skill breakthrough.
_LEVEL_2_LEGEND = 50
_LEVEL_2_XP = 50


def _level_2(facts: Facts) -> list[DefaultSpec]:
    group = "Level 2"
    chart = {"name": "Class levels"}
    by_chart = Relation("cost_chart", XPCostChart, chart)
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{chart['name']} (XP cost chart)",
            model=XPCostChart,
            lookup=chart,
            fields=chart,
        ),
        RowSpec(
            group=group,
            label=f"{chart['name']}: level 2 costs {_LEVEL_2_XP} XP",
            model=XPCostEntry,
            lookup={"chart__name": chart["name"], "level": SECOND_LEVEL},
            fields={"level": SECOND_LEVEL, "xp_cost": _LEVEL_2_XP},
            relations=(Relation("chart", XPCostChart, chart),),
        ),
    ]
    for unlock in facts.level_2_unlocks:
        specs += [
            RowSpec(
                group=group,
                label=f"{unlock.name}: level 2 needs {_LEVEL_2_LEGEND} Legend",
                model=LegendRequirement,
                lookup={"class_level_unlock__pk": unlock.pk},
                fields={"minimum_legend": _LEVEL_2_LEGEND},
                relations=(Relation("class_level_unlock", ClassLevelUnlock, {"pk": unlock.pk}),),
            ),
            RowSpec(
                group=group,
                label=f"{unlock.name} pays from {chart['name']}",
                model=ClassXPCost,
                lookup={
                    "character_class__pk": unlock.class_pk,
                    "cost_chart__name": chart["name"],
                },
                relations=(
                    Relation("character_class", CharacterClass, {"pk": unlock.class_pk}),
                    by_chart,
                ),
            ),
        ]
    return specs


#: By kind of defense: the stat a style hits with, and the gear that suits it.
_STYLES = {
    DefenseStyle.EVASION: (
        "agility",
        (GearArchetype.LIGHT_ARMOR, GearArchetype.MELEE_ONE_HAND, GearArchetype.THROWN),
    ),
    DefenseStyle.GEAR_SOAK: (
        "strength",
        (
            GearArchetype.MEDIUM_ARMOR,
            GearArchetype.HEAVY_ARMOR,
            GearArchetype.SHIELD,
            GearArchetype.MELEE_ONE_HAND,
        ),
    ),
    DefenseStyle.BARRIER: (
        "presence",
        (GearArchetype.ROBE, GearArchetype.LIGHT_ARMOR, GearArchetype.MELEE_ONE_HAND),
    ),
}


def _styles(facts: Facts) -> list[DefaultSpec]:
    """A skill, a hit stat and gear for each style still waiting to be written. The skill
    takes the style's own placeholder name; staff rename the two together."""
    group = "Placeholder fighting styles"
    specs: list[DefaultSpec] = []
    for style in facts.skilless_styles:
        stat, gear = _STYLES[DefenseStyle(style.defense_style)]
        lookup = {"pk": style.pk}
        specs += [
            skill_row(group, style.name, TraitCategory.MAGIC, styleable=True),
            FillSpec(
                group=group,
                label=f"{style.name}: its skill",
                model=CombatStyle,
                lookup=lookup,
                column="skill",
                target=Relation("skill", Skill, {"name": style.name}),
            ),
            FillSpec(
                group=group,
                label=f"{style.name}: hits with {stat}",
                model=CombatStyle,
                lookup=lookup,
                column="hit_stat",
                target=Relation("hit_stat", Trait, {"name": stat, "trait_type": TraitType.STAT}),
            ),
        ]
        if not style.has_gear:
            specs += [
                RowSpec(
                    group=group,
                    label=f"{style.name}: {kind.label}",
                    model=CombatStyleGear,
                    lookup={"style__pk": style.pk, "gear_archetype": kind},
                    fields={"gear_archetype": kind},
                    relations=(Relation("style", CombatStyle, lookup),),
                )
                for kind in gear
            ]
    return specs


def _anima_ritual_teacher(facts: Facts) -> list[DefaultSpec]:
    """The NPC role that teaches the first anima ritual, with its offer, pool and outcomes.

    A failed roll leaves a cosmetic Mage Scar of the lowest tier, which holds nothing back. A
    critical success gets an outcome with no effect: the bonus is staff's to choose. The offer
    comes last, so no lesson is offered while an outcome still waits on its tier. No NPC is
    placed: that is what players would see. Nothing is listed once a role offers the lesson,
    so staff who wrote their own teacher get no second one.
    """
    if facts.has_ritual_teacher:
        return []
    group = "Anima ritual teacher"
    role = {"name": f"{PLACEHOLDER} anima ritual teacher"}
    pool = {"name": f"{PLACEHOLDER} anima ritual lesson"}
    offer = {"role__name": role["name"], "kind": OfferKind.ANIMA_RITUAL}
    labels = {
        tier: f"{PLACEHOLDER} lesson: {tier}" for tier in (CRITICAL_FAILURE, FAILURE, CRITICAL)
    }
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{role['name']} (NPC role)",
            model=NPCRole,
            lookup=role,
            fields=role,
        ),
        RowSpec(
            group=group,
            label=f"{pool['name']} (consequence pool)",
            model=ConsequencePool,
            lookup=pool,
            fields=pool,
        ),
    ]
    for tier, label in labels.items():
        specs += [
            RowSpec(
                group=group,
                label=f"{label} (consequence)",
                model=Consequence,
                lookup={"label": label},
                fields={"label": label},
                relations=(outcome(tier),),
            ),
            pool_entry(group, pool["name"], label),
        ]
    specs += [
        RowSpec(
            group=group,
            label=f"{labels[tier]} leaves a cosmetic Mage Scar",
            model=ConsequenceEffect,
            lookup={"consequence__label": labels[tier], "effect_type": EffectType.MAGICAL_SCARS},
            fields={
                "effect_type": EffectType.MAGICAL_SCARS,
                "condition_severity": 1,
                "scar_is_cosmetic": True,
            },
            relations=(Relation("consequence", Consequence, {"label": labels[tier]}),),
        )
        for tier in (CRITICAL_FAILURE, FAILURE)
    ]
    specs += [
        RowSpec(
            group=group,
            label="The teacher's offer",
            model=NPCServiceOffer,
            lookup=offer,
            fields={
                "kind": OfferKind.ANIMA_RITUAL,
                "label": f"{PLACEHOLDER} learn an anima ritual",
                "check_difficulty_level": 1,
            },
            relations=(Relation("role", NPCRole, role),),
            needs=tuple(
                Relation("consequence", Consequence, {"label": label}) for label in labels.values()
            ),
        ),
        RowSpec(
            group=group,
            label="The offer draws from the lesson's pool",
            model=AnimaRitualOfferDetails,
            lookup={f"offer__{column}": value for column, value in offer.items()},
            relations=(
                Relation("offer", NPCServiceOffer, offer),
                Relation("consequence_pool", ConsequencePool, pool),
            ),
        ),
    ]
    return specs


def play_rows(facts: Facts) -> list[DefaultSpec]:
    return [
        *_taunt(),
        *_calm(),
        _consent_group(
            "Makeover consent", "makeover", "Makeovers & Styling", 40, ConsentMode.ASK, asks=True
        ),
        *tier_awards(
            "Looking",
            LookOutcomeAward,
            "detail_chance_percent",
            {PARTIAL: 25, SUCCESS: 60, CRITICAL: 100},
            "percent for each hidden detail",
        ),
        *_worship(),
        *_languages(facts),
        *_level_2(facts),
        *_styles(facts),
        *_anima_ritual_teacher(facts),
    ]
