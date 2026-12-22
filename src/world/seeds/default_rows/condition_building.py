"""One row of a condition: its template, a stage, an effect, a feeling, a link to it (#5640)."""

from __future__ import annotations

from collections.abc import Mapping

from django.db import models

from evennia_extensions.cached_property import pop_cached_rows
from flows.models.triggers import TriggerDefinition
from world.checks.models import CheckCategory, CheckType
from world.conditions.constants import DurationType
from world.conditions.models import (
    CapabilityType,
    ConditionCapabilityEffect,
    ConditionCategory,
    ConditionCheckModifier,
    ConditionResistanceModifier,
    ConditionStage,
    ConditionTemplate,
    DamageType,
)
from world.mechanics.models import Property
from world.mechanics.property_reader import forget_listed_properties
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    FillSpec,
    LinkSpec,
    Relation,
    RowSpec,
)

#: A condition by its name, or one stage of it by its name and order.
Owner = str | tuple[str, int]


def by_condition(name: str, field: str = "condition") -> Relation:
    return Relation(field, ConditionTemplate, {"name": name})


def by_check(check: tuple[str, str], field: str = "check_type") -> Relation:
    """A check type, by its name and its category's."""
    name, category = check
    return Relation(field, CheckType, {"name": name, "category__name": category})


def condition(  # noqa: PLR0913 - a condition's place on the list and the settings most have
    group: str,
    name: str,
    category: str,
    *,
    lasts: DurationType = DurationType.ROUNDS,
    rounds: int = 3,
    relations: tuple[Relation, ...] = (),
    **settings: object,
) -> RowSpec:
    """A condition template. ``rounds`` is its duration value, in whatever ``lasts`` counts."""
    return RowSpec(
        group=group,
        label=f"{name} (condition)",
        model=ConditionTemplate,
        lookup={"name": name},
        fields={
            "name": name,
            "default_duration_type": lasts,
            "default_duration_value": rounds,
            **settings,
        },
        relations=(Relation("category", ConditionCategory, {"name": category}), *relations),
    )


def category(group: str, name: str, **settings: bool) -> RowSpec:
    """A condition category."""
    return RowSpec(
        group=group,
        label=f"{name} (condition category)",
        model=ConditionCategory,
        lookup={"name": name},
        fields={"name": name, **settings},
    )


def stage(group: str, name: str, order: int, **settings: object) -> RowSpec:
    return RowSpec(
        group=group,
        label=f"{name}: stage {order}",
        model=ConditionStage,
        lookup={"condition__name": name, "stage_order": order},
        fields={"stage_order": order, "name": f"{PLACEHOLDER} {order}", **settings},
        relations=(by_condition(name),),
    )


def effect(  # noqa: PLR0913 - one effect row: whose it is, what it reads and what it does
    group: str,
    owner: Owner,
    model: type[models.Model],
    about: Relation,
    fields: Mapping[str, object],
    says: str,
) -> RowSpec:
    """A row of ``model`` on a condition, or on one stage of it."""
    if isinstance(owner, str):
        on, where = by_condition(owner), owner
    else:
        name, order = owner
        on = Relation("stage", ConditionStage, {"condition__name": name, "stage_order": order})
        where = f"{name} stage {order}"
    return RowSpec(
        group=group,
        label=f"{where}: {says}",
        model=model,
        lookup={
            **{f"{on.field}__{key}": value for key, value in on.lookup.items()},
            **{f"{about.field}__{key}": value for key, value in about.lookup.items()},
        },
        fields=fields,
        relations=(on, about),
    )


def check_modifier(
    group: str, owner: Owner, check: str | tuple[str, str], value: int, *, scales: bool = False
) -> RowSpec:
    """A bonus or penalty on a check type, or on a whole check category given by its name."""
    if isinstance(check, str):
        about, name = Relation("check_category", CheckCategory, {"name": check}), f"{check} checks"
    else:
        about, name = by_check(check), check[0]
    fields = {"modifier_value": value, "scales_with_severity": scales}
    says = f"{name} {value:+}{' for each severity' if scales else ''}"
    return effect(group, owner, ConditionCheckModifier, about, fields, says)


def by_damage(name: str, pk: int | None = None) -> Relation:
    """A damage type by its name, or by its id when it is one staff wrote."""
    return Relation("damage_type", DamageType, {"name": name} if pk is None else {"pk": pk})


def resistance(
    group: str, owner: Owner, damage: str, value: int, *, scales: bool = False
) -> RowSpec:
    fields = {"modifier_value": value, "scales_with_severity": scales}
    says = f"{damage} resistance {value:+}{' for each severity' if scales else ''}"
    return effect(group, owner, ConditionResistanceModifier, by_damage(damage), fields, says)


def capability(group: str, owner: Owner, name: str, says: str, **fields: object) -> RowSpec:
    about = Relation("capability", CapabilityType, {"name": name})
    return effect(group, owner, ConditionCapabilityEffect, about, fields, f"{name} {says}")


def trigger_link(group: str, name: str, trigger: str) -> LinkSpec:
    """The trigger a condition sets up on its bearer."""
    return LinkSpec(
        group=group,
        label=f"{name}: its trigger",
        model=ConditionTemplate,
        lookup={"name": name},
        target=Relation("reactive_triggers", TriggerDefinition, {"name": trigger}),
        on_link=_forget_triggers,
    )


def _forget_triggers(template: models.Model) -> None:
    for name in ("reactive_handler", "cached_reactive_triggers"):
        pop_cached_rows(ConditionTemplate, template.pk, name)


def feelings(group: str, name: str, *feelings: str) -> list[LinkSpec]:
    return [
        LinkSpec(
            group=group,
            label=f"{feeling} on {name}",
            model=ConditionTemplate,
            lookup={"name": name},
            target=Relation("properties", Property, {"name": feeling}),
            on_link=forget_listed_properties,
        )
        for feeling in feelings
    ]


def named_by(  # noqa: PLR0913 - one settings page and one condition it names
    group: str,
    model: type[models.Model],
    page: str,
    column: str,
    name: str,
    lookup: Mapping[str, object] | None = None,
) -> FillSpec:
    """The condition ``name`` in a blank column of a settings row."""
    return FillSpec(
        group=group,
        label=f"{page} names {name}",
        model=model,
        lookup=lookup or {"pk": 1},
        column=column,
        target=by_condition(name, column),
    )
