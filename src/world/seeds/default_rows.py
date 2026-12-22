"""The default rows the code reads, created for staff with one press (#5607, #5609).

Each row below has a name, a key or a tier the code finds it by, and its numbers are
fixed by a constant in the code or proposed in the authoring guide. Before #5607 staff
typed about 80 of them into admin by hand. ``missing_default_rows`` lists what the
database lacks and ``create_missing_default_rows`` does exactly that and nothing else.

**Three kinds of write, each one a spec** (#5609). A ``RowSpec`` creates a row that is
missing. A ``FillSpec`` fills one column of a row that exists, only while that column is
null or blank. A ``LinkSpec`` adds one many-to-many link that is missing. Each is found by
its natural key (``lookup``) with the case of its text ignored, as the readers of the check
outcome names do: a tier staff spelled "Spectacular success" is the tier the code reads, and
the press does not add a second beside it.

**The writer never changes what staff wrote.** A row that exists is never rewritten: its
filled columns stay as they are, whatever they hold. A link is added and never removed. The
module calls no ``update_or_create``, no ``update``, no ``delete`` and no helper that
corrects a row: ``world.traits.services.ensure_canonical_check_outcome``, for example,
moves a drifted tier back to its level, so it is not used here. The one ``save`` of a row
that exists writes a blank column of it (``_fill``). Two rows bring others with them: a new
skill its bonus row (``_skill_bonus_target``), and a new anima ritual teacher the offer, pool
and outcomes the lesson reads (``_anima_ritual_lesson``). Production
holds rows staff have edited, and overwriting one is the worst thing this page could do. A
row staff deleted on purpose comes back on the next press, and the page lists it first.

A fill, a link or a row whose target is missing is listed as blocked, names the row it waits
on and is skipped; the next press does it once the row exists. Required text is the word
``PLACEHOLDER``, text that may be blank stays blank, and no prose is written.

This is the same shape as ``world.mechanics.lever_rows`` (#5581), which stays where it is.
The page is ``web.admin.default_rows_views``; the Required content line is
``default-rows``.

Left out on purpose: rows whose numbers would change a row that exists (the affinity
columns, kindled strength tiers, affinity conversion rates), rows that need a name,
description or choice from the owner, rows the code creates itself on first read at the
number the press would set (the thread perk config, the check scale config, the technique
tier budgets), and the ``opens_dreamside`` property, whose category neither the code nor
the issue names.

One singleton is on the page although the code creates it on first read: the corruption
config. ``get_corruption_config`` creates it at the model's default of 50 the first time it
is read, and the press sets 60 only while no row at pk 1 exists yet. Once the row exists,
whoever made it, the press leaves it alone.

The Abyssal kindling rows are the one group read from the database: they name the Abyssal
resonances that exist, so ``default_specs`` builds them each time.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.db import DatabaseError, models, transaction
from django.utils import timezone

from actions.constants import ActionCategory
from actions.models import ConsequencePool, ConsequencePoolEntry
from core.identity_map import CacheGuard
from evennia_extensions.cached_property import pop_cached_rows
from world.achievements.models import StatDefinition
from world.areas.positioning.barrier_content import (
    BARRIER_DURABILITY_PROPERTY_NAME,
    DEFAULT_DURABILITY_SAMPLE_LEVEL,
    PHYSICAL_PROPERTY_CATEGORY_NAME,
)
from world.checks.constants import EffectType, ModifierLane
from world.checks.models import Consequence, ConsequenceEffect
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
from world.contributors.models import CreditedContent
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
    ModifierTarget,
    Property,
    PropertyCategory,
    PropertyDurability,
)
from world.mechanics.property_reader import forget_listed_properties
from world.mechanics.services import ensure_skill_target
from world.missions.models import MissionTheme
from world.npc_services.constants import OfferKind
from world.npc_services.models import AnimaRitualOfferDetails, NPCRole, NPCServiceOffer
from world.quirks.models import QuirkConfig
from world.seeds.modifier_values import TAPER_FLOOR, TAPER_RATIO, taper_kinds_by_lane
from world.skills.models import Skill
from world.stories.constants import DEFAULT_RISK_CALIBRATIONS
from world.stories.models import RiskCalibration
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.models import CheckOutcome, Trait, TraitCategory, TraitType

if TYPE_CHECKING:
    from world.contributors.models import ContentContributor

_PARTIAL = "Partial Success"
_SUCCESS = "Success"
_CRITICAL = "Critical Success"
_FAILURE = "Failure"
_CRITICAL_FAILURE = "Critical Failure"
#: The text a required field gets when the press must fill it and the owner has not written it.
PLACEHOLDER = "PLACEHOLDER"


@dataclass(frozen=True)
class Relation:
    """A row another row points at, found by the target's natural key.

    ``field`` is the column of the row that holds the pointer: a foreign key on a ``RowSpec``
    or a ``FillSpec``, the many-to-many field on a ``LinkSpec``.
    """

    field: str
    model: type[models.Model]
    lookup: Mapping[str, object]


@dataclass(frozen=True)
class Copy:
    """Columns a new row copies from a row that exists, found by its natural key."""

    model: type[models.Model]
    lookup: Mapping[str, object]
    columns: tuple[str, ...]


@dataclass(frozen=True)
class _Spec:
    """What every spec says: where it is listed and which row it is about.

    ``lookup`` is the natural key as a filter. A row is missing when no row of ``model``
    matches it. Every spec of one model that names the same lookup fields reads the same
    query.
    """

    group: str
    label: str
    model: type[models.Model]
    lookup: Mapping[str, object]
    #: What the page calls this kind of write.
    action: ClassVar[str] = ""


@dataclass(frozen=True)
class RowSpec(_Spec):
    """A row to create: ``fields`` are the columns it is written with, ``relations`` its
    foreign keys, which are found when the row is created.

    ``copies`` names a row whose columns the new row takes. ``mirrored`` is for a lookup of
    two values that may be stored either way round (a pair of substances). ``after_create``
    makes the rows that must come with this one and returns them; it is given the credit
    fields the new row got and the press's ``CacheGuard``, to keep any existing row it changes.
    """

    action: ClassVar[str] = "Create"
    fields: Mapping[str, object] = field(default_factory=dict)
    relations: tuple[Relation, ...] = ()
    copies: Copy | None = None
    mirrored: bool = False
    after_create: (
        Callable[[models.Model, dict[str, object], CacheGuard], list[models.Model]] | None
    ) = None


@dataclass(frozen=True)
class FillSpec(_Spec):
    """One column of a row that exists, filled while it is null or blank (#5609).

    The column takes ``value``, or the row ``target`` points at when it is a foreign key. A
    row whose column holds anything is left as it is.
    """

    action: ClassVar[str] = "Fill blank"
    column: str
    value: object = None
    target: Relation | None = None

    def __post_init__(self) -> None:
        if (self.target is None) == (self.value is None):
            msg = f"{self.label}: a fill takes exactly one of a value and a target."
            raise ValueError(msg)


@dataclass(frozen=True)
class LinkSpec(_Spec):
    """One many-to-many link a row lacks (#5609): ``target.field`` is the field on the row,
    ``target`` the row it should link to. A link is added and never removed.

    ``capped_by`` names a column holding the most links the row may have; a row at its
    cap gets none (a Path holds no more stats than its stage number). ``on_link`` drops the
    caches the row keeps of the field, which a many-to-many write does not.
    """

    action: ClassVar[str] = "Add link"
    target: Relation
    capped_by: str = ""
    on_link: Callable[[models.Model], None] | None = None


DefaultSpec = RowSpec | FillSpec | LinkSpec


@dataclass(frozen=True)
class MissingDefaultRow:
    """One write the database lacks: a row, a blank column or a link."""

    spec: DefaultSpec
    #: What the write waits on when a row it needs is missing and nothing here would create
    #: it; empty when the press can do it.
    blocked_by: str = ""

    @property
    def model_name(self) -> str:
        """The kind of row, for the page. A template cannot read ``spec.model._meta``, and
        calling ``spec.model`` there would build an instance, so this one stays."""
        return str(self.spec.model._meta.verbose_name)  # noqa: SLF001 - Django's model options

    @property
    def action(self) -> str:
        """What the press does: create, fill a blank or add a link."""
        return self.spec.action

    @property
    def waits_on_content(self) -> bool:
        """A fill or a link that waits on a row staff have not written yet.

        A row to create is the press's own work, so its missing target is a defect in the
        list. A fill or link points at content the owner authors (a condition, a Path), and
        is done on the press after the row exists.
        """
        return bool(self.blocked_by) and not isinstance(self.spec, RowSpec)


@dataclass(frozen=True)
class RefusedRow:
    """A write the press did not make because the row's own validation refused it."""

    group: str
    label: str
    reason: str


@dataclass(frozen=True)
class FilledColumn:
    """A blank column the press filled."""

    group: str
    row: models.Model
    column: str


@dataclass(frozen=True)
class AddedLink:
    """A many-to-many link the press added."""

    group: str
    row: models.Model
    field: str
    target: models.Model


@dataclass
class DefaultRowsCreated:
    """What one press did."""

    rows: list[models.Model] = field(default_factory=list)
    filled: list[FilledColumn] = field(default_factory=list)
    linked: list[AddedLink] = field(default_factory=list)
    #: Writes left undone because a row they need does not exist.
    blocked: list[MissingDefaultRow] = field(default_factory=list)
    refused: list[RefusedRow] = field(default_factory=list)
    #: How many writes each group got (rows, fills and links), in the order listed.
    per_group: dict[str, int] = field(default_factory=dict)

    @property
    def changed(self) -> int:
        """Rows created, columns filled and links added."""
        return len(self.rows) + len(self.filled) + len(self.linked)


# ---------------------------------------------------------------------------
# The rows
# ---------------------------------------------------------------------------


def _outcome(name: str) -> Relation:
    return Relation("outcome_tier", CheckOutcome, {"name": name})


def _tier_awards(
    group: str,
    model: type[models.Model],
    column: str,
    values: Mapping[str, object],
    label: str,
) -> list[RowSpec]:
    """One row per tier in ``values`` (a tier name to the column's value)."""
    return [
        RowSpec(
            group=group,
            label=f"{tier}: {label} {value}",
            model=model,
            lookup={"outcome_tier__name": tier},
            fields={column: value},
            relations=(_outcome(tier),),
        )
        for tier, value in values.items()
    ]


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
    "delighted": ("Intoxicated", "Smitten", "Inspired", "Unbound"),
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


def _forget_condition_properties(condition: models.Model) -> None:
    """Drop the list of properties a condition caches, as a many-to-many write does not."""
    forget_listed_properties(condition)


def _forget_path_stats(path: models.Model) -> None:
    """Drop the stats a Path remembers, on every copy of the row and again on commit."""
    pop_cached_rows(Path, path.pk, "cached_stats")


def _feeling_properties() -> list[DefaultSpec]:
    group = "Feeling properties"
    category = Relation("category", PropertyCategory, {"name": FEELINGS_CATEGORY_NAME})
    harmful = dict.fromkeys(
        condition for feeling in _HARMFUL_FEELINGS for condition in _FEELING_CONDITIONS[feeling]
    )
    conditions = {**_FEELING_CONDITIONS, HARMFUL_PROPERTY_NAME: tuple(harmful)}
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{FEELINGS_CATEGORY_NAME} (property category)",
            model=PropertyCategory,
            lookup={"name": FEELINGS_CATEGORY_NAME},
            fields={"name": FEELINGS_CATEGORY_NAME},
        )
    ]
    specs += [
        RowSpec(
            group=group,
            label=name,
            model=Property,
            lookup={"name": name},
            fields={"name": name},
            relations=(category,),
        )
        for name in conditions
    ]
    specs += [
        LinkSpec(
            group=group,
            label=f"{name} on {condition}",
            model=ConditionTemplate,
            lookup={"name": condition},
            target=Relation("properties", Property, {"name": name}),
            on_link=_forget_condition_properties,
        )
        for name, carriers in conditions.items()
        for condition in carriers
    ]
    return specs


