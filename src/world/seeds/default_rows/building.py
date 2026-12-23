"""What the row lists share: the five results, a settings row, a check type, a skill."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import models

from actions.models import ConsequencePool, ConsequencePoolEntry
from evennia_extensions.cached_property import pop_cached_rows
from world.checks.models import CheckCategory, CheckType, CheckTypeTrait, Consequence
from world.mechanics.models import ModifierTarget
from world.mechanics.services import ensure_skill_target
from world.seeds.default_rows.specs import (
    ChangeSpec,
    DefaultSpec,
    FillSpec,
    Relation,
    RowSpec,
    column_name,
)
from world.skills.models import Skill
from world.traits.models import CheckOutcome, Trait, TraitCategory, TraitType

if TYPE_CHECKING:
    from core.identity_map import CacheGuard

CRITICAL_FAILURE = "Critical Failure"
FAILURE = "Failure"
PARTIAL = "Partial Success"
SUCCESS = "Success"
CRITICAL = "Critical Success"


def outcome(name: str, column: str = "outcome_tier") -> Relation:
    """The check outcome called ``name``, for the foreign key ``column``."""
    return Relation(column, CheckOutcome, {"name": name})


def tier_awards(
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
            relations=(outcome(tier),),
        )
        for tier, value in values.items()
    ]


def settings_row(
    group: str,
    model: type[models.Model],
    label: str,
    *,
    fields: Mapping[str, object] | None = None,
    relations: tuple[Relation, ...] = (),
) -> list[DefaultSpec]:
    """The one row of a settings page, with ``fields`` and ``relations`` set on it.

    The game makes most of these rows itself at the model's defaults, so the row may be there
    already. Then each blank relation is filled, and each field still at the model's default
    changes once.
    """
    values = fields or {}
    lookup = {"pk": 1}
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=label,
            model=model,
            lookup=lookup,
            fields={**lookup, **values},
            relations=relations,
        )
    ]
    specs += [
        FillSpec(
            group=group,
            label=f"{label}: {column_name(model, relation.field)}",
            model=model,
            lookup=lookup,
            column=relation.field,
            target=relation,
        )
        for relation in relations
    ]
    for column, value in values.items():
        default = model._meta.get_field(column).default  # noqa: SLF001 - Django's model options
        if value != default:
            specs.append(
                ChangeSpec(
                    group=group,
                    label=f"{label}: {column_name(model, column)}",
                    model=model,
                    lookup=lookup,
                    old={column: default},
                    new={column: value},
                )
            )
    return specs


def change_values(
    group: str,
    model: type[models.Model],
    lookup: Mapping[str, object],
    subject: str,
    changes: Mapping[str, tuple[object, object]],
) -> list[ChangeSpec]:
    """One change for each column of ``changes``, which gives its old value and its new one."""
    return [
        ChangeSpec(
            group=group,
            label=f"{subject}: {column_name(model, column)}",
            model=model,
            lookup=lookup,
            old={column: old},
            new={column: new},
        )
        for column, (old, new) in changes.items()
    ]


def check_category(group: str, name: str) -> RowSpec:
    return RowSpec(
        group=group,
        label=f"{name} (check category)",
        model=CheckCategory,
        lookup={"name": name},
        fields={"name": name},
    )


def check_type(
    group: str, name: str, category: str, weights: Mapping[str, str], *, skill: str = ""
) -> list[DefaultSpec]:
    """A check type with its stats, each name in ``weights`` with its weight, and its skill."""
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{name} (check type)",
            model=CheckType,
            lookup={"name": name, "category__name": category},
            fields={"name": name},
            relations=(Relation("category", CheckCategory, {"name": category}),),
        )
    ]
    traits: list[tuple[type[Trait], str, str]] = [(Trait, *row) for row in weights.items()]
    if skill:
        traits.append((Skill, skill, "1.00"))
    specs += [
        check_trait(group, {"name": name, "category__name": category}, trait, model, weight)
        for model, trait, weight in traits
    ]
    return specs


def check_trait(
    group: str,
    check: Mapping[str, object],
    trait: str,
    model: type[Trait] = Trait,
    weight: str = "1.00",
) -> RowSpec:
    """One stat or skill on a check type. A skill is found as a ``Skill``, which is how the
    row that makes it is listed."""
    return RowSpec(
        group=group,
        label=f"{check['name']} rolls {trait} at {weight}",
        model=CheckTypeTrait,
        lookup={
            **{f"check_type__{name}": value for name, value in check.items()},
            "trait__name": trait,
        },
        fields={"weight": Decimal(weight)},
        relations=(
            Relation("check_type", CheckType, check),
            Relation("trait", model, {"name": trait}),
        ),
    )


def pool_entry(group: str, pool: str, label: str) -> RowSpec:
    """One consequence in its pool."""
    return RowSpec(
        group=group,
        label=f"{label}, in its pool",
        model=ConsequencePoolEntry,
        lookup={"pool__name": pool, "consequence__label": label},
        relations=(
            Relation("pool", ConsequencePool, {"name": pool}),
            Relation("consequence", Consequence, {"label": label}),
        ),
        after_create=_forget_draws,
    )


def _forget_draws(
    entry: models.Model, _credit: dict[str, object], _guard: CacheGuard
) -> list[models.Model]:
    """Drop the list of draws the entry's pool keeps, and the one of each pool under it."""
    pool = entry.pool
    for pk in (pool.pk, *pool.children.values_list("pk", flat=True)):
        pop_cached_rows(ConsequencePool, pk, "cached_consequences")
    return []


def skill_row(group: str, name: str, category: TraitCategory, *, styleable: bool) -> RowSpec:
    """A skill with its bonus row. ``styleable`` lets a worn piece accent it."""

    def with_bonus_row(
        skill: models.Model, credit: dict[str, object], guard: CacheGuard
    ) -> list[models.Model]:
        return _skill_bonus_target(skill, credit, guard, styleable=styleable)

    make: Callable[..., list[models.Model]] = with_bonus_row
    return RowSpec(
        group=group,
        label=f"{name} (skill)",
        model=Skill,
        lookup={"name": name},
        fields={"name": name, "trait_type": TraitType.SKILL, "category": category},
        after_create=make,
    )


def _skill_bonus_target(
    skill: models.Model, credit: dict[str, object], guard: CacheGuard, *, styleable: bool
) -> list[models.Model]:
    """The bonus row a new skill takes, credited when this press made it.

    ``ensure_skill_target`` is what the Skill admin's save calls. It may take over a row that
    already exists, and a row that existed is left as it is (#5609). A same-name row it takes
    over is kept in ``guard``, so a press that fails puts the cached row back.
    """
    guard.keep(*ModifierTarget.objects.filter(name__iexact=skill.name.lower().replace(" ", "_")))
    held = set(ModifierTarget.objects.values_list("pk", flat=True))
    target = ensure_skill_target(skill)
    if target is None or target.pk in held:
        return []
    target.is_styleable = styleable
    for name, value in credit.items():
        setattr(target, name, value)
    target.save(update_fields=["is_styleable", *credit])
    return [target]
