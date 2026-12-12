"""Publish validated immutable snapshots. Keep editor writes separate from play."""

from collections.abc import Iterator
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction

from flows.consts import FlowActionChoices, FlowState
from flows.flow_stack import FlowStack
from flows.models.flows import FlowDefinition, FlowStepDefinition
from flows.scene_data_manager import SceneDataManager

from .engine import MeterSpec, Rule
from .models import (
    CONFIG_FIELDS,
    FLOW_PREFIX,
    RULE_FORMULAS,
    RULE_OPTIONAL_FORMULAS,
    RULE_PLAIN,
    MeterDefinition,
    MeterDraftEffect,
    MeterDraftRule,
    MeterPreviewFact,
    MeterRevision,
    MeterRevisionEffect,
    MeterRevisionRule,
)


@lru_cache(maxsize=1)
def _presets() -> tuple[MeterSpec, ...]:
    path = Path(__file__).with_name("initial_5495.json")
    return tuple(MeterSpec.load(config) for config in json.loads(path.read_text(encoding="utf-8")))


def presets() -> Iterator[MeterSpec]:
    """The built-in meters, read from one fixture for fresh databases and for tests.

    The specs are frozen, so one parse serves the whole process.
    """
    yield from _presets()


def freeze_flow(flow, revision):
    """Copy a flow so that editing the live one never changes a published meter."""
    steps = list(flow.steps.order_by("pk"))
    if any(step.action == FlowActionChoices.PROMPT_PLAYER for step in steps):
        msg = "A required meter effect cannot wait for a player prompt."
        raise ValidationError(msg)
    if sum(step.parent_id is None for step in steps) != 1:
        msg = "A meter flow needs one entry step."
        raise ValidationError(msg)
    visited = set()
    pending = {None}
    while pending:
        children = {step.pk for step in steps if step.parent_id in pending}
        visited.update(children)
        pending = children
    if len(visited) != len(steps):
        msg = "Disconnected or cyclic meter flow."
        raise ValidationError(msg)
    suffix = f" (meter revision {revision.pk})"
    clone = FlowDefinition.objects.create(
        name=flow.name[: 255 - len(suffix)] + suffix,
        description=f"Frozen copy of {flow.name} for meter revision {revision.pk}.",
    )
    copies = {
        step.pk: FlowStepDefinition.objects.create(
            flow=clone,
            action=step.action,
            variable_name=step.variable_name,
            parameters=step.parameters,
        )
        for step in steps
    }
    for step in steps:
        if step.parent_id is not None:
            copies[step.pk].parent = copies[step.parent_id]
            copies[step.pk].save(update_fields=["parent"])
    return clone


def execute_flow(flow, owner, actor, result):
    stack = FlowStack(owner=owner)
    execution = stack.create_and_execute_flow(
        flow,
        SceneDataManager(),
        owner,
        {"owner": owner, "actor": actor, "payload": result.context, "value": result.value},
    )
    if stack.was_cancelled() or execution.state != FlowState.RUNNING or execution.current_step:
        msg = "A required meter flow failed or suspended."
        raise ValidationError(msg)


def _check_operations(spec: MeterSpec) -> None:
    """Guard built-in families against misspelled or incompatible domain effects."""
    defaults = tuple(presets())
    original = next((item for item in defaults if item.key == spec.key), None)
    if original and original.family != spec.family:
        msg = "A built-in meter cannot change its owner family."
        raise ValidationError(msg)
    family = [item for item in defaults if item.family == spec.family]
    if not family:
        return
    supported = {name for item in family for rule in item.rules for name in rule.effects}
    for rule in spec.rules:
        for name in rule.effects:
            if name not in supported and not _is_flow(name):
                msg = "No operation named %(effect)s for this meter family."
                raise ValidationError(msg, params={"effect": name})


def config_columns(spec: MeterSpec) -> dict[str, Any]:
    values = {name: getattr(spec, name) for name in CONFIG_FIELDS}
    for name in ("low", "high", "start"):
        values[name] = str(values[name])
    return values


def rule_columns(rule: Rule) -> dict[str, Any]:
    values = {name: str(getattr(rule, name)) for name in RULE_FORMULAS}
    for name in RULE_OPTIONAL_FORMULAS:
        formula = getattr(rule, name)
        values[name] = "" if formula is None else str(formula)
    values.update({name: getattr(rule, name) for name in RULE_PLAIN})
    return values