def _skill_bonus_target(
    skill: models.Model, credit: dict[str, object], guard: CacheGuard
) -> list[models.Model]:
    """The bonus row a new skill takes, flagged styleable and credited when this press made it.

    ``ensure_skill_target`` is what the Skill admin's save calls. It may take over a row that
    already exists, and a row that existed is left as it is (#5609). A same-name row it takes
    over is kept in ``guard``, so a press that fails puts the cached row back.
    """
    guard.keep(*ModifierTarget.objects.filter(name__iexact=skill.name.lower().replace(" ", "_")))
    held = set(ModifierTarget.objects.values_list("pk", flat=True))
    target = ensure_skill_target(skill)
    if target is None or target.pk in held:
        return []
    target.is_styleable = True
    for name, value in credit.items():
        setattr(target, name, value)
    target.save(update_fields=["is_styleable", *credit])
    return [target]


#: Each magic skill with the affinity whose resonance it adds to.
_MAGIC_SKILLS = (
    ("Villainy", AFFINITY_ABYSSAL),
    ("Heroism", AFFINITY_CELESTIAL),
    ("Reflection", AFFINITY_PRIMAL),
)


def _magic_skills() -> list[DefaultSpec]:
    group = "Magic skills"
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{name} (skill)",
            model=Skill,
            lookup={"name": name},
            fields={"name": name, "trait_type": TraitType.SKILL, "category": TraitCategory.MAGIC},
            after_create=_skill_bonus_target,
        )
        for name, _ in _MAGIC_SKILLS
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
            mirrored=True,
            fields={"kind": kind},
            relations=(
                Relation("substance_a", Substance, {"name": first}),
                Relation("substance_b", Substance, {"name": second}),
            ),
        )
        for first, second, kind in _SUBSTANCE_PAIRS
    ]
    return specs


