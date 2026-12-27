"""The first default rows (#5607, #5609): tiers, kindling, substances, feelings and Paths.

Left out on purpose: rows whose numbers the owner has not proposed, rows that need a name,
description or choice from the owner, and rows the code creates itself on first read at the
number the press would set (the thread perk config, the check scale config, the technique
tier budgets).

One singleton is here although the code creates it on first read: the corruption config.
``get_corruption_config`` creates it at the model's default of 50 the first time it is read.
The press creates it at 60, and moves a row still at 50 to 60 once.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import models

from actions.constants import ActionCategory
from evennia_extensions.cached_property import pop_cached_rows
from world.achievements.models import StatDefinition
from world.areas.positioning.barrier_content import (
    BARRIER_DURABILITY_PROPERTY_NAME,
    DEFAULT_DURABILITY_SAMPLE_LEVEL,
    PHYSICAL_PROPERTY_CATEGORY_NAME,
)
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierTaper
from world.classes.models import Path
from world.combat.constants import DEFAULT_TIER_TEMPLATES
from world.combat.models import OpponentTierTemplate
from world.conditions.berserk_content import BERSERK_SEED_TEMPLATE_NAME
from world.conditions.constants import (
    FOUNDATIONAL_CAPABILITY_NAMES,
    SIGHT_CAPABILITY_NAMES,
    FoundationalCapability,
    SightCapability,
)
from world.conditions.models import CapabilityType, ConditionTemplate, DamageType
from world.covenants.perks.constants import Situation
from world.locations.constants import StatKey
from world.magic.constants import (
    AFFINITY_ABYSSAL,
    AFFINITY_CELESTIAL,
    AFFINITY_PRIMAL,
    GiftKind,
    SubstanceDirection,
    SubstanceRelationKind,
)
from world.magic.models import (
    Affinity,
    AnimaRitualResonanceAward,
    AuraPowerConfig,
    CorruptionConfig,
    FuryConfig,
    FuryDegreeShare,
    FuryTier,
    Gift,
    KindledDeedAward,
    KindlingConfig,
    KindlingSituation,
    LessonOutcomeAward,
    RallyKindlingStrength,
    Resonance,
    ResonanceCheckAward,
    SineatingOutcomeAward,
    Substance,
    SubstanceRelation,
)
from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME
from world.mechanics.models import (
    Property,
    PropertyCategory,
    PropertyDurability,
)
from world.mechanics.property_reader import forget_listed_properties
from world.missions.models import MissionTheme
from world.quirks.models import QuirkConfig
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    PARTIAL,
    SUCCESS,
    outcome,
    settings_row,
    skill_row,
    tier_awards,
)
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    Copy,
    DefaultSpec,
    FillSpec,
    LinkSpec,
    Relation,
    RowSpec,
)
from world.seeds.modifier_values import TAPER_FLOOR, TAPER_RATIO, taper_kinds_by_lane
from world.skills.models import Skill
from world.stories.constants import DEFAULT_RISK_CALIBRATIONS
from world.stories.models import RiskCalibration
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.models import CheckOutcome, Trait, TraitCategory


def _check_outcomes() -> list[RowSpec]:
    group = "Check outcomes"
    return [
        RowSpec(
            group=group,
            label=f"{name} (level {level})",
            model=CheckOutcome,
            lookup={"name": name},
            fields={"name": name, "success_level": level},
        )
        for name, level in {**CANONICAL_OUTCOME_LEVELS, **LIFTED_OUTCOME_LEVELS}.items()
    ]


def _opponent_tiers() -> list[RowSpec]:
    return [
        RowSpec(
            group="Opponent tier templates",
            label=str(tier),
            model=OpponentTierTemplate,
            lookup={"tier": tier},
            fields={"tier": tier, **stats},
        )
        for tier, stats in DEFAULT_TIER_TEMPLATES.items()
    ]


# The descriptions are the ones ``world.vitals.seeds`` gives the same rows.
_FOUNDATIONAL_DESCRIPTIONS: dict[str, str] = {
    FoundationalCapability.AWARENESS: "Basic consciousness; unconscious zeroes it.",
    FoundationalCapability.MOVEMENT: "Locomotion; immobilized/rooted zeroes it.",
    FoundationalCapability.LIMB_USE: "Using arms and hands; bound reduces it.",
    FoundationalCapability.SPEECH: "Speaking aloud; a gag or a silenced throat reduces it.",
    FoundationalCapability.SIGHT: "Seeing the room and what is in it; blindness reduces it.",
    FoundationalCapability.HEARING: "Hearing speech; deafness reduces it, by degrees.",
}
_SIGHT_DESCRIPTIONS: dict[str, str] = {
    SightCapability.AURA_SIGHT: "Reads the aura of a person in words.",
    SightCapability.SCAR_SIGHT: "Reads the detail of a Mage Scar.",
    SightCapability.PERK_SIGHT: "Reads the perks a person shows.",
    SightCapability.TRUE_SIGHT: "Sees through what a face or disguise hides.",
    SightCapability.AURA_VEIL: "Hides the bearer's aura from aura sight.",
}
#: 10 tenths is one level on the check curve: the unimpaired mortal.
_MORTAL_LEVEL_TENTHS = 10


def _capability_types() -> list[RowSpec]:
    group = "Capability types"
    specs = [
        RowSpec(
            group=group,
            label=f"{name} (innate level {_MORTAL_LEVEL_TENTHS} tenths)",
            model=CapabilityType,
            lookup={"name": name},
            fields={
                "name": name,
                "description": _FOUNDATIONAL_DESCRIPTIONS[name],
                "innate_level_tenths": _MORTAL_LEVEL_TENTHS,
            },
        )
        for name in FOUNDATIONAL_CAPABILITY_NAMES
    ]
    # Nobody has a sight until a condition grants one, so its innate level is 0.
    specs += [
        RowSpec(
            group=group,
            label=f"{name} (innate level 0)",
            model=CapabilityType,
            lookup={"name": name},
            fields={
                "name": name,
                "description": _SIGHT_DESCRIPTIONS[name],
                "innate_level_tenths": 0,
            },
        )
        for name in SIGHT_CAPABILITY_NAMES
    ]
    return specs


def _modifier_tapers() -> list[RowSpec]:
    return [
        RowSpec(
            group="Modifier tapers",
            label=f"{ModifierLane(lane).label}: {kind}",
            model=ModifierTaper,
            lookup={"lane": lane, "source_kind": kind},
            fields={
                "lane": lane,
                "source_kind": kind,
                "ratio": TAPER_RATIO,
                "floor": TAPER_FLOOR,
            },
        )
        for lane, kinds in taper_kinds_by_lane()
        for kind in kinds
    ]


def _kindling_situations() -> list[RowSpec]:
    group = "Kindling situations"
    abyssal = Relation("for_affinity", Affinity, {"name": AFFINITY_ABYSSAL})
    return [
        # Kindles the resonances of a thread she holds, so it names no resonance.
        RowSpec(
            group=group,
            label="thread_tie_in_danger",
            model=KindlingSituation,
            lookup={"situation": Situation.THREAD_TIE_IN_DANGER, "for_affinity__name": None},
            fields={"situation": Situation.THREAD_TIE_IN_DANGER},
        ),
        # A charged place kindles every resonance of the Abyssal affinity.
        RowSpec(
            group=group,
            label="place_charged (Abyssal)",
            model=KindlingSituation,
            # ``place_kindles`` reads the row for the affinity, so a row for another affinity
            # does not stand in for this one.
            lookup={"situation": Situation.PLACE_CHARGED, "for_affinity__name": AFFINITY_ABYSSAL},
            fields={"situation": Situation.PLACE_CHARGED},
            relations=(abyssal,),
        ),
    ]


def _risk_calibrations() -> list[RowSpec]:
    return [
        RowSpec(
            group="Risk calibrations",
            label=risk,
            model=RiskCalibration,
            lookup={"risk": risk},
            fields={"risk": risk, **values},
        )
        for risk, values in DEFAULT_RISK_CALIBRATIONS.items()
    ]


def _stat_definitions() -> list[RowSpec]:
    # The names and descriptions are the ones ``world.magic.factories`` gives the same keys.
    rows = (
        (
            "sineater.succumbed",
            "Sineater Succumbed",
            "Times a Sineater succumbed to the Mire they carried for this Sinner",
        ),
        (
            "sineater.succumbed_amount",
            "Mire Succumbed To",
            "Total Mire Sineaters succumbed to that they carried for this Sinner",
        ),
        (
            "sineater.broken",
            "Sineater Broken",
            "Times a Sineater this Sinner tempted fell to the Abyss",
        ),
    )
    return [
        RowSpec(
            group="Stat definitions",
            label=key,
            model=StatDefinition,
            lookup={"key": key},
            fields={"key": key, "name": name, "description": description},
        )
        for key, name, description in rows
    ]


def _properties() -> list[RowSpec]:
    group = "Properties"
    physical = Relation("category", PropertyCategory, {"name": PHYSICAL_PROPERTY_CATEGORY_NAME})
    specs = [
        RowSpec(
            group=group,
            label=f"{PHYSICAL_PROPERTY_CATEGORY_NAME} (property category)",
            model=PropertyCategory,
            lookup={"name": PHYSICAL_PROPERTY_CATEGORY_NAME},
            fields={"name": PHYSICAL_PROPERTY_CATEGORY_NAME},
        )
    ]
    specs += [
        RowSpec(
            group=group,
            label=name,
            model=Property,
            lookup={"name": name},
            fields={"name": name},
            relations=(physical,),
        )
        for name in (DEFAULT_DURABILITY_PROPERTY_NAME, BARRIER_DURABILITY_PROPERTY_NAME)
    ]
    # A durability row is what makes a property tough. The default one says how tough a
    # thing with none of its own is; the barrier's keeps the model's defaults.
    specs.append(
        RowSpec(
            group=group,
            label=f"{DEFAULT_DURABILITY_PROPERTY_NAME} durability (default level "
            f"{DEFAULT_DURABILITY_SAMPLE_LEVEL})",
            model=PropertyDurability,
            lookup={"property__name": DEFAULT_DURABILITY_PROPERTY_NAME},
            fields={"default_level": DEFAULT_DURABILITY_SAMPLE_LEVEL},
            relations=(Relation("property", Property, {"name": DEFAULT_DURABILITY_PROPERTY_NAME}),),
        )
    )
    specs.append(
        RowSpec(
            group=group,
            label=f"{BARRIER_DURABILITY_PROPERTY_NAME} durability",
            model=PropertyDurability,
            lookup={"property__name": BARRIER_DURABILITY_PROPERTY_NAME},
            relations=(Relation("property", Property, {"name": BARRIER_DURABILITY_PROPERTY_NAME}),),
        )
    )
    return specs


# ---------------------------------------------------------------------------
# #5609: more rows, blank fills and missing links
# ---------------------------------------------------------------------------

FEELINGS_CATEGORY_NAME = "Feelings"
ELEMENTAL_CATEGORY_NAME = "Elemental"
#: The feeling a condition carries, each with the conditions that carry it, from the owner's
#: authoring guide. A condition that does not exist yet is skipped until it does.
_FEELING_CONDITIONS: dict[str, tuple[str, ...]] = {
    "furious": ("Angry", "Enraged", "Berserk"),
    "fearful": ("Frightened", "Cowed"),
    "enthralled": ("Charmed", "Smitten", "Cowed", "Signed"),
    "in agony": (
        "Burning",
        "Bleeding",
        "Bleeding Wound",
        "Witchfire",
        "Corroded",
        "Crippled Arm",
        "Crippled Leg",
        "Crippling Wound",
        "Drowning",
    ),
    "tempted": ("Intoxicated", "Hazed", "Dusted", "Craving"),
    "humiliated": ("Humiliated", "Shamed", "Embarrassed", "Disgraced", "Flustered"),
    "demoralized": ("Despair", "Doubt"),
    "delighted": ("Intoxicated", "Smitten", "Inspired"),
    "emboldened": ("Inspired", "Empowered", "Halo"),
    "hunted": ("Bleeding", "Bleeding Wound", "Exposed"),
    "betrayed": ("Betrayed", "Doubt"),
    "bound": ("Grappled", "Immobilized", "Entangled", "Force Grip", "Stunned", "Drowning"),
}
#: The feelings whose conditions also carry ``harmful``.
_HARMFUL_FEELINGS = (
    "fearful",
    "in agony",
    "humiliated",
    "demoralized",
    "hunted",
    "betrayed",
    "bound",
)
HARMFUL_PROPERTY_NAME = "harmful"


def _forget_path_stats(path: models.Model) -> None:
    """Drop the stats a Path remembers, on every copy of the row and again on commit."""
    pop_cached_rows(Path, path.pk, "cached_stats")


FEELINGS_GROUP = "Feeling properties"


def _feeling_properties() -> list[DefaultSpec]:
    """The properties that name a feeling, and the one that marks a harm."""
    group = FEELINGS_GROUP
    category = Relation("category", PropertyCategory, {"name": FEELINGS_CATEGORY_NAME})
    return [
        RowSpec(
            group=group,
            label=f"{FEELINGS_CATEGORY_NAME} (property category)",
            model=PropertyCategory,
            lookup={"name": FEELINGS_CATEGORY_NAME},
            fields={"name": FEELINGS_CATEGORY_NAME},
        ),
        *(
            RowSpec(
                group=group,
                label=name,
                model=Property,
                lookup={"name": name},
                fields={"name": name},
                relations=(category,),
            )
            for name in (*_FEELING_CONDITIONS, HARMFUL_PROPERTY_NAME)
        ),
    ]


def feeling_links() -> list[DefaultSpec]:
    """Each feeling on the conditions that carry it. They come after ``condition_rows``, which
    makes some of those conditions."""
    harmful = dict.fromkeys(
        condition for feeling in _HARMFUL_FEELINGS for condition in _FEELING_CONDITIONS[feeling]
    )
    conditions = {**_FEELING_CONDITIONS, HARMFUL_PROPERTY_NAME: tuple(harmful)}
    return [
        LinkSpec(
            group=FEELINGS_GROUP,
            label=f"{name} on {condition}",
            model=ConditionTemplate,
            lookup={"name": condition},
            target=Relation("properties", Property, {"name": name}),
            on_link=forget_listed_properties,
        )
        for name, carriers in conditions.items()
        for condition in carriers
    ]


#: Each magic skill with the affinity whose resonance it adds to.
_MAGIC_SKILLS = (
    ("Villainy", AFFINITY_ABYSSAL),
    ("Heroism", AFFINITY_CELESTIAL),
    ("Reflection", AFFINITY_PRIMAL),
)


def _magic_skills() -> list[DefaultSpec]:
    group = "Magic skills"
    specs: list[DefaultSpec] = [
        skill_row(group, name, TraitCategory.MAGIC, styleable=True) for name, _ in _MAGIC_SKILLS
    ]
    specs += [
        FillSpec(
            group=group,
            label=f"{affinity} skill: {name}",
            model=Affinity,
            lookup={"name": affinity},
            column="skill",
            target=Relation("skill", Skill, {"name": name}),
        )
        for name, affinity in _MAGIC_SKILLS
    ]
    return specs


#: Each substance with its property, and the room condition it grows along when it has one.
_SUBSTANCES: tuple[tuple[str, str, StatKey | None], ...] = (
    ("fire", "fiery", StatKey.HEAT),
    ("ice", "frozen", StatKey.COLD),
    ("water", "watery", StatKey.WET),
    ("air", "windy", StatKey.WIND),
    ("light", "radiant", StatKey.LIGHTING),
    ("venom", "venomous", None),
    ("stone", "stony", None),
    ("blood", "bloody", None),
    ("the dead", "deathly", None),
    ("flesh", "fleshly", None),
    ("lightning", "electrified", None),
    ("reflection", "mirrored", None),
    ("ink", "inscribed", None),
    ("beasts", "bestial", None),
    ("silk", "silken", None),
)
_SUBSTANCE_PAIRS: tuple[tuple[str, str, SubstanceRelationKind], ...] = (
    ("ice", "water", SubstanceRelationKind.RELATED),
    ("fire", "light", SubstanceRelationKind.RELATED),
    ("blood", "flesh", SubstanceRelationKind.RELATED),
    ("lightning", "air", SubstanceRelationKind.RELATED),
    ("venom", "blood", SubstanceRelationKind.RELATED),
    ("fire", "ice", SubstanceRelationKind.OPPOSED),
    ("fire", "water", SubstanceRelationKind.OPPOSED),
    ("light", "shadow", SubstanceRelationKind.OPPOSED),
    ("lightning", "stone", SubstanceRelationKind.OPPOSED),
)


def _substances() -> list[DefaultSpec]:
    group = "Substances"
    elemental = Relation("category", PropertyCategory, {"name": ELEMENTAL_CATEGORY_NAME})
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{prop} (property)",
            model=Property,
            lookup={"name": prop},
            fields={"name": prop},
            relations=(elemental,),
        )
        for _, prop, _ in _SUBSTANCES
    ]
    for name, prop, stat_key in _SUBSTANCES:
        condition = (
            {"stat_key": stat_key, "direction": SubstanceDirection.RISING} if stat_key else {}
        )
        specs.append(
            RowSpec(
                group=group,
                label=f"{name} ({stat_key.label.lower()}, rising)" if stat_key else name,
                model=Substance,
                lookup={"name": name},
                fields={"name": name, **condition},
                relations=(Relation("property", Property, {"name": prop}),),
            )
        )
    specs += [
        RowSpec(
            group=group,
            label=f"{first} and {second}: {kind.label.lower()}",
            model=SubstanceRelation,
            lookup={"substance_a__name": first, "substance_b__name": second},
            or_lookup={"substance_a__name": second, "substance_b__name": first},
            fields={"kind": kind},
            relations=(
                Relation("substance_a", Substance, {"name": first}),
                Relation("substance_b", Substance, {"name": second}),
            ),
        )
        for first, second, kind in _SUBSTANCE_PAIRS
    ]
    return specs


MANCY_GROUP = "Gifts with -mancy names"
#: The gifts that exist, each with the substance it works through.
NAMED_GIFT_SUBSTANCES = (
    ("Pyromancy", "fire"),
    ("Cryomancy", "ice"),
    ("Geomancy", "stone"),
    ("Hemomancy", "blood"),
    ("Necromancy", "the dead"),
)
#: A major gift for every other substance, named on the substance.
MANCY_GIFTS = (
    ("Umbramancy", "shadow"),
    ("Lucimancy", "light"),
    ("Carnomancy", "flesh"),
    ("Fulguromancy", "lightning"),
    ("Venomancy", "venom"),
    ("Catoptromancy", "reflection"),
    ("Atramancy", "ink"),
    ("Bestiamancy", "beasts"),
    ("Sericomancy", "silk"),
    ("Aquamancy", "water"),
    ("Aeromancy", "air"),
)


def mancy_gifts() -> list[DefaultSpec]:
    """The sixteen major Gifts, each found by its substance."""
    group = MANCY_GROUP
    specs: list[DefaultSpec] = [
        FillSpec(
            group=group,
            label=f"{gift} works through {substance}",
            model=Gift,
            lookup={"name": gift},
            column="substance",
            target=Relation("substance", Substance, {"name": substance}),
        )
        for gift, substance in NAMED_GIFT_SUBSTANCES
    ]
    # Found by the substance it holds, never by name: the owner renames a gift, and the old
    # name must not bring a second gift back.
    specs += [
        RowSpec(
            group=group,
            label=f"{name} ({substance})",
            model=Gift,
            lookup={"substance__name": substance},
            fields={"name": name, "kind": GiftKind.MAJOR},
            relations=(Relation("substance", Substance, {"name": substance}),),
        )
        for name, substance in MANCY_GIFTS
    ]
    return specs


#: The feeling each resonance is, from the owner's authoring guide. The Celestial ones have none.
_RESONANCE_FEELINGS = (
    ("Fera", "furious"),
    ("Arderi", "delighted"),
    ("Tremora", "fearful"),
    ("Dominari", "enthralled"),
    ("Praedari", "hunted"),
    ("Saevus", "in agony"),
    ("Perfidus", "betrayed"),
    ("Insidia", "tempted"),
    ("Maligna", "humiliated"),
    ("Despari", "demoralized"),
)


def _resonance_feelings() -> list[DefaultSpec]:
    return [
        FillSpec(
            group="Feelings on resonances",
            label=f"{resonance} feels {feeling}",
            model=Resonance,
            lookup={"name": resonance},
            column="feeling",
            target=Relation("feeling", Property, {"name": feeling}),
        )
        for resonance, feeling in _RESONANCE_FEELINGS
    ]


def _abyssal_kindling(facts: Facts) -> list[DefaultSpec]:
    group = "Abyssal kindling"
    harm = Relation("harm_property", Property, {"name": HARMFUL_PROPERTY_NAME})
    # The situation takes its strength from the source, so no strength is written.
    situation = Situation.TARGET_IN_STATE_THEY_CAUSED
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{situation.value} on {resonance.name}",
            model=KindlingSituation,
            lookup={"situation": situation, "resonance": resonance.pk},
            fields={"situation": situation},
            relations=(Relation("resonance", Resonance, {"pk": resonance.pk}),),
        )
        for resonance in facts.resonances
        if resonance.affinity == AFFINITY_ABYSSAL
    ]
    specs += [
        RowSpec(
            group=group,
            label=f"Kindling config: harm property {HARMFUL_PROPERTY_NAME}",
            model=KindlingConfig,
            lookup={"pk": 1},
            fields={"pk": 1},
            relations=(harm,),
        ),
        FillSpec(
            group=group,
            label=f"Kindling config harm property: {HARMFUL_PROPERTY_NAME}",
            model=KindlingConfig,
            lookup={"pk": 1},
            column="harm_property",
            target=harm,
        ),
    ]
    return specs


#: Each Path with the arena its casters work in and the stat a cast on it rolls.
PATH_WIRING = (
    ("Path of Steel", ActionCategory.PHYSICAL, "stamina"),
    ("Path of Whispers", ActionCategory.PHYSICAL, "composure"),
    ("Path of the Voice", ActionCategory.SOCIAL, "charm"),
    ("Path of Tomes", ActionCategory.MENTAL, "intellect"),
    ("Path of the Chosen", ActionCategory.SOCIAL, "stability"),
)


def _path_wiring() -> list[DefaultSpec]:
    group = "Path wiring"
    specs: list[DefaultSpec] = [
        FillSpec(
            group=group,
            label=f"{path} works in the {category.label.lower()} arena",
            model=Path,
            lookup={"name": path},
            column="action_category",
            value=category.value,
        )
        for path, category, _ in PATH_WIRING
    ]
    # The Path admin form allows no more stats than the stage number: a full Path is left.
    specs += [
        LinkSpec(
            group=group,
            label=f"{path} rolls {stat}",
            model=Path,
            lookup={"name": path},
            target=Relation("stats", Trait, {"name": stat}),
            capped_by="stage",
            on_link=_forget_path_stats,
        )
        for path, _, stat in PATH_WIRING
    ]
    return specs


ABYSSAL_DAMAGE = "Abyssal"
#: Fury depths with what each surrenders, how hard its control roll is and its Berserk severity.
_FURY_TIERS = ((1, 3, 0, 0), (2, 6, 1, 0), (3, 10, 2, 1))
#: Abyssal is what a place that rejects or corrupts a caster deals (``condition_rows``).
DAMAGE_TYPES = ("Water", "Blood", "Deathly", ABYSSAL_DAMAGE)
_MISSION_THEMES = (
    "Oppression",
    "Captivity",
    "Revelry",
    "A crown at stake",
    "Hidden knowledge",
    "Deception",
)
DISMAY_CONDITION_NAME = "Dismay"
_PHYSICAL_DAMAGE = "Physical"


def _fury_dismay_and_damage() -> list[DefaultSpec]:
    group = "Fury, Dismay and damage types"
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"Fury tier {depth}: surrenders {surrendered}",
            model=FuryTier,
            lookup={"depth": depth},
            fields={
                "name": f"{PLACEHOLDER} {depth}",
                "depth": depth,
                "control_surrendered": surrendered,
                "base_check_difficulty_level": difficulty,
                "berserk_severity": berserk,
            },
        )
        for depth, surrendered, difficulty, berserk in _FURY_TIERS
    ]
    berserk = Relation("berserk_condition", ConditionTemplate, {"name": BERSERK_SEED_TEMPLATE_NAME})
    specs += [
        # Production has no Fury config row. A new one takes the model's defaults and names
        # Berserk; one that exists is only ever filled, below.
        RowSpec(
            group=group,
            label=f"Fury config: Berserk condition {BERSERK_SEED_TEMPLATE_NAME}",
            model=FuryConfig,
            lookup={"pk": 1},
            fields={"pk": 1},
            relations=(berserk,),
        ),
        FillSpec(
            group=group,
            label=f"Fury config Berserk condition: {BERSERK_SEED_TEMPLATE_NAME}",
            model=FuryConfig,
            lookup={"pk": 1},
            column="berserk_condition",
            target=berserk,
        ),
        FillSpec(
            group=group,
            label=f"Quirk config Dismay condition: {DISMAY_CONDITION_NAME}",
            model=QuirkConfig,
            lookup={"pk": 1},
            column="dismay_condition",
            target=Relation("dismay_condition", ConditionTemplate, {"name": DISMAY_CONDITION_NAME}),
        ),
    ]
    specs += [
        RowSpec(
            group=group,
            label=f"{name} (damage type)",
            model=DamageType,
            lookup={"name": name},
            fields={"name": name},
            copies=Copy(DamageType, {"name": _PHYSICAL_DAMAGE}, ("wound_pool", "death_pool")),
        )
        for name in DAMAGE_TYPES
    ]
    return specs


def _mission_themes() -> list[DefaultSpec]:
    return [
        RowSpec(
            group="Mission themes",
            label=name,
            model=MissionTheme,
            lookup={"name": name},
            fields={"name": name},
        )
        for name in _MISSION_THEMES
    ]


def first_rows(facts: Facts) -> list[DefaultSpec]:
    """The rows of #5607 and #5609, in the order a press makes them."""
    rows: list[DefaultSpec] = []
    rows += _check_outcomes()
    rows += _opponent_tiers()
    rows += _capability_types()
    rows += _modifier_tapers()
    rows += tier_awards(
        "Kindled deed awards",
        KindledDeedAward,
        "amount",
        {PARTIAL: 2, SUCCESS: 4, CRITICAL: 6},
        "earns",
    )
    rows += tier_awards(
        "Anima ritual resonance awards",
        AnimaRitualResonanceAward,
        "amount",
        {PARTIAL: 1, SUCCESS: 3, CRITICAL: 5},
        "earns",
    )
    rows += tier_awards(
        "Rally kindling strengths",
        RallyKindlingStrength,
        "strength",
        {PARTIAL: 1, SUCCESS: 2, CRITICAL: 3},
        "strength",
    )
    rows += tier_awards(
        "Fury degree shares",
        FuryDegreeShare,
        "intensity_percent",
        {CRITICAL_FAILURE: 0, FAILURE: 0, PARTIAL: 50, SUCCESS: 100, CRITICAL: 150},
        "percent",
    )
    rows += settings_row(
        "Corruption config",
        CorruptionConfig,
        "Corruption settings",
        fields={"full_corruption_from_share": 60},
    )
    rows += tier_awards(
        "Sineating outcome awards",
        SineatingOutcomeAward,
        "earned_share",
        {
            CRITICAL_FAILURE: Decimal("0.00"),
            FAILURE: Decimal("0.25"),
            PARTIAL: Decimal("0.50"),
            SUCCESS: Decimal("1.00"),
            CRITICAL: Decimal("1.50"),
        },
        "share",
    )
    rows += [
        RowSpec(
            group="Resonance check awards",
            label=f"{tier}: gain +{gain}%, worth {worth}%",
            model=ResonanceCheckAward,
            lookup={"outcome_tier__name": tier},
            fields={"gain_bonus_percent": gain, "spend_worth_percent": worth},
            relations=(outcome(tier),),
        )
        for tier, gain, worth in (
            (CRITICAL_FAILURE, 0, 100),
            (FAILURE, 0, 100),
            (PARTIAL, 0, 100),
            (SUCCESS, 25, 130),
            (CRITICAL, 50, 160),
        )
    ]
    rows += _kindling_situations()
    rows.append(
        RowSpec(
            group="Aura power config",
            label="Affinity edge 25 percent",
            model=AuraPowerConfig,
            lookup={"pk": 1},
            fields={"pk": 1, "affinity_edge_percent": 25},
        )
    )
    rows += _risk_calibrations()
    rows += tier_awards(
        "Lesson outcome awards",
        LessonOutcomeAward,
        "bonus_development_points",
        {CRITICAL_FAILURE: 0, FAILURE: 0, PARTIAL: 0, SUCCESS: 12, CRITICAL: 20},
        "development points",
    )
    rows += _stat_definitions()
    rows += _properties()
    rows += _feeling_properties()
    rows += _magic_skills()
    rows += _substances()
    rows += mancy_gifts()
    rows += _resonance_feelings()
    rows += _abyssal_kindling(facts)
    rows += _path_wiring()
    rows += _fury_dismay_and_damage()
    rows += _mission_themes()
    return rows
