"""The default rows the code reads, created for staff with one press (#5607).

Each row below has a name, a key or a tier the code finds it by, and its numbers are
fixed by a constant in the code or proposed in the authoring guide. Before #5607 staff
typed about 80 of them into admin by hand. ``missing_default_rows`` lists the ones the
database lacks and ``create_missing_default_rows`` creates exactly those.

**The writer only creates.** Each row is found by its natural key (``RowSpec.lookup``).
A row that exists is never written to, whatever its values are. The module calls no
``update_or_create``, no ``save`` on a row it fetched, no ``update``, no ``delete`` and no
helper that corrects a row: ``world.traits.services.ensure_canonical_check_outcome``, for
example, moves a drifted tier back to its level, so it is not used here. Production holds
rows staff have edited, and overwriting one is the worst thing this page could do. A row
staff deleted on purpose comes back on the next press, and the page lists it first.
A row is found by its natural key with the case of its text ignored, as the readers of the
check outcome names do: a tier staff spelled "Spectacular success" is the tier the code
reads, and the press does not add a second beside it.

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
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from world.achievements.models import StatDefinition
from world.areas.positioning.barrier_content import (
    BARRIER_DURABILITY_PROPERTY_NAME,
    DEFAULT_DURABILITY_SAMPLE_LEVEL,
    PHYSICAL_PROPERTY_CATEGORY_NAME,
)
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierTaper
from world.combat.constants import DEFAULT_TIER_TEMPLATES
from world.combat.models import OpponentTierTemplate
from world.conditions.constants import (
    FOUNDATIONAL_CAPABILITY_NAMES,
    SIGHT_CAPABILITY_NAMES,
    FoundationalCapability,
    SightCapability,
)
from world.conditions.models import CapabilityType
from world.contributors.models import CreditedContent
from world.covenants.perks.constants import Situation
from world.magic.constants import AFFINITY_ABYSSAL
from world.magic.models import (
    Affinity,
    AnimaRitualResonanceAward,
    AuraPowerConfig,
    CorruptionConfig,
    FuryDegreeShare,
    KindledDeedAward,
    KindlingSituation,
    LessonOutcomeAward,
    RallyKindlingStrength,
    ResonanceCheckAward,
    SineatingOutcomeAward,
)
from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME
from world.mechanics.models import Property, PropertyCategory, PropertyDurability
from world.seeds.modifier_values import TAPER_FLOOR, TAPER_RATIO, taper_kinds_by_lane
from world.stories.constants import DEFAULT_RISK_CALIBRATIONS
from world.stories.models import RiskCalibration
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.models import CheckOutcome

if TYPE_CHECKING:
    from world.contributors.models import ContentContributor

_PARTIAL = "Partial Success"
_SUCCESS = "Success"
_CRITICAL = "Critical Success"
_FAILURE = "Failure"
_CRITICAL_FAILURE = "Critical Failure"


@dataclass(frozen=True)
class Relation:
    """A foreign key the new row points at, found by the target's natural key."""

    field: str
    model: type[models.Model]
    lookup: Mapping[str, object]


@dataclass(frozen=True)
class RowSpec:
    """One default row: where it is listed, how it is found and what it is made of.

    ``lookup`` is the natural key as a filter. A row is missing when no row of ``model``
    matches it. Every spec of one model names the same lookup fields. ``fields`` are the
    columns the new row is written with, and ``relations`` its foreign keys, which are
    found when the row is created.
    """

    group: str
    label: str
    model: type[models.Model]
    lookup: Mapping[str, object]
    fields: Mapping[str, object] = field(default_factory=dict)
    relations: tuple[Relation, ...] = ()


@dataclass(frozen=True)
class MissingDefaultRow:
    """One default row the database lacks."""

    spec: RowSpec
    #: What the row waits on when its foreign key target is missing and nothing here would
    #: create it; empty when the press can create the row.
    blocked_by: str = ""

    @property
    def model_name(self) -> str:
        """The kind of row, for the page. A template cannot read ``spec.model._meta``, and
        calling ``spec.model`` there would build an instance, so this one stays."""
        return str(self.spec.model._meta.verbose_name)  # noqa: SLF001 - Django's model options


@dataclass(frozen=True)
class RefusedRow:
    """A row the press did not create because its own validation refused it."""

    group: str
    label: str
    reason: str


@dataclass
class DefaultRowsCreated:
    """What one press created."""

    rows: list[models.Model] = field(default_factory=list)
    #: Rows left uncreated because their foreign key target does not exist.
    blocked: list[MissingDefaultRow] = field(default_factory=list)
    refused: list[RefusedRow] = field(default_factory=list)
    #: How many rows each group got, in the order the groups are listed.
    per_group: dict[str, int] = field(default_factory=dict)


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


def _build_default_rows() -> tuple[RowSpec, ...]:
    """Every default row, in the order a press creates them: a row's targets come first."""
    rows: list[RowSpec] = []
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
    return tuple(rows)


#: Every default row, built once. The page and the writer both read this list.
DEFAULT_ROWS: tuple[RowSpec, ...] = _build_default_rows()


