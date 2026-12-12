"""Publish validated immutable snapshots. Keep editor writes separate from play."""

from collections.abc import Iterator
import json
from pathlib import Path
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import transaction

from flows.consts import FlowActionChoices, FlowState
from flows.flow_stack import FlowStack
from flows.models.flows import FlowDefinition, FlowStepDefinition
from flows.scene_data_manager import SceneDataManager

from .engine import MeterSpec
from .models import MeterDefinition, MeterRevision


def presets() -> Iterator[MeterSpec]:
    """Use the same immutable fixture for fresh test databases and the data migration."""
    path = Path(__file__).with_name("initial_5495.json")
    for config in json.loads(path.read_text(encoding="utf-8")):
        yield MeterSpec.load(config)


def freeze_flow(name):
    try:
        flow = FlowDefinition.objects.get(name=name)
    except FlowDefinition.DoesNotExist as exc:
        msg = "Unknown meter flow: %(name)s"
        raise ValidationError(msg, params={"name": name}) from exc
    steps = list(
        flow.steps.order_by("pk").values("id", "parent_id", "action", "variable_name", "parameters")
    )
    if any(step["action"] == FlowActionChoices.PROMPT_PLAYER for step in steps):
        msg = "A required meter effect cannot wait for a player prompt."
        raise ValidationError(msg)
    if sum(s["parent_id"] is None for s in steps) != 1:
        msg = "A meter flow needs one entry step."
        raise ValidationError(msg)
    visited = set()
    pending = {None}
    while pending:
        children = {s["id"] for s in steps if s["parent_id"] in pending}
        visited.update(children)
        pending = children
    if len(visited) != len(steps):
        msg = "Disconnected or cyclic meter flow."
        raise ValidationError(msg)
    return {"id": flow.pk, "steps": steps}


def execute_flow(snapshot, owner, actor, result):
    # Construct unsaved steps. Reusing a live PK would let Evennia's identity
    # map substitute the latest edited step for the published snapshot.
    steps = {
        row["id"]: FlowStepDefinition(
            action=row["action"], variable_name=row["variable_name"], parameters=row["parameters"]
        )
        for row in snapshot["steps"]
    }
    for row in snapshot["steps"]:
        if row["parent_id"] is not None:
            steps[row["id"]].parent = steps[row["parent_id"]]
    frozen = SimpleNamespace(pk=snapshot["id"], steps=SimpleNamespace(all=steps.values))
    stack = FlowStack(owner=owner)
    execution = stack.create_and_execute_flow(
        frozen,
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
            if name not in supported and not name.startswith("flow:"):
                msg = "No operation named %(effect)s for this meter family."
                raise ValidationError(msg, params={"effect": name})


@transaction.atomic
def publish(definition, user=None):
    locked = MeterDefinition.objects.select_for_update().get(pk=definition.pk)
    locked.clean()
    spec = MeterSpec.load(locked.draft)
    _check_operations(spec)
    names = {
        effect.removeprefix("flow:")
        for rule in spec.rules
        for effect in rule.effects
        if effect.startswith("flow:")
    }
    revision = MeterRevision.objects.create(
        definition=locked,
        config=spec.data(),
        flows={name: freeze_flow(name) for name in names},
        published_by=user,
    )
    locked.published = revision
    locked.save(update_fields=["published"])
    definition.published = revision
    return revision


def initial(key):
    for spec in presets():
        if spec.key == key:
            return spec
    msg = "Unknown meter preset: %(key)s"
    raise ValidationError(msg, params={"key": key})


@transaction.atomic
def ensure_revision(key):
    definition = MeterDefinition.objects.select_related("published").filter(key=key).first()
    if definition is None:
        definition, created = MeterDefinition.objects.get_or_create(
            key=key, defaults={"draft": initial(key).data()}
        )
        if created:
            return publish(definition)
    if not definition.published_id:
        msg = "Publish this meter before using it."
        raise ValidationError(msg)
    return definition.published


@transaction.atomic
def ensure_defaults() -> None:
    """Set up default content once, including on databases created without migrations."""
    for spec in presets():
        row, created = MeterDefinition.objects.get_or_create(
            key=spec.key, defaults={"draft": spec.data()}
        )
        if created:
            publish(row)
