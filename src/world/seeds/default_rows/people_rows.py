"""What the sun, hunger and the moon do to some species, and NPCs' social actions (#5662).

The code finds sunlight and hunger by a tag on a distinction, and the moon by the condition a
lycan's gift gives. Production held none of them, so no vampire minded the sun and no lycan
minded the moon. Every number is a starting point for the owner to tune.
"""

from __future__ import annotations

from dataclasses import dataclass

from actions.models import ActionTemplate
from world.checks.models import CheckType
from world.conditions.berserk_content import BERSERK_SEED_TEMPLATE_NAME
from world.conditions.constants import ControlLossFiresOn, DurationType
from world.conditions.models import ControlLossBand, ControlLossTrigger
from world.consent.models import SocialConsentCategory
from world.distinctions.models import Distinction, DistinctionCategory, DistinctionTag
from world.magic.constants import GiftKind
from world.magic.models import Gift
from world.magic.models.appetites import AppetitePeriod, AppetiteUpkeep
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    PARTIAL,
    SUCCESS,
    outcome,
)
from world.seeds.default_rows.condition_building import by_check, by_condition, category, condition
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    DefaultSpec,
    FillSpec,
    LinkSpec,
    Relation,
    RowSpec,
)
from world.species.appetites import APPETITE_BLOOD_SLUG, APPETITE_BLOOD_TAG
from world.species.models import Species, SpeciesGiftGrant
from world.species.moon_provisioning import LEGACY_MOON_CONTROL_CHECK_NAME, SEED_LYCAN_SPECIES_NAME
from world.species.sun_constants import (
    SUN_ALLERGY_CG_COST,
    SUN_ALLERGY_SLUG,
    SUN_ALLERGY_TAG,
    SUN_BANE_CG_COST,
    SUN_BANE_SLUG,
    SUN_BANE_TAG,
)

LYCAN_BLOOD = f"{PLACEHOLDER} lycan moved by the moon"
LYCAN_GIFT = f"{PLACEHOLDER} lycan gift with the moon's pull"
_INSTINCT = "Instinct"


@dataclass(frozen=True)
class _Drawback:
    """A distinction the code finds by its tag."""

    slug: str
    tag: str
    name: str
    #: Points a player gets back for taking it. A species that carries it gives none.
    cost: int = 0


_BANE = _Drawback(SUN_BANE_SLUG, SUN_BANE_TAG, "sunlight bane", SUN_BANE_CG_COST)
_ALLERGY = _Drawback(SUN_ALLERGY_SLUG, SUN_ALLERGY_TAG, "sunlight allergy", SUN_ALLERGY_CG_COST)
_HUNGER = _Drawback(APPETITE_BLOOD_SLUG, APPETITE_BLOOD_TAG, "blood hunger")
#: Which species carry which. A grant holds one distinction, so each is a gift of its own.
_CARRIED = (
    ("Vampire", _BANE),
    ("Vampire", _HUNGER),
    ("Dhampir", _ALLERGY),
    ("Dhampir", _HUNGER),
    ("Nox'alfar", _ALLERGY),
)


def _drawback(group: str, drawback: _Drawback) -> list[DefaultSpec]:
    """The distinction, its tag, and the link between them the code reads."""
    slug, tag = {"slug": drawback.slug}, {"slug": drawback.tag}
    name = f"{PLACEHOLDER} {drawback.name}"
    return [
        RowSpec(
            group=group,
            label=f"{name} (distinction tag)",
            model=DistinctionTag,
            lookup=tag,
            fields={**tag, "name": name},
        ),
        RowSpec(
            group=group,
            label=f"{name} (distinction)",
            model=Distinction,
            lookup=slug,
            fields={**slug, "name": name, "cost_per_rank": drawback.cost, "max_rank": 1},
            relations=(Relation("category", DistinctionCategory, {"slug": "physical"}),),
        ),
        LinkSpec(
            group=group,
            label=f"{name}: its tag",
            model=Distinction,
            lookup=slug,
            target=Relation("tags", DistinctionTag, tag),
            on_link=Distinction.drop_cached_tags,
        ),
    ]


def _species_gift(
    group: str, species: str, name: str, *drawbacks: Relation, inheritable: bool = True
) -> list[DefaultSpec]:
    """A minor gift a species gives its members, and what comes with it."""
    gift = {"name": name}
    return [
        RowSpec(
            group=group,
            label=f"{name} (minor gift)",
            model=Gift,
            lookup=gift,
            fields={**gift, "kind": GiftKind.MINOR},
        ),
        RowSpec(
            group=group,
            label=f"{species} gives {name}",
            model=SpeciesGiftGrant,
            lookup={"species__name": species, "gift__name": name},
            fields={"cg_point_cost": 0, "inheritable": inheritable},
            relations=(
                Relation("species", Species, {"name": species}),
                Relation("gift", Gift, gift),
                *drawbacks,
            ),
        ),
    ]