#: The gifts that exist, each with the substance it works through.
_NAMED_GIFT_SUBSTANCES = (
    ("Pyromancy", "fire"),
    ("Cryomancy", "ice"),
    ("Geomancy", "stone"),
    ("Hemomancy", "blood"),
    ("Necromancy", "the dead"),
)
#: A major gift for every other substance, named on the substance.
_MANCY_GIFTS = (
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


def _mancy_gifts() -> list[DefaultSpec]:
    group = "Gifts with -mancy names"
    specs: list[DefaultSpec] = [
        FillSpec(
            group=group,
            label=f"{gift} works through {substance}",
            model=Gift,
            lookup={"name": gift},
            column="substance",
            target=Relation("substance", Substance, {"name": substance}),
        )
        for gift, substance in _NAMED_GIFT_SUBSTANCES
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
        for name, substance in _MANCY_GIFTS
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


def _abyssal_kindling(resonances: Sequence[str]) -> list[DefaultSpec]:
    group = "Abyssal kindling"
    harm = Relation("harm_property", Property, {"name": HARMFUL_PROPERTY_NAME})
    # The situation takes its strength from the source, so no strength is written.
    situation = Situation.TARGET_IN_STATE_THEY_CAUSED
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{situation.value} on {name}",
            model=KindlingSituation,
            lookup={"situation": situation, "resonance__name": name},
            fields={"situation": situation},
            relations=(Relation("resonance", Resonance, {"name": name}),),
        )
        for name in resonances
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
_PATH_WIRING = (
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
        for path, category, _ in _PATH_WIRING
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
        for path, _, stat in _PATH_WIRING
    ]
    return specs


#: Fury depths with what each surrenders, how hard its control roll is and its Berserk severity.
_FURY_TIERS = ((1, 3, 0, 0), (2, 6, 1, 0), (3, 10, 2, 1))
_DAMAGE_TYPES = ("Water", "Blood", "Deathly")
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
        for name in _DAMAGE_TYPES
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


def _anima_ritual_lesson(
    role: models.Model, credit: dict[str, object], guard: CacheGuard
) -> list[models.Model]:
    """The offer, outcome pool and outcomes a new anima ritual teacher needs (#5603).

    A failed roll leaves a cosmetic Mage Scar of the lowest tier, which holds nothing back.
    A critical success gets an outcome with no effect: the bonus is staff's to choose. A pool
    left over from a teacher staff deleted is used again, whatever it holds now.
    """
    guard.watch_created(
        NPCServiceOffer,
        AnimaRitualOfferDetails,
        ConsequencePool,
        ConsequencePoolEntry,
        Consequence,
        ConsequenceEffect,
    )
    offer = NPCServiceOffer.objects.create(
        role=role,
        kind=OfferKind.ANIMA_RITUAL,
        label=f"{PLACEHOLDER} learn an anima ritual",
        check_difficulty_level=1,
    )
    made: list[models.Model] = [offer]
    pool_name = f"{PLACEHOLDER} anima ritual lesson"
    pool = _find(ConsequencePool, {"name": pool_name})
    if pool is None:
        pool = ConsequencePool.objects.create(name=pool_name, **credit)
        made.append(pool)
        for name in (_CRITICAL_FAILURE, _FAILURE, _CRITICAL):
            tier = _find(CheckOutcome, {"name": name})
            if tier is None:
                continue
            outcome = Consequence.objects.create(
                outcome_tier=tier, label=f"{PLACEHOLDER} lesson: {name}", **credit
            )
            entry = ConsequencePoolEntry.objects.create(pool=pool, consequence=outcome)
            made += [outcome, entry]
            if name != _CRITICAL:
                scar = ConsequenceEffect.objects.create(
                    consequence=outcome,
                    effect_type=EffectType.MAGICAL_SCARS,
                    condition_severity=1,
                    scar_is_cosmetic=True,
                    **credit,
                )
                made.append(scar)
    made.append(AnimaRitualOfferDetails.objects.create(offer=offer, consequence_pool=pool))
    return made


def _anima_ritual_teacher() -> list[DefaultSpec]:
    """The role that teaches the first anima ritual, found by the kind of its offer, so one
    staff renamed is still the teacher. No NPC is placed: that is what players would see."""
    name = f"{PLACEHOLDER} anima ritual teacher"
    return [
        RowSpec(
            group="Anima ritual teacher",
            label="NPC role with its offer, outcome pool and outcomes",
            model=NPCRole,
            lookup={"offers__kind": OfferKind.ANIMA_RITUAL.value},
            fields={"name": name},
            after_create=_anima_ritual_lesson,
        )
    ]


def _build_default_rows(abyssal_resonances: Sequence[str] = ()) -> tuple[DefaultSpec, ...]:
    """Every default write, in the order a press makes them: what a write needs comes first.

    ``abyssal_resonances`` are the names of the Abyssal resonances that exist, which the
    Abyssal kindling rows are made for."""
    rows: list[DefaultSpec] = []
    rows += _check_outcomes()
    rows += _opponent_tiers()
    rows += _capability_types()
    rows += _modifier_tapers()
    rows += _tier_awards(
        "Kindled deed awards",
        KindledDeedAward,
        "amount",
        {_PARTIAL: 2, _SUCCESS: 4, _CRITICAL: 6},
        "earns",
    )
    rows += _tier_awards(
        "Anima ritual resonance awards",
        AnimaRitualResonanceAward,
        "amount",
        {_PARTIAL: 1, _SUCCESS: 3, _CRITICAL: 5},
        "earns",
    )
    rows += _tier_awards(
        "Rally kindling strengths",
        RallyKindlingStrength,
        "strength",
        {_PARTIAL: 1, _SUCCESS: 2, _CRITICAL: 3},
        "strength",
    )
    rows += _tier_awards(
        "Fury degree shares",
        FuryDegreeShare,
        "intensity_percent",
        {_PARTIAL: 50, _SUCCESS: 100, _CRITICAL: 150},
        "percent",
    )
    rows.append(
        RowSpec(
            group="Corruption config",
            label="Full corruption from share 60",
            model=CorruptionConfig,
            # ``get_corruption_config`` creates the singleton at pk 1.
            lookup={"pk": 1},
            fields={"pk": 1, "full_corruption_from_share": 60},
        )
    )
    rows += _tier_awards(
        "Sineating outcome awards",
        SineatingOutcomeAward,
        "earned_share",
        {
            _CRITICAL_FAILURE: Decimal("0.00"),
            _FAILURE: Decimal("0.25"),
            _PARTIAL: Decimal("0.50"),
            _SUCCESS: Decimal("1.00"),
            _CRITICAL: Decimal("1.50"),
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
            relations=(_outcome(tier),),
        )
        for tier, gain, worth in (
            (_CRITICAL_FAILURE, 0, 100),
            (_FAILURE, 0, 100),
            (_PARTIAL, 0, 100),
            (_SUCCESS, 25, 130),
            (_CRITICAL, 50, 160),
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
    rows += _tier_awards(
        "Lesson outcome awards",
        LessonOutcomeAward,
        "bonus_development_points",
        {_CRITICAL_FAILURE: 0, _FAILURE: 0, _PARTIAL: 0, _SUCCESS: 12, _CRITICAL: 20},
        "development points",
    )
    rows += _stat_definitions()
    rows += _properties()
    rows += _feeling_properties()
    rows += _magic_skills()
    rows += _substances()
    rows += _mancy_gifts()
    rows += _resonance_feelings()
    rows += _abyssal_kindling(abyssal_resonances)
    rows += _path_wiring()
    rows += _fury_dismay_and_damage()
    rows += _mission_themes()
    rows += _anima_ritual_teacher()
    return tuple(rows)


#: Every default write that needs no row read from the database. The Abyssal kindling rows
#: name the Abyssal resonances, so ``default_specs`` adds them.
DEFAULT_ROWS: tuple[DefaultSpec, ...] = _build_default_rows()


def default_specs() -> tuple[DefaultSpec, ...]:
    """``DEFAULT_ROWS`` with the Abyssal kindling rows for the Abyssal resonances that exist."""
    names = (
        Resonance.objects.filter(affinity__name=AFFINITY_ABYSSAL)
        .order_by("name")
        .values_list("name", flat=True)
    )
    return _build_default_rows(tuple(names))


# ---------------------------------------------------------------------------
# Reading what is missing
# ---------------------------------------------------------------------------

_Key = tuple[object, ...]


def _folded(key: _Key) -> _Key:
    """``key`` with the case of its text ignored."""
    return tuple(part.casefold() if isinstance(part, str) else part for part in key)


def _filter_of(lookup: Mapping[str, object]) -> dict[str, object]:
    """``lookup`` as a filter that ignores the case of its text."""
    return {
        f"{name}__iexact" if isinstance(value, str) else name: value
        for name, value in lookup.items()
    }


def _ident(model: type[models.Model], lookup: Mapping[str, object]) -> tuple[object, ...]:
    """What names one row of ``model``: the lookup, with the case of its text ignored."""
    return (model, *((name, *_folded((value,))) for name, value in lookup.items()))


def _row_text(model: type[models.Model], lookup: Mapping[str, object]) -> str:
    name = model._meta.verbose_name  # noqa: SLF001 - Django's model options
    return f"{name} {', '.join(str(v) for v in lookup.values())}"


def _attname(model: type[models.Model], column: str) -> str:
    return model._meta.get_field(column).attname  # noqa: SLF001 - Django's model options


class _Held:
    """The rows the database holds, read once for each model and set of lookup fields.

    The listing asks about every spec, so it reads a table with one query and answers each
    question from memory, as the Required content probes do.
    """

    def __init__(self) -> None:
        self._read: dict[tuple[object, ...], dict[_Key, _Key]] = {}
        self._links: dict[tuple[object, ...], set[tuple[int, int]]] = {}

    def rows(
        self, model: type[models.Model], names: tuple[str, ...], extras: tuple[str, ...] = ()
    ) -> dict[_Key, _Key]:
        """The natural key (case folded) of each row of ``model`` to ``(pk, *extras)``."""
        cache_key = (model, names, extras)
        if cache_key not in self._read:
            columns = (*names, "pk", *extras)
            rows = model._default_manager.values_list(*columns)  # noqa: SLF001
            self._read[cache_key] = {
                _folded(row[: len(names)]): tuple(row[len(names) :]) for row in rows
            }
        return self._read[cache_key]

    def find(
        self,
        model: type[models.Model],
        lookup: Mapping[str, object],
        extras: tuple[str, ...] = (),
        *,
        mirrored: bool = False,
    ) -> _Key | None:
        """``(pk, *extras)`` of the row ``lookup`` names, or ``None`` when there is none."""
        rows = self.rows(model, tuple(lookup), extras)
        key = _folded(tuple(lookup.values()))
        found = rows.get(key)
        if found is None and mirrored:
            found = rows.get(key[::-1])
        return found

    def linked(self, model: type[models.Model], field_name: str) -> set[tuple[int, int]]:
        """Every ``(row pk, target pk)`` pair the many-to-many field ``field_name`` holds."""
        cache_key = (model, field_name)
        if cache_key not in self._links:
            m2m = model._meta.get_field(field_name)  # noqa: SLF001
            through = m2m.remote_field.through
            row_column = f"{m2m.m2m_field_name()}_id"
            target_column = f"{m2m.m2m_reverse_field_name()}_id"
            pairs = through._default_manager.values_list(row_column, target_column)  # noqa: SLF001
            self._links[cache_key] = set(pairs)
        return self._links[cache_key]


def _absent(
    needs: Sequence[tuple[type[models.Model], Mapping[str, object]]],
    held: _Held,
    coming: set[tuple[object, ...]],
) -> str:
    """What the first row in ``needs`` that is neither held nor coming reads as, or ``""``."""
    for model, lookup in needs:
        if held.find(model, lookup) is None and _ident(model, lookup) not in coming:
            return f"needs the {_row_text(model, lookup)} row first"
    return ""


def _is_blank(value: object) -> bool:
    return value is None or value == ""


def _pending_row(
    spec: RowSpec, held: _Held, coming: set[tuple[object, ...]]
) -> MissingDefaultRow | None:
    if held.find(spec.model, spec.lookup, mirrored=spec.mirrored) is not None:
        return None
    needs = [(relation.model, relation.lookup) for relation in spec.relations]
    if spec.copies is not None:
        needs.append((spec.copies.model, spec.copies.lookup))
    blocked_by = _absent(needs, held, coming)
    if not blocked_by:
        coming.add(_ident(spec.model, spec.lookup))
    return MissingDefaultRow(spec, blocked_by)


def _pending_fill(
    spec: FillSpec, held: _Held, coming: set[tuple[object, ...]]
) -> MissingDefaultRow | None:
    attname = _attname(spec.model, spec.column)
    row = held.find(spec.model, spec.lookup, (attname,))
    if row is None:
        if _ident(spec.model, spec.lookup) in coming:
            # A row this press creates is written with its own values.
            return None
        return MissingDefaultRow(spec, _absent([(spec.model, spec.lookup)], held, coming))
    if not _is_blank(row[1]):
        return None
    blocked_by = ""
    if spec.target is not None:
        blocked_by = _absent([(spec.target.model, spec.target.lookup)], held, coming)
    return MissingDefaultRow(spec, blocked_by)


def _pending_link(
    spec: LinkSpec, held: _Held, coming: set[tuple[object, ...]]
) -> MissingDefaultRow | None:
    cap = (_attname(spec.model, spec.capped_by),) if spec.capped_by else ()
    row = held.find(spec.model, spec.lookup, cap)
    target = spec.target
    if row is None and _ident(spec.model, spec.lookup) not in coming:
        return MissingDefaultRow(spec, _absent([(spec.model, spec.lookup)], held, coming))
    blocked_by = _absent([(target.model, target.lookup)], held, coming)
    found = held.find(target.model, target.lookup)
    if row is not None and found is not None:
        links = held.linked(spec.model, target.field)
        if (row[0], found[0]) in links:
            return None
        if cap and sum(1 for owner, _ in links if owner == row[0]) >= row[1]:
            return None
    return MissingDefaultRow(spec, blocked_by)


def missing_default_rows() -> list[MissingDefaultRow]:
    """Each write in ``default_specs`` the database lacks, in the order a press makes them.

    A row is found by its natural key only: the same name with other values is a row that
    exists. Text matches with its case ignored, as the check outcome readers match it. A
    column is lacking while it is null or blank, and a link while the row does not hold it.
    A write that needs a row which is missing, and which nothing earlier in the list would
    create, is listed with ``blocked_by``. One query for each model and set of lookup fields.
    """
    held = _Held()
    coming: set[tuple[object, ...]] = set()
    missing: list[MissingDefaultRow] = []
    for spec in default_specs():
        match spec:
            case RowSpec():
                row = _pending_row(spec, held, coming)
            case FillSpec():
                row = _pending_fill(spec, held, coming)
            case LinkSpec():
                row = _pending_link(spec, held, coming)
        if row is not None:
            missing.append(row)
    return missing


# ---------------------------------------------------------------------------
# Writing them
# ---------------------------------------------------------------------------


def _credit(model: type[models.Model], written_by: ContentContributor | None) -> dict[str, object]:
    """The credit fields for a new row: the operator and today, on a model that has them."""
    if written_by is None or not issubclass(model, CreditedContent):
        return {}
    return {"written_by": written_by, "written_on": timezone.now().date()}


def _find(model: type[models.Model], lookup: Mapping[str, object]) -> models.Model | None:
    return model._default_manager.filter(**_filter_of(lookup)).first()  # noqa: SLF001


def _resolve(relations: Sequence[Relation]) -> dict[str, models.Model] | None:
    """The rows ``relations`` point at, or ``None`` when one is not there."""
    found: dict[str, models.Model] = {}
    for relation in relations:
        target = _find(relation.model, relation.lookup)
        if target is None:
            return None
        found[relation.field] = target
    return found


def _copied(copies: Copy | None) -> dict[str, object] | None:
    """The columns a new row copies, or ``None`` when the row it copies from is not there."""
    if copies is None:
        return {}
    source = _find(copies.model, copies.lookup)
    if source is None:
        return None
    attnames = (_attname(copies.model, column) for column in copies.columns)
    return {attname: getattr(source, attname) for attname in attnames}


def _create(
    spec: RowSpec,
    created: DefaultRowsCreated,
    written_by: ContentContributor | None,
    guard: CacheGuard,
) -> bool | None:
    """Create the row ``spec`` names. ``None`` when a row it needs is not there."""
    targets = _resolve(spec.relations)
    copied = _copied(spec.copies)
    if targets is None or copied is None:
        return None
    credit = _credit(spec.model, written_by)
    instance = spec.model(**spec.fields, **targets, **copied, **credit)
    try:
        instance.full_clean()
    except ValidationError as refusal:
        created.refused.append(RefusedRow(spec.group, spec.label, "; ".join(refusal.messages)))
        return False
    instance.save(force_insert=True)
    made = [instance, *(spec.after_create(instance, credit, guard) if spec.after_create else [])]
    created.rows.extend(made)
    created.per_group[spec.group] = created.per_group.get(spec.group, 0) + len(made)
    return True


def _fill(spec: FillSpec, created: DefaultRowsCreated, guard: CacheGuard) -> bool | None:
    """Fill the column ``spec`` names while it is blank. ``None`` when a row is not there."""
    row = _find(spec.model, spec.lookup)
    target = _find(spec.target.model, spec.target.lookup) if spec.target is not None else None
    if row is None or (spec.target is not None and target is None):
        return None
    if not _is_blank(getattr(row, _attname(spec.model, spec.column))):
        return True
    # The row is the shared one every reader holds. It goes back as it was when this fill is
    # refused (``refused``), and when the press does not commit (``guard``).
    refused = CacheGuard()
    refused.keep(row)
    guard.keep(row)
    setattr(row, spec.column, spec.value if target is None else target)
    # Only this column is checked: another column staff left in a state the model would
    # refuse is not this press's to report. ``clean`` and the constraints that name it still run.
    others = [f.name for f in row._meta.concrete_fields if f.name != spec.column]  # noqa: SLF001
    try:
        row.full_clean(exclude=others)
    except ValidationError as refusal:
        refused.restore()
        created.refused.append(RefusedRow(spec.group, spec.label, "; ".join(refusal.messages)))
        return False
    row.save(update_fields=[spec.column])
    created.filled.append(FilledColumn(spec.group, row, spec.column))
    created.per_group[spec.group] = created.per_group.get(spec.group, 0) + 1
    return True


def _link(spec: LinkSpec, created: DefaultRowsCreated) -> bool | None:
    """Add the link ``spec`` names while the row lacks it. ``None`` when a row is not there."""
    row = _find(spec.model, spec.lookup)
    target = _find(spec.target.model, spec.target.lookup)
    if row is None or target is None:
        return None
    links = getattr(row, spec.target.field)
    full = bool(spec.capped_by) and links.count() >= getattr(row, spec.capped_by)
    if full or links.filter(pk=target.pk).exists():
        return True
    links.add(target)
    if spec.on_link is not None:
        spec.on_link(row)
    created.linked.append(AddedLink(spec.group, row, spec.target.field, target))
    created.per_group[spec.group] = created.per_group.get(spec.group, 0) + 1
    return True


@transaction.atomic
def create_missing_default_rows(
    *, written_by: ContentContributor | None = None
) -> DefaultRowsCreated:
    """Do every write ``missing_default_rows`` lists, and nothing else.

    A row that exists is not rewritten: it is not in the list, or only a blank column of it
    is, so no write reaches a value staff set. Each new row and each filled column is
    validated before it is written; one the validation refuses (a Fury share that would sit
    below a worse tier's, say) is reported in ``refused`` and the rest go on. A write whose
    row is missing is reported in ``blocked``. The whole press is one transaction, and when a
    write fails the rows the idmapper holds go back as they were with the table. A second
    press does nothing.
    """
    created = DefaultRowsCreated()
    guard = CacheGuard()
    # A new row is cached the moment it is saved, and a rolled-back press must not leave it.
    guard.watch_created(
        ModifierTarget,
        *{
            spec.model
            for spec in DEFAULT_ROWS
            if isinstance(spec, RowSpec) and hasattr(spec.model, "get_all_cached_instances")
        },
    )
    try:
        for row in missing_default_rows():
            if row.blocked_by:
                created.blocked.append(row)
                continue
            spec = row.spec
            match spec:
                case RowSpec():
                    done = _create(spec, created, written_by, guard)
                case FillSpec():
                    done = _fill(spec, created, guard)
                case LinkSpec():
                    done = _link(spec, created)
            if done is None:
                created.blocked.append(row)
    except (ValidationError, DatabaseError):
        guard.restore()
        raise
    return created
