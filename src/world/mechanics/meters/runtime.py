"""Coordinate the shared transition with a locked native owner and its attempt history."""

from contextvars import ContextVar
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import keys as meter_keys
from .engine import Transition, bounds, preview, select
from .expressions import number
from .models import MeterFiredRule, MeterReceiptRule, MeterState
from .publication import definition_row, ensure_revision, execute_flow, initial

_ACTIVE = ContextVar("active_meter_owners", default=())


def _owned_by(owner):
    return {"owner_type": owner._meta.label_lower, "owner_id": str(owner.pk)}  # noqa: SLF001 - Django model metadata


def _identity(owner, key, slot):
    return {**_owned_by(owner), "slot": slot or key}


# The owner is an identity-mapped row, so what it remembers lives exactly as long as it does.
# Only ``_lock`` creates a state, and it clears the entry; ``advance`` clears it on a failure.
_STATES = "_meter_states"


def _state(owner, key, slot):
    """The owner's meter state, or None. One query the first time, none after that."""
    if owner is None or not owner.pk:
        return None
    cache = owner.__dict__.setdefault(_STATES, {})
    name = slot or key
    if name not in cache:
        cache[name] = (
            MeterState.objects.select_related("revision")
            .filter(**_identity(owner, key, slot))
            .first()
        )
    return cache[name]


def _forget(owner, key, slot):
    owner.__dict__.get(_STATES, {}).pop(slot or key, None)


def start_over(owner):
    """Drop every meter of ``owner``, so that each opens again as it does on a new row."""
    MeterState.objects.filter(**_owned_by(owner)).delete()
    owner.__dict__.pop(_STATES, None)


def definition(owner, key, *, slot=""):
    state = _state(owner, key, slot)
    if state and not state.closed:
        return state.revision.spec
    row = definition_row(key)
    if row is None:
        return initial(key)
    if not row.published_id:
        msg = "Unpublished meter."
        raise ValidationError(msg)
    return row.published.spec


def project(owner, key, value, *, facts=None, slot=""):
    spec = definition(owner, key, slot=slot)
    low, high, _ = bounds(spec, {**(facts or {}), "value": value, "before": value})
    return {
        "label": spec.label,
        "low": low,
        "high": high,
        "value": value,
        "lower_label": spec.lower_label,
        "upper_label": spec.upper_label,
        "two_way": spec.two_way,
    }


def _actor_id(actor):
    if actor is None:
        return ""
    if isinstance(actor, (str, int)):
        return str(actor)
    return f"{actor._meta.label_lower}:{actor.pk}"  # noqa: SLF001 - Django model metadata


def _ready(state, rule, actor, round_number, pose):
    if not state or not (rule.seconds or rule.rounds or rule.poses):
        return True
    attempts = state.receipts.filter(clock=rule.clock or rule.event, at__gte=state.started_at)
    if not rule.shared:
        attempts = attempts.filter(actor=_actor_id(actor))
    last = attempts.order_by("-at", "-pk").first()
    if not last:
        return True
    if round_number is not None and last.round_number is not None and rule.rounds:
        return round_number - last.round_number >= rule.rounds
    if pose is not None and last.pose is not None and rule.poses:
        return pose - last.pose >= rule.poses
    return (timezone.now() - last.at).total_seconds() >= rule.seconds


def available(  # noqa: PLR0913 - same inputs as advance
    owner, key, event, *, role="", actor=None, round_number=None, facts=None, slot="", pose=None
):
    state = _state(owner, key, slot)
    spec = definition(owner, key, slot=slot)
    choice = select(spec, event, facts or {}, role)
    return bool(choice and _ready(state, choice[1], actor, round_number, pose))


def _lock(owner, key, slot, round_number, start):
    identity = _identity(owner, key, slot)
    _forget(owner, key, slot)
    state = MeterState.objects.select_for_update().filter(**identity).first()
    if state is None:
        state, _ = MeterState.objects.select_for_update().get_or_create(
            **identity, defaults={"revision": ensure_revision(key), "first_round": round_number}
        )
        return state, start
    if state.closed and start:
        state.revision = ensure_revision(key)
        state.started_at = timezone.now()
        state.first_round = round_number
        state.fired_rules.all().delete()
        state.closed = False
        state.save()
        return state, True
    return state, False


def _fired(state, spec):
    """Positions of the once-only rules already used. Only such rules ever read this."""
    if not any(rule.once for rule in spec.rules):
        return ()
    return set(state.fired_rules.values_list("rule__position", flat=True))


def _dispatch(revision, owner, actor, result, operations):
    for effect in result.effects:
        if effect in revision.flows:
            execute_flow(revision.flows[effect], owner, actor, result)
        elif operations is not None:
            if effect not in operations:
                msg = "Missing required meter operation: %(effect)s"
                raise ValidationError(msg, params={"effect": effect})
            operations[effect](result)