# ---------------------------------------------------------------------------
# Reading what is missing
# ---------------------------------------------------------------------------


def _held_keys(specs: list[RowSpec]) -> dict[type[models.Model], set[tuple[object, ...]]]:
    """The natural keys the database holds, one query for each model the specs name."""
    names_by_model: dict[type[models.Model], tuple[str, ...]] = {}
    for spec in specs:
        names = tuple(spec.lookup)
        if names_by_model.setdefault(spec.model, names) != names:
            msg = f"{spec.model.__name__} rows are not all found by the same fields."
            raise ValueError(msg)
    held: dict[type[models.Model], set[tuple[object, ...]]] = {}
    for model, names in names_by_model.items():
        rows = model._default_manager.values_list(*names)  # noqa: SLF001
        held[model] = {_folded(row) for row in rows}
    return held


def _folded(key: tuple[object, ...]) -> tuple[object, ...]:
    """``key`` with the case of its text ignored."""
    return tuple(part.casefold() if isinstance(part, str) else part for part in key)


def _key_of(spec: RowSpec) -> tuple[object, ...]:
    return _folded(tuple(spec.lookup.values()))


def _filter_of(lookup: Mapping[str, object]) -> dict[str, object]:
    """``lookup`` as a filter that ignores the case of its text."""
    return {
        f"{name}__iexact" if isinstance(value, str) else name: value
        for name, value in lookup.items()
    }


def _provided_by_a_spec(relation: Relation) -> bool:
    """Whether a press creates the row ``relation`` points at when it is missing."""
    return any(s.model is relation.model and s.lookup == relation.lookup for s in DEFAULT_ROWS)


def _relation_text(relation: Relation) -> str:
    name = relation.model._meta.verbose_name  # noqa: SLF001 - Django's model options
    return f"{name} {', '.join(str(v) for v in relation.lookup.values())}"


def missing_default_rows() -> list[MissingDefaultRow]:
    """Each row in ``DEFAULT_ROWS`` the database lacks, in the order a press creates them.

    A row is found by its natural key only: the same name with other values is a row that
    exists. Text matches with its case ignored, as the check outcome readers match it. A row
    whose foreign key target is missing and no spec creates (the Abyssal affinity) is listed
    with ``blocked_by``.
    One query for each model, plus one for each distinct blocked target.
    """
    held = _held_keys(list(DEFAULT_ROWS))
    target_exists: dict[tuple[type[models.Model], tuple[tuple[str, object], ...]], bool] = {}
    missing: list[MissingDefaultRow] = []
    for spec in DEFAULT_ROWS:
        if _key_of(spec) in held[spec.model]:
            continue
        blocked_by = ""
        for relation in spec.relations:
            if _provided_by_a_spec(relation):
                continue
            cache_key = (relation.model, tuple(relation.lookup.items()))
            if cache_key not in target_exists:
                target_exists[cache_key] = relation.model._default_manager.filter(  # noqa: SLF001
                    **_filter_of(relation.lookup)
                ).exists()
            if not target_exists[cache_key]:
                blocked_by = f"needs the {_relation_text(relation)} row first"
                break
        missing.append(MissingDefaultRow(spec, blocked_by))
    return missing


# ---------------------------------------------------------------------------
# Creating them
# ---------------------------------------------------------------------------


def _credit(model: type[models.Model], written_by: ContentContributor | None) -> dict[str, object]:
    """The credit fields for a new row: the operator and today, on a model that has them."""
    if written_by is None or not issubclass(model, CreditedContent):
        return {}
    return {"written_by": written_by, "written_on": timezone.now().date()}


def _resolve(spec: RowSpec) -> dict[str, models.Model] | None:
    """The rows ``spec``'s foreign keys point at, or ``None`` when one is not there."""
    found: dict[str, models.Model] = {}
    for relation in spec.relations:
        target = relation.model._default_manager.filter(**_filter_of(relation.lookup)).first()  # noqa: SLF001
        if target is None:
            return None
        found[relation.field] = target
    return found


@transaction.atomic
def create_missing_default_rows(
    *, written_by: ContentContributor | None = None
) -> DefaultRowsCreated:
    """Create every row ``missing_default_rows`` lists, and nothing else.

    A row that exists is never touched: it is not in the list, so no write reaches it. Each
    new row is validated before it is written; one the validation refuses (a Fury share that
    would sit below a worse tier's, say) is reported in ``refused`` and the rest go on. The
    whole press is one transaction. A second press creates nothing.
    """
    created = DefaultRowsCreated()
    for row in missing_default_rows():
        spec = row.spec
        targets = _resolve(spec)
        if targets is None:
            created.blocked.append(row)
            continue
        instance = spec.model(**spec.fields, **targets, **_credit(spec.model, written_by))
        try:
            instance.full_clean()
        except ValidationError as refusal:
            created.refused.append(RefusedRow(spec.group, spec.label, "; ".join(refusal.messages)))
            continue
        instance.save(force_insert=True)
        created.rows.append(instance)
        created.per_group[spec.group] = created.per_group.get(spec.group, 0) + 1
    return created
