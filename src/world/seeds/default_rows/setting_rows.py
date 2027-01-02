"""Settings the authoring guide gives in full, one small group for each part of the game (#5669).

Relationship tiers, claws and fangs, what keeps the sun off, tools, the wording of two
creation headings, which conditions do harm, the starting areas, and numbers that were stored
before their columns changed meaning.
"""

from __future__ import annotations

from collections.abc import Mapping

from world.character_creation.constants import PERSONALIZATION_COPY_KEYS
from world.character_creation.models import CGExplanation
from world.checks.models import CheckCategory, CheckType
from world.combat.models import FleeConfig
from world.conditions.models import CapabilityType, ConditionTemplate, DamageType
from world.distinctions.models import Distinction, DistinctionEffect
from world.dreams.models import DreamPerilConfig
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.models import (
    DistinctionItemGrant,
    GarmentMitigation,
    ItemCapabilityGrant,
    ItemTemplate,
    TemplateSlot,
)
from world.locations.constants import StatKey
from world.magic.models import Gift
from world.mechanics.constants import STAT_CATEGORY_NAME
from world.mechanics.models import ModifierTarget
from world.relationships.models import RelationshipTier
from world.seeds.default_rows.building import change_values
from world.seeds.default_rows.people_rows import LYCAN_GIFT
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    ChangeSpec,
    DefaultSpec,
    FillSpec,
    Relation,
    RowSpec,
)
from world.seeds.relationship_scale import TIER_LADDER
from world.seeds.worship_content import CEREMONY_CHECK_CATEGORY, CEREMONY_CHECK_TYPE
from world.species.sun_constants import SUN_ALLERGY_SLUG, SUN_BANE_SLUG
from world.vitals.models import VitalsConsequenceConfig


def _relationship_tiers() -> list[DefaultSpec]:
    return [
        RowSpec(
            group="Relationship tiers",
            label=f"Tier {number}: from a depth of {depth}, {bonus:+} beside them",
            model=RelationshipTier,
            lookup={"tier_number": number},
            fields={
                "tier_number": number,
                "name": f"{PLACEHOLDER} relationship tier {number}",
                "depth_threshold": depth,
                "combat_bonus": bonus,
            },
        )
        for number, _name, depth, bonus in TIER_LADDER
    ]


# ------------------------------------------------------------------------- items


def _item(group: str, name: str, *relations: Relation, **settings: object) -> RowSpec:
    return RowSpec(
        group=group,
        label=f"{name} (item)",
        model=ItemTemplate,
        lookup={"name": name},
        fields={"name": name, **settings},
        relations=relations,
    )


def _slot(group: str, item: str, place: BodyRegion, layer: EquipmentLayer) -> RowSpec:
    """One place on the body where ``item`` is worn or held."""
    where = {"body_region": place, "equipment_layer": layer}
    return RowSpec(
        group=group,
        label=f"{item}: {place.label}",
        model=TemplateSlot,
        lookup={"template__name": item, **where},
        fields=where,
        relations=(Relation("template", ItemTemplate, {"name": item}),),
    )


_HANDS = (BodyRegion.LEFT_HAND, BodyRegion.RIGHT_HAND)
#: By Gift: the weapon its holder is born with, and where on the body it is. One each, because
#: a character who holds two Gifts of one weapon would get a second pair they cannot wear.
_NATURAL_WEAPONS = (
    ("Savage's Gift", "Khati claws", _HANDS),
    ("Backbone", "Leoi claws", _HANDS),
    ("Talon", "Cinderi claws", _HANDS),
    (LYCAN_GIFT, "Lycan claws", _HANDS),
    (f"{PLACEHOLDER} vampire gift with the blood hunger", "Vampire fangs", (BodyRegion.FACE,)),
)


def _claws_and_fangs() -> list[DefaultSpec]:
    group = "Claws and fangs"
    specs: list[DefaultSpec] = []
    for gift, says, places in _NATURAL_WEAPONS:
        weapon = f"{PLACEHOLDER} {says}"
        template = {"name": weapon}
        specs.append(
            _item(
                group,
                weapon,
                Relation("weapon_damage_type", DamageType, {"name": "Physical"}),
                gear_archetype=GearArchetype.UNARMED,
                item_level=1,
            )
        )
        specs += [_slot(group, weapon, place, EquipmentLayer.SKIN) for place in places]
        specs.append(
            FillSpec(
                group=group,
                label=f"{gift} gives {weapon}",
                model=Gift,
                lookup={"name": gift},
                column="natural_weapon_template",
                target=Relation("natural_weapon_template", ItemTemplate, template),
            )
        )
    return specs


