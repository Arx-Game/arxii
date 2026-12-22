"""Pure shared arithmetic. The editor preview and the game call the same function."""

import ast
from dataclasses import asdict, dataclass, field
from typing import Any, Self

from django.core.exceptions import ValidationError

from world.mechanics.meters import keys as meter_keys

from .constants import Direction
from .expressions import Formula, Number, number, parse

EDGES = {"lower", "upper", "cross"}
DIRECTIONS = set(Direction.values)


@dataclass(frozen=True)
class Rule:
    event: str
    delta: Formula = 0
    when: Formula = "True"
    effects: tuple[str, ...] = ()
    role: str = ""
    seconds: int = 0
    rounds: int = 0
    priority: int = 0
    once: bool = False
    threshold: Formula | None = None
    direction: str = "both"
    reset: Formula | None = None
    close: bool = False
    shared: bool = False
    clock: str = ""
    poses: int = 0
    cost: Formula = 0
    difficulty: Formula = 0
    carry: bool = False

    def validate(self) -> None:
        if not self.event or self.direction not in DIRECTIONS:
            msg = "Choose an event and valid crossing direction."
            raise ValidationError(msg)
        if self.event == meter_keys.CROSS and self.threshold is None:
            msg = "A milestone requires a threshold."
            raise ValidationError(msg)
        if min(self.seconds, self.rounds, self.poses) < 0:
            msg = "Negative cooldown."
            raise ValidationError(msg)
        if (self.close and self.reset is not None) or (self.carry and self.reset is None):
            msg = "Invalid close, carry or reset combination."
            raise ValidationError(msg)
        if not isinstance(self.effects, (tuple, list)) or not all(
            isinstance(e, str) and e for e in self.effects
        ):
            msg = "Effects must be a list of operation names."
            raise ValidationError(msg)
        for formula in (
            self.when,
            self.delta,
            self.threshold,
            self.reset,
            self.cost,
            self.difficulty,
        ):
            if formula is not None:
                parse(str(formula))


@dataclass(frozen=True)
class MeterSpec:
    key: str
    family: str
    label: str
    low: Formula
    high: Formula
    start: Formula
    rules: tuple[Rule, ...]
    two_way: bool = True
    lower_label: str = ""
    upper_label: str = ""
    duration_seconds: int = 0
    duration_rounds: int = 0
    tick_seconds: int = 0
    tick_rounds: int = 0

    def validate(self) -> None:
        if not self.key or not self.label or not self.rules:
            msg = "A meter needs a key, label and rules."
            raise ValidationError(msg)
        for formula in (self.low, self.high, self.start):
            parse(str(formula))
        self._validate_range()
        if (
            min(self.duration_seconds, self.duration_rounds, self.tick_seconds, self.tick_rounds)
            < 0
        ):
            msg = "Meter durations must be nonnegative."
            raise ValidationError(msg)
        events = {rule.event for rule in self.rules}
        if (self.duration_seconds or self.duration_rounds) and meter_keys.EXPIRE not in events:
            msg = "Choose an expiry outcome."
            raise ValidationError(msg)
        if (self.tick_seconds or self.tick_rounds) and meter_keys.TICK not in events:
            msg = "Choose a tick rule."
            raise ValidationError(msg)
        seen = set()
        for rule in self.rules:
            rule.validate()
            identity = (
                rule.event,
                rule.role,
                rule.when,
                rule.priority,
                rule.threshold,
                rule.direction,
            )
            if identity in seen:
                msg = "Duplicate meter rule."
                raise ValidationError(msg)
            seen.add(identity)

    def _validate_range(self) -> None:
        """Validate literal inputs and derived constants before a live owner exists."""
        names = {
            node.id
            for formula in (self.low, self.high, self.start)
            for node in ast.walk(parse(str(formula)))
            if isinstance(node, ast.Name)
        }
        if names <= {"low", "high"}:
            low, high, _ = bounds(self, {})
            for rule in self.rules:
                if isinstance(rule.threshold, (int, float)) and not low <= rule.threshold <= high:
                    msg = "Milestone outside the meter."
                    raise ValidationError(msg)

    def data(self) -> dict[str, Any]:
        data = asdict(self)
        data["rules"] = [{**asdict(rule), "effects": list(rule.effects)} for rule in self.rules]
        return data

    @classmethod
    def load(cls, data: dict[str, Any]) -> Self:
        try:
            rules = tuple(Rule(**row) for row in data["rules"])
            spec = cls(**{**data, "rules": rules})
            spec.validate()
        except (TypeError, KeyError, ValueError, AttributeError) as exc:
            msg = "Invalid meter configuration: %(error)s"
            raise ValidationError(msg, params={"error": str(exc)}) from exc
        return spec


