"""Native severity intervals, including both directions of a staged restraint."""

from itertools import pairwise

from django.core.exceptions import ValidationError

from world.mechanics.meters import advance, definition, keys as meter_keys, project
from world.mechanics.meters.engine import bounds, select


def intervals(template, stages):
    """Validate the ordered severity stages, including room to enter each one."""
    limits = [0, *(s.severity_threshold for s in stages[1:]), template.clash_lock_strength or 10]
    if any(x is None for x in limits) or any(b <= a + 1 for a, b in pairwise(limits)):
        msg = "Grip thresholds and final lock strength need an interior point at every stage."
        raise ValidationError(msg)
    return limits


def _inputs(instance, amount=0):
    template = instance.condition
    stages = template.cached_stages
    facts = {"amount": amount, "floor_value": 0, "stage": 0, "last": 0}
    if not template.is_clash_lock:
        facts["ceiling"] = max(
            1, instance.severity + max(amount, 0), *(s.severity_threshold or 0 for s in stages)
        )
        return template.meter_preset or "severity", facts, stages, []
    limits = intervals(template, stages)
    stage = stages.index(instance.current_stage) if instance.current_stage_id else 0
    facts.update(
        floor_value=limits[stage], ceiling=limits[stage + 1], stage=stage, last=len(limits) - 2
    )
    return template.meter_preset or "grip", facts, stages, limits


def cooldown(instance, event):
    """The published clock determines the freeform and first-round window."""
    key, facts, _, _ = _inputs(instance)
    rule = select(
        definition(instance, key, slot="severity"), event, {**facts, "value": instance.severity}, ""
    )
    if rule is None:
        msg = "A condition preset must define both attempt clocks."
        raise ValidationError(msg)
    return rule[1].seconds


def projection(instance):
    key, facts, _, _ = _inputs(instance)
    data = project(instance, key, instance.severity, facts=facts, slot="severity")
    data.update(
        stage=instance.current_stage.name if instance.current_stage_id else "", owner=instance.pk
    )
    return data


def move(instance, event, amount=0, *, role="", effects=None):
    """Return resulting severity and stage. The caller owns native stage entry and removal."""
    key, facts, stages, limits = _inputs(instance, amount)
    transition = advance(
        instance,
        key,
        event,
        instance.severity,
        facts=facts,
        role=role,
        start=event == meter_keys.APPLY,
        slot="severity",
    )
    if effects is not None:
        effects.extend(transition.effects)
    severity = int(transition.value)
    stage = instance.current_stage
    for effect in transition.effects:
        if effect == meter_keys.RELEASE:
            return 0, None
        if effect in ("recover", "worsen"):
            index = facts["stage"] + (1 if effect == meter_keys.WORSEN else -1)
            if not 0 <= index < len(stages):
                msg = "Grip edge has no destination stage."
                raise ValidationError(msg)
            stage = stages[index]
            facts.update(
                stage=index, floor_value=limits[index], ceiling=limits[index + 1], value=severity
            )
            _, _, start = bounds(definition(instance, key, slot="severity"), facts)
            severity = int(start)
    return severity, stage


def close_grip(instance):
    """Retire the context before SET_NULL so a freed grip never becomes a standalone lock."""
    from world.combat.constants import ClashResolution, ClashStatus, LockPcRole  # noqa: PLC0415

    for clash in instance.lock_contexts.filter(status=ClashStatus.ACTIVE):
        clash.status = ClashStatus.RESOLVED
        clash.resolved_round = clash.encounter.round_number
        clash.resolution = (
            ClashResolution.PC_MARGINAL
            if clash.lock_pc_role == LockPcRole.ESCAPING
            else ClashResolution.NPC_MARGINAL
        )
        clash.save(update_fields=["status", "resolved_round", "resolution"])


def move_grip(instance, event, amount, *, role=""):
    """Save the resulting stage once, with its own native entry hooks."""
    from django.utils import timezone  # noqa: PLC0415

    from world.conditions.services import (  # noqa: PLC0415
        _emit_stage_advanced,
        _invalidate_condition_handler,
        _resolve_deferred_death_on_expiry,
        get_ic_now,
    )

    previous = instance.current_stage
    was_faded = instance.resolved_at is not None
    effects = []
    instance.severity, instance.current_stage = move(
        instance, event, amount, role=role, effects=effects
    )
    if not instance.severity:
        instance.resolved_at = get_ic_now() or timezone.now()
    if previous != instance.current_stage:
        instance.stage_rounds_remaining = (
            instance.current_stage.rounds_to_next if instance.current_stage else None
        )
    instance.save(
        update_fields=["severity", "current_stage", "resolved_at", "stage_rounds_remaining"]
    )
    _invalidate_condition_handler(instance.target)
    if instance.resolved_at and event != meter_keys.CONTEST:
        close_grip(instance)
    if previous != instance.current_stage:
        _emit_stage_advanced(instance, previous)
    if instance.resolved_at is not None and not was_faded:
        _resolve_deferred_death_on_expiry(instance.target, instance.condition)
    return effects