@transaction.atomic
def advance(owner, key, event, value, **kwargs):
    """Serialize a move. The caller persists the value when no native field is supplied."""
    try:
        return _advance(owner, key, event, value, **kwargs)
    except BaseException:
        _forget(owner, key, kwargs.get("slot", ""))
        raise


def _advance(  # noqa: PLR0913 - explicit domain inputs
    owner,
    key,
    event,
    value,
    *,
    facts=None,
    role="",
    actor=None,
    round_number=None,
    token=None,
    operations=None,
    slot="",
    start=False,
    field=None,
    pose=None,
):
    if not owner.pk:
        msg = "Save the meter owner before moving it."
        raise ValidationError(msg)
    current = (
        type(owner)  # noqa: SLF001
        ._base_manager.select_for_update()
        .values_list(field or "pk", flat=True)
        .get(pk=owner.pk)
    )
    if field:
        value = current
    state, opening = _lock(owner, key, slot, round_number, start)
    if state.pk in _ACTIVE.get():
        msg = "Recursive meter input."
        raise ValidationError(msg)
    if state.closed or (token is not None and state.receipts.filter(token=str(token)).exists()):
        return Transition.denied(value)
    revision = state.revision
    spec = revision.spec
    fired = _fired(state, spec)
    result = preview(spec, event, value, facts=facts, role=role, start=opening, fired=fired)
    if not result.allowed:
        return result
    rule = spec.rules[result.matched[0]]
    if not _ready(state, rule, actor, round_number, pose):
        return Transition.denied(value)
    if field:
        setattr(owner, field, result.value)
        owner.save(update_fields=[field])
    rows = revision.rules
    MeterFiredRule.objects.bulk_create(
        (MeterFiredRule(state=state, rule=rows[i]) for i in result.matched if spec.rules[i].once),
        ignore_conflicts=True,
    )
    if result.closed:
        state.closed = True
        state.save(update_fields=["closed"])
    receipt = state.receipts.create(
        token=str(token if token is not None else uuid4()),
        actor=_actor_id(actor),
        clock=rule.clock or event,
        round_number=round_number,
        pose=pose,
        before=result.before,
        value=result.value,
    )
    MeterReceiptRule.objects.bulk_create(
        MeterReceiptRule(receipt=receipt, rule=rows[i], order=order)
        for order, i in enumerate(result.matched)
    )
    result.context.update(
        event=event,
        role=role,
        revision=revision.pk,
        owner_id=owner.pk,
        attempt=receipt.token,
        rules=result.matched,
        final_value=result.value,
    )
    marker = _ACTIVE.set((*_ACTIVE.get(), state.pk))
    try:
        _dispatch(revision, owner, actor, result, operations)
    finally:
        _ACTIVE.reset(marker)
    return result


def difficulty_adjustment(spec, event, role, facts):
    """Determine a roll modifier before the outcome is known."""
    formulas = {
        rule.difficulty
        for rule in spec.rules
        if rule.event == event and (not rule.role or rule.role == role)
    }
    if not formulas:
        return 0
    if len(formulas) > 1:
        msg = "Every outcome of the same attempt must use the same difficulty."
        raise ValidationError(msg)
    return int(number(formulas.pop(), facts))


def clock_event(state, spec, round_number, now):
    """Expiry takes precedence over a simultaneous tick. Each interval has one input ID."""
    age = (now - state.started_at).total_seconds()
    rounds = 0
    if round_number is not None and state.first_round is not None:
        rounds = max(0, round_number - state.first_round)
    if (spec.duration_rounds and rounds >= spec.duration_rounds) or (
        spec.duration_seconds and age >= spec.duration_seconds
    ):
        return meter_keys.EXPIRE, "expiry"
    if round_number is not None and spec.tick_rounds and rounds >= spec.tick_rounds:
        return meter_keys.TICK, f"round-{rounds // spec.tick_rounds}"
    if round_number is None and spec.tick_seconds and age >= spec.tick_seconds:
        return meter_keys.TICK, f"time-{int(age // spec.tick_seconds)}"
    return None


@transaction.atomic
def advance_clock(owner, key, field, *, round_number=None, **kwargs):
    """Offer the current clock interval to a domain's round or elapsed-time job."""
    slot = kwargs.get("slot", "")
    state = _state(owner, key, slot)
    if not state or state.closed:
        return None
    spec = state.revision.spec
    due = clock_event(state, spec, round_number, timezone.now())
    if not due:
        return None
    event, window = due
    return advance(
        owner,
        key,
        event,
        0,
        field=field,
        round_number=round_number,
        token=f"clock:{state.started_at.isoformat()}:{window}",
        **kwargs,
    )