@dataclass(frozen=True)
class Transition:
    before: Number
    value: Number
    raw: Number
    effects: tuple[str, ...] = ()
    allowed: bool = True
    closed: bool = False
    matched: tuple[int, ...] = ()
    cost: Number = 0
    difficulty: Number = 0
    context: dict = field(default_factory=dict)

    @classmethod
    def denied(cls, value: Number) -> Self:
        return cls(value, value, value, allowed=False)


def bounds(spec, facts):
    low = number(spec.low, facts)
    high = number(spec.high, {**facts, "low": low})
    if low >= high:
        msg = "Meter bounds must increase."
        raise ValidationError(msg)
    start = number(spec.start, {**facts, "low": low, "high": high})
    if not low <= start <= high:
        msg = "Starting value outside meter."
        raise ValidationError(msg)
    return low, high, start


def select(spec, event, context, role):
    matches = [
        (i, r)
        for i, r in enumerate(spec.rules)
        if r.event == event and (not r.role or r.role == role) and number(r.when, context)
    ]
    if not matches:
        return None
    matches.sort(key=lambda item: (bool(item[1].role), item[1].priority), reverse=True)
    idx, rule = matches[0]
    if len(matches) > 1 and (matches[1][1].role, matches[1][1].priority) == (
        rule.role,
        rule.priority,
    ):
        msg = "Ambiguous meter rules. Give one a higher priority."
        raise ValidationError(msg)
    return idx, rule


def _crossed(direction, before, after, threshold):
    if direction == meter_keys.ABOVE:
        return before <= threshold < after
    if direction == meter_keys.BELOW:
        return before >= threshold > after
    if after > before:
        return direction in {"up", "both"} and before < threshold <= after
    return direction in {"down", "both"} and after <= threshold < before


def milestones(spec, context, role, fired):
    before, after = context["before"], context["value"]
    order = 1 if after > before else -1
    hits = []
    for i, rule in enumerate(spec.rules):
        if (
            rule.event != meter_keys.CROSS
            or (rule.role and rule.role != role)
            or (rule.once and i in fired)
        ):
            continue
        threshold = number(rule.threshold, context)
        if _crossed(rule.direction, before, after, threshold) and number(rule.when, context):
            hits.append((order * threshold, -rule.priority, i, rule))
    return [(i, rule) for _, _, i, rule in sorted(hits)]


def preview(spec, event, value, *, facts=None, role="", start=False, fired=()):  # noqa: PLR0913
    if event in EDGES:
        msg = "Endpoints are reached by movement only."
        raise ValidationError(msg)
    context = {**(facts or {}), "value": value, "before": value}
    low, high, initial = bounds(spec, context)
    before = initial if start else value
    context.update(low=low, high=high, start=initial, before=before, value=before)
    found = select(spec, event, context, role)
    if found is None:
        return Transition.denied(value)
    index, action = found
    if action.once and index in fired:
        return Transition.denied(value)
    raw = number(before + number(action.delta, context), context)
    after = max(low, min(high, raw))
    context.update(raw=raw, value=after, overshoot=abs(raw - after), delta=after - before)
    matches = [found, *milestones(spec, context, role, fired)]
    endpoint = (
        "lower"
        if before > low and after == low
        else "upper"
        if before < high and after == high
        else ""
    )
    edge = select(spec, endpoint, context, role) if endpoint else None
    if edge and not (edge[1].once and edge[0] in fired):
        matches.append(edge)
    return _finish(matches, context, spec, role, fired)


def _carry_reset(after, context, spec, role, fired):
    destination = after + context["raw"] - context["value"]
    if not context["low"] < destination < context["high"]:
        msg = "Carry cannot reach a second endpoint."
        raise ValidationError(msg)
    crossing = {**context, "before": after, "value": destination}
    return destination, milestones(spec, crossing, role, fired)


def _finish(matches, context, spec, role, fired):
    matched = []
    effects = []
    after = context["value"]
    action = matches[0][1]
    for index, rule in matches:
        matched.append(index)
        effects.extend(rule.effects)
        if rule.reset is not None:
            after = number(rule.reset, context)
            if rule.carry:
                after, crossed = _carry_reset(after, context, spec, role, (*fired, *matched))
                for hit, milestone in crossed:
                    matched.append(hit)
                    effects.extend(milestone.effects)
            if not context["low"] <= after <= context["high"]:
                msg = "Reset exceeds meter bounds."
                raise ValidationError(msg)
            break
        if rule.close:
            break
    context.update(cost=number(action.cost, context), difficulty=number(action.difficulty, context))
    return Transition(
        context["before"],
        after,
        context["raw"],
        tuple(effects),
        closed=rule.close,
        matched=tuple(matched),
        cost=context["cost"],
        difficulty=context["difficulty"],
        context=context,
    )