#: What a species the sun harms starts with (#6272): the item, its kind, where it goes, and how
#: much sun it stops beside the 1 each covered place stops. Noon is 10, and each item alone
#: comes to 8: a vampire under it takes no damage at first, and one under the two never does.
#: The parasol is in the left hand, so the right is free for a blade.
_SUN_GEAR = (
    ("Black Parasol", GearArchetype.OTHER, (BodyRegion.LEFT_HAND,), EquipmentLayer.BASE, 7),
    (
        "Black Hooded Cloak",
        GearArchetype.CLOTHING,
        (BodyRegion.HEAD, BodyRegion.SHOULDERS, BodyRegion.BACK),
        EquipmentLayer.OUTER,
        5,
    ),
)


def _sun_gear() -> list[DefaultSpec]:
    group = "Parasol and hooded cloak"
    specs: list[DefaultSpec] = []
    for name, archetype, places, layer, sun in _SUN_GEAR:
        item = Relation("item_template", ItemTemplate, {"name": name})
        description = f"{PLACEHOLDER} It keeps the sun off."
        specs.append(_item(group, name, gear_archetype=archetype, description=description))
        specs += [_slot(group, name, place, layer) for place in places]
        specs.append(
            RowSpec(
                group=group,
                label=f"{name}: keeps off {sun} of the sun",
                model=GarmentMitigation,
                lookup={"item_template__name": name, "stat_key": StatKey.SUN},
                fields={"stat_key": StatKey.SUN, "value": sun},
                relations=(item,),
            )
        )
        specs += [
            RowSpec(
                group=group,
                label=f"The sunlight {says} comes with the {name}",
                model=DistinctionItemGrant,
                lookup={"distinction__slug": slug, "item_template__name": name},
                relations=(Relation("distinction", Distinction, {"slug": slug}), item),
            )
            for says, slug in (("bane", SUN_BANE_SLUG), ("allergy", SUN_ALLERGY_SLUG))
        ]
    return specs


#: Each tool and the capability it gives, which the challenges it helps with already ask for.
_TOOLS = {
    "torch": "generation",
    "crowbar": "force",
    "lockpicks": "precision",
    "rope": "traversal",
    "grappling hook": "traversal",
}
_TOOL_VALUE = 6


def _tools() -> list[DefaultSpec]:
    group = "Tools"
    specs: list[DefaultSpec] = []
    for says, capability in _TOOLS.items():
        tool = f"{PLACEHOLDER} {says}"
        specs += [
            _item(group, tool),
            RowSpec(
                group=group,
                label=f"{tool}: {capability} {_TOOL_VALUE}",
                model=ItemCapabilityGrant,
                lookup={"item_template__name": tool, "capability__name": capability},
                fields={"value": _TOOL_VALUE},
                relations=(
                    Relation("item_template", ItemTemplate, {"name": tool}),
                    Relation("capability", CapabilityType, {"name": capability}),
                ),
            ),
        ]
    return specs


# -------------------------------------------------------------- character creation


def _creation_wording() -> list[DefaultSpec]:
    group = "Creation wording"
    specs: list[DefaultSpec] = []
    for key, old, new in (
        ("heritage_heading", "Your Heritage", "Heritage"),
        ("heritage_beginnings_heading", "Your Beginnings", "Beginnings"),
    ):
        specs += change_values(group, CGExplanation, {"key": key}, key, {"text": (old, new)})
    specs += [
        RowSpec(
            group=group,
            label=f"{key}, blank",
            model=CGExplanation,
            lookup={"key": key},
            fields={"key": key},
        )
        for key in PERSONALIZATION_COPY_KEYS
    ]
    specs.append(
        RowSpec(
            group=group,
            label="the Feedback button at the foot of each step (blank takes it away)",
            model=CGExplanation,
            lookup={"key": "feedback_link"},
            fields={
                "key": "feedback_link",
                "text": "Feedback",
                "help_text": "The button at the foot of every step. Blank takes it away.",
            },
        )
    )
    return specs