def _sunlight_and_hunger() -> list[DefaultSpec]:
    group = "Sunlight and hunger"
    specs: list[DefaultSpec] = []
    for drawback in (_BANE, _ALLERGY, _HUNGER):
        specs += _drawback(group, drawback)
    specs.append(
        LinkSpec(
            group=group,
            label="Nobody holds the sunlight bane and the sunlight allergy together",
            model=Distinction,
            lookup={"slug": _BANE.slug},
            target=Relation("mutually_exclusive_with", Distinction, {"slug": _ALLERGY.slug}),
        )
    )
    blood = {"slug": _HUNGER.slug}
    specs.append(
        RowSpec(
            group=group,
            label="Blood hunger takes 1 anima a week, down to 10 percent",
            model=AppetiteUpkeep,
            lookup={"distinction__slug": _HUNGER.slug},
            fields={"period": AppetitePeriod.WEEKLY, "amount": 1, "floor_percent": 10},
            relations=(Relation("distinction", Distinction, blood),),
        )
    )
    for species, drawback in _CARRIED:
        # Not inherited: a dhampir listed under Vampire would take the bane beside the allergy.
        specs += _species_gift(
            group,
            species,
            f"{PLACEHOLDER} {species.lower()} gift with the {drawback.name}",
            Relation("drawback_distinction", Distinction, {"slug": drawback.slug}),
            inheritable=False,
        )
    return specs


def _moon(facts: Facts) -> list[DefaultSpec]:
    """What the moon does to a lycan, with the numbers of ``moon_provisioning``."""
    group = "The Lycan's moon"
    moon = {"vulnerability__name": LYCAN_BLOOD, "fires_on": ControlLossFiresOn.MOON_PULL}
    check: dict[str, object] = (
        {"name": LEGACY_MOON_CONTROL_CHECK_NAME}
        if facts.moon_check is None
        else {"pk": facts.moon_check}
    )
    by_berserk = by_condition(BERSERK_SEED_TEMPLATE_NAME, "applies")
    rage = {"severity": 3, "duration_rounds": 3, "forces_form": True}
    return [
        category(group, _INSTINCT),
        condition(
            group,
            LYCAN_BLOOD,
            _INSTINCT,
            lasts=DurationType.PERMANENT,
            is_negative=False,
            can_be_dispelled=False,
        ),
        *_species_gift(
            group,
            SEED_LYCAN_SPECIES_NAME,
            LYCAN_GIFT,
            by_condition(LYCAN_BLOOD, "drawback_condition"),
        ),
        RowSpec(
            group=group,
            label="A moon pull of 6 or more rolls to hold control",
            model=ControlLossTrigger,
            lookup=moon,
            fields={
                "fires_on": ControlLossFiresOn.MOON_PULL,
                "min_moon_pull": 6,
                "base_difficulty_level": 1,
                "difficulty_per_pull_tenths": 10,
                "relief_per_level_tenths": 20,
                "relief_per_thread_level_tenths": 10,
                "relief_cap_tenths": 60,
                "exempt_from_level": 6,
                "impaired_willpower_drop": 10,
            },
            relations=(
                by_condition(LYCAN_BLOOD, "vulnerability"),
                Relation("check_type", CheckType, check),
                Relation("relief_gift", Gift, {"name": LYCAN_GIFT}),
            ),
        ),
        *(
            RowSpec(
                group=group,
                label=f"Moon pull, {tier}: {'Berserk and the battle form' if taken else 'nothing'}",
                model=ControlLossBand,
                lookup={
                    **{f"trigger__{column}": value for column, value in moon.items()},
                    "outcome__name": tier,
                },
                fields=rage if taken else {},
                relations=(
                    Relation("trigger", ControlLossTrigger, moon),
                    outcome(tier, "outcome"),
                    *((by_berserk,) if taken else ()),
                ),
            )
            for tier, taken in (
                (CRITICAL_FAILURE, True),
                (FAILURE, True),
                (PARTIAL, False),
                (SUCCESS, False),
                (CRITICAL, False),
            )
        ),
    ]


#: Settle has no key; the code finds it by what it does.
_SETTLE = {"settles_allegiance": True}
#: Every social action aimed at one character, and how the code finds it.
_AIMED_ACTIONS: tuple[tuple[str, dict[str, object]], ...] = (
    ("Blackmail", {"key": "blackmail"}),
    ("Boon", {"key": "boon"}),
    ("Calm", {"key": "restore_sense"}),
    ("Deceive", {"key": "deceive"}),
    ("Drain", {"key": "drain"}),
    ("Feed", {"key": "feed"}),
    ("Flirt", {"key": "flirt"}),
    ("Intimidate", {"key": "intimidate"}),
    ("Persuade", {"key": "persuade"}),
    ("Seduce", {"key": "seduce"}),
    ("Settle", _SETTLE),
    ("Taunt", {"key": "taunt"}),
)


def _npc_social_actions() -> list[DefaultSpec]:
    """A player character resists an NPC with Composure, as every defender does (ADR-4720)."""
    group = "NPC social actions"
    return [
        *(
            FillSpec(
                group=group,
                label=f"{action} is resisted with Composure",
                model=ActionTemplate,
                lookup=lookup,
                column="resist_check_type",
                target=by_check(("Composure", "Social"), "resist_check_type"),
            )
            for action, lookup in _AIMED_ACTIONS
        ),
        FillSpec(
            group=group,
            label="Settle asks for General consent",
            model=ActionTemplate,
            lookup=_SETTLE,
            column="consent_category",
            target=Relation("consent_category", SocialConsentCategory, {"key": "general"}),
        ),
    ]


def people_rows(facts: Facts) -> list[DefaultSpec]:
    """Sunlight, hunger, the moon, and NPCs' social actions."""
    return [*_sunlight_and_hunger(), *_moon(facts), *_npc_social_actions()]