def write_rules(definition: MeterDefinition, spec: MeterSpec) -> None:
    """Replace a draft's rule rows with the rules of ``spec``."""
    definition.draft_rules.all().delete()
    names = {e.removeprefix(FLOW_PREFIX) for r in spec.rules for e in r.effects if _is_flow(e)}
    flows = {flow.name: flow for flow in FlowDefinition.objects.filter(name__in=names)}
    if missing := names - flows.keys():
        msg = "Unknown meter flow: %(name)s"
        raise ValidationError(msg, params={"name": sorted(missing)[0]})
    rows = MeterDraftRule.objects.bulk_create(
        MeterDraftRule(definition=definition, position=i, **rule_columns(rule))
        for i, rule in enumerate(spec.rules)
    )
    MeterDraftEffect.objects.bulk_create(
        MeterDraftEffect(
            rule=row,
            position=order,
            operation="" if _is_flow(name) else name,
            flow=flows[name.removeprefix(FLOW_PREFIX)] if _is_flow(name) else None,
        )
        for row, rule in zip(rows, spec.rules, strict=True)
        for order, name in enumerate(rule.effects)
    )


def _is_flow(effect: str) -> bool:
    return effect.startswith(FLOW_PREFIX)


def write_draft(definition: MeterDefinition, spec: MeterSpec) -> None:
    """Make the saved draft say what ``spec`` says."""
    for name, value in config_columns(spec).items():
        setattr(definition, name, value)
    definition.save()
    write_rules(definition, spec)


@transaction.atomic
def copy_draft(source: MeterDefinition, key: str) -> bool:
    """Copy a draft with its rules, effects and preview inputs. False if the key is taken."""
    row, created = MeterDefinition.objects.get_or_create(
        key=key,
        defaults={
            **source.config_values(),
            "preview_event": source.preview_event,
            "preview_value": source.preview_value,
            "preview_role": source.preview_role,
            "preview_start": source.preview_start,
        },
    )
    if not created:
        return False
    rules, effects = source.rule_rows()
    copies = MeterDraftRule.objects.bulk_create(
        MeterDraftRule(definition=row, **{**rule.rule_values(), "position": rule.position})
        for rule in rules
    )
    MeterDraftEffect.objects.bulk_create(
        MeterDraftEffect(
            rule=copy, position=effect.position, operation=effect.operation, flow=effect.flow
        )
        for copy, rule in zip(copies, rules, strict=True)
        for effect in effects[rule.pk]
    )
    MeterPreviewFact.objects.bulk_create(
        MeterPreviewFact(definition=row, name=fact.name, value=fact.value)
        for fact in source.preview_facts.all()
    )
    return True


@transaction.atomic
def publish(definition, user=None):
    locked = MeterDefinition.objects.select_for_update().get(pk=definition.pk)
    locked.clean()
    rows = locked.rule_rows()
    rules, effects = rows
    _check_operations(locked.to_spec(rows))
    revision = MeterRevision.objects.create(
        definition=locked, published_by=user, **locked.config_values()
    )
    copies = MeterRevisionRule.objects.bulk_create(
        MeterRevisionRule(revision=revision, **{**rule.rule_values(), "position": i})
        for i, rule in enumerate(rules)
    )
    frozen: dict[int, FlowDefinition] = {}
    out = []
    for copy, rule in zip(copies, rules, strict=True):
        for order, effect in enumerate(effects[rule.pk]):
            if effect.flow_id and effect.flow_id not in frozen:
                frozen[effect.flow_id] = freeze_flow(effect.flow, revision)
            out.append(
                MeterRevisionEffect(
                    rule=copy,
                    position=order,
                    operation=effect.operation,
                    flow=frozen.get(effect.flow_id),
                )
            )
    MeterRevisionEffect.objects.bulk_create(out)
    locked.published = revision
    locked.save(update_fields=["published"])
    definition.published = revision
    return revision


def definition_row(key):
    """The saved definition for a key, read from the cached catalog; None before it exists."""
    return next((row for row in MeterDefinition.objects.cached_all() if row.key == key), None)


def initial(key):
    for spec in presets():
        if spec.key == key:
            return spec
    msg = "Unknown meter preset: %(key)s"
    raise ValidationError(msg, params={"key": key})


@transaction.atomic
def install(spec: MeterSpec) -> MeterDefinition:
    """Create and publish a preset the first time only; later calls leave staff work alone."""
    row, created = MeterDefinition.objects.get_or_create(
        key=spec.key, defaults=config_columns(spec)
    )
    if created:
        write_rules(row, spec)
        publish(row)
    return row


@transaction.atomic
def ensure_revision(key):
    definition = definition_row(key)
    if definition is None:
        definition = install(initial(key))
    if not definition.published_id:
        msg = "Publish this meter before using it."
        raise ValidationError(msg)
    return definition.published


@transaction.atomic
def ensure_defaults() -> None:
    """Set up default content once, including on databases created without migrations."""
    for spec in presets():
        install(spec)