# ------------------------------------------------------------ conditions and checks

_HARMFUL = (
    "Disarmed",
    "Exposed",
    "Flanked",
    "Off-Balance",
    "Prone",
    "Vulnerable",
    "Berserk",
    "Angry",
    "Disgraced",
    "Embarrassed",
    "Enraged",
    "Flustered",
    "Humiliated",
    "Irritated",
    "Shamed",
    "Upset",
)


def _harmful_conditions() -> list[DefaultSpec]:
    return [
        spec
        for name in _HARMFUL
        for spec in change_values(
            "Harmful conditions",
            ConditionTemplate,
            {"name": name},
            name,
            {"is_negative": (False, True)},
        )
    ]


def _ceremony_rites() -> list[DefaultSpec]:
    return [
        ChangeSpec(
            group=CEREMONY_CHECK_TYPE,
            label=f"{CEREMONY_CHECK_TYPE}: category {CEREMONY_CHECK_CATEGORY}",
            model=CheckType,
            lookup={"name": CEREMONY_CHECK_TYPE},
            old={"category__name": "Social"},
            targets=(Relation("category", CheckCategory, {"name": CEREMONY_CHECK_CATEGORY}),),
        )
    ]


# ----------------------------------------------------------------- stored numbers

#: By settings page: what the page is called, and each column's old number and new one. The
#: columns held a level and now hold the levels above the scene's own (#5139), so each number
#: is one too high.
_LEVELS = (
    (
        VitalsConsequenceConfig,
        "Survival settings",
        {
            "knockout_base_difficulty_level": (1, 0),
            "death_base_difficulty_level": (2, 1),
            "wound_base_difficulty_level": (1, 0),
            "wake_base_difficulty_level": (1, 0),
        },
    ),
    (FleeConfig, "Flee settings", {"base_difficulty_level": (1, 0)}),
    (DreamPerilConfig, "Dream peril settings", {"resist_difficulty_level": (1, 0)}),
)


def _stored_levels() -> list[DefaultSpec]:
    return [
        spec
        for model, page, values in _LEVELS
        for spec in change_values("Stored difficulty levels", model, {"pk": 1}, page, values)
    ]


def _on_card(slug: str, target: str, category: str) -> Mapping[str, object]:
    return {
        "distinction__slug": slug,
        "target__name": target,
        "target__category__name": category,
    }


def _card_effects() -> list[DefaultSpec]:
    group = "Card effects"
    return [
        ChangeSpec(
            group=group,
            label="Center of Attention: stealth is a check, not a stat",
            model=DistinctionEffect,
            lookup=_on_card("center-of-attention", "stealth", STAT_CATEGORY_NAME),
            old={
                "target__name": "stealth",
                # Last, so that the page shows the category.
                "target__category__name": STAT_CATEGORY_NAME,
            },
            targets=(
                Relation("target", ModifierTarget, {"category__name": "check", "name": "stealth"}),
            ),
        ),
        *change_values(
            group,
            DistinctionEffect,
            _on_card("attractive", "allure", "roll_modifier"),
            "Attractive, allure",
            {"value_per_rank": (2, 5)},
        ),
    ]


#: By skill: the name its bonus row was made with, before the skill was renamed.
_OLD_BONUS_NAMES = {"Incantation": "evocation", "Fascination": "provocation"}


def _bonus_line(skill: str) -> str:
    """What ``ensure_skill_target`` writes on the bonus row of ``skill``."""
    return f"Bonuses and penalties to the {skill} skill."


def _renamed_skills() -> list[DefaultSpec]:
    return [
        spec
        for skill, old in _OLD_BONUS_NAMES.items()
        for spec in change_values(
            "Renamed skills",
            ModifierTarget,
            {"target_trait__name": skill},
            f"Bonus row of {skill}",
            {
                "name": (old, skill.lower()),
                "description": (_bonus_line(old.title()), _bonus_line(skill)),
            },
        )
    ]


def setting_rows() -> list[DefaultSpec]:
    """Every write of the small groups."""
    return [
        *_relationship_tiers(),
        *_claws_and_fangs(),
        *_sun_gear(),
        *_tools(),
        *_creation_wording(),
        *_harmful_conditions(),
        *_ceremony_rites(),
        *_stored_levels(),
        *_card_effects(),
        *_renamed_skills(),
    ]
