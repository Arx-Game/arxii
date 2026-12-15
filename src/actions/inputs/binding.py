"""``bind_inputs``: the one check of what an action was given (#5350).

``Action.run()`` and the round declaration path call it before anything else happens. Each
declared input is found, checked by its shape's ``admits`` and then by what the act needs of
it. The first failure raises ``InputRefused`` with a shared line; a not-found line quotes
only what the client sent, never a name the server looked up.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from evennia.objects.models import ObjectDB

from actions.errors import (
    NOT_IN_ROOM_MESSAGE,
    REASON_TEMPLATES,
    TARGET_INVALID_MESSAGE,
    TARGET_MISSING_MESSAGE,
    InputRefused,
    not_found,
)
from actions.inputs.kinds import Choice, Flag, InputKind, Number, ShapedInput, Target, Text
from actions.inputs.requirements import Requirement
from actions.inputs.shapes import PersonSeen, label_of
from actions.kwarg_parsing import truthy_kwarg
from actions.types import PersonInput
from commands.exceptions import CommandError
from commands.parsing import parse_choice, parse_whole_number

if TYPE_CHECKING:
    from collections.abc import Mapping

    from actions.base import Action

# What an input that was not given is bound to: nothing, so its key stays out of the kwargs.
_ABSENT = object()


@dataclass
class OfferedRow:
    """One entry of the web picker's list: the value, its label, and whether it can be used."""

    value: Any
    label: str
    available: bool = True
    reasons: list[str] = field(default_factory=list)


def bind_inputs(
    action: Action,
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, as ``Action.run`` takes it
    kwargs: dict[str, Any],
    *,
    labels: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """``kwargs`` with each of the action's declared inputs resolved.

    A web id (under the input's ``web_key``) is looked up and then passed to ``admits``. An
    object is passed to ``admits`` again, whoever resolved it. Typed text is matched with
    ``named`` and taken only when it names one thing. ``labels`` holds the label the client
    showed for each id, keyed as the id is, and is what a not-found line quotes. Keys the
    action does not declare, and the web id keys, pass through untouched. An action that
    declares nothing is returned as it came.

    Raises:
        InputRefused: On the first input that is missing, not found, refused by a
            requirement, or out of range.
    """
    declared = action.inputs
    needs = action.needs
    if not declared and not needs:
        return dict(kwargs)
    bound: dict[str, Any] = {}
    result = dict(kwargs)
    for name, kind in declared.items():
        value = _bind_one(action, actor, name, kind, kwargs, bound, labels or {})
        if value is not _ABSENT:
            bound[name] = value
            result[name] = value
    for requirement in needs:
        _require(action, actor, requirement, None)
    return result


def _bind_one(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: InputKind,
    kwargs: dict[str, Any],
    bound: dict[str, Any],
    labels: Mapping[str, str],
) -> object:
    if isinstance(kind, ShapedInput):
        return _bind_shaped(action, actor, name, kind, kwargs, bound, labels)
    raw = kwargs.get(name)
    if isinstance(kind, Flag):
        return truthy_kwarg(raw)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return _absent_option(name, kind)
    if isinstance(kind, Choice):
        return _bind_choice(name, kind, raw)
    if isinstance(kind, Number):
        return _bind_number(name, kind, raw)
    return str(raw) if isinstance(kind, Text) else raw


def _absent_option(name: str, kind: InputKind) -> object:
    """What an option left out is bound to: nothing when optional, else the line that asks."""
    if kind.optional:
        return _ABSENT
    if isinstance(kind, Choice):
        _choice(name, kind, "")
    if isinstance(kind, Number):
        _number(name, kind, "")
    raise InputRefused(TARGET_MISSING_MESSAGE)


def _choice(name: str, kind: Choice, text: str) -> Any:
    """The enum member ``text`` names, with the one line ``parse_choice`` words."""
    try:
        return kind.enum(parse_choice(name, text, [member.value for member in kind.enum]))
    except CommandError as exc:
        raise InputRefused(exc.msg) from exc


def _bind_choice(name: str, kind: Choice, raw: object) -> Any:
    return _choice(name, kind, str(raw.value if isinstance(raw, kind.enum) else raw))


def _number(name: str, kind: Number, text: str) -> int:
    """``text`` as a whole number in range, with the lines ``parse_whole_number`` words."""
    try:
        if kind.reader is not None and text.strip():
            text = str(kind.reader(text))
        return parse_whole_number(name, text, minimum=kind.minimum, maximum=kind.maximum)
    except CommandError as exc:
        raise InputRefused(exc.msg) from exc


def _bind_number(name: str, kind: Number, raw: object) -> int:
    if isinstance(raw, bool):
        return _number(name, kind, "")
    return _number(name, kind, str(raw))


def _bind_shaped(  # noqa: PLR0913, C901 - the one place a shaped input is read and checked
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: ShapedInput,
    kwargs: dict[str, Any],
    bound: dict[str, Any],
    labels: Mapping[str, str],
) -> object:
    shape = kind.shape
    web_key = kind.web_key(name)
    raw = kwargs.get(name)
    raw_id = kwargs.get(web_key) if _blank(raw) else None
    if _blank(raw) and _blank(raw_id):
        default = kind.default if isinstance(kind, Target) else None
        if kind.optional and default is None:
            return _ABSENT
        return _default_or_missing(actor, kind, default, bound)
    if shape.needs_room and actor.location is None:
        raise InputRefused(NOT_IN_ROOM_MESSAGE)
    quoted = labels.get(web_key) or labels.get(name)
    if not _blank(raw_id):
        found = shape.lookup_id(actor, raw_id)
        quoted = quoted or str(raw_id)
        if found is None:
            raise not_found(quoted)
    elif isinstance(raw, str):
        matches = shape.named(actor, raw, bound)
        if len(matches) != 1:
            raise not_found(quoted or raw)
        found = matches[0]
    else:
        found = raw
        quoted = quoted or label_of(found)
    if not shape.admits(actor, found, bound):
        raise not_found(quoted)
    if isinstance(shape, PersonSeen) and shape.not_self and _is_actor(actor, found):
        raise InputRefused(TARGET_INVALID_MESSAGE)
    for requirement in kind.needs:
        _require(action, actor, requirement, found)
    return found


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _is_actor(actor: ObjectDB, found: object) -> bool:
    character = found.character if isinstance(found, PersonInput) else found
    return isinstance(character, ObjectDB) and character.pk == actor.pk


def _default_or_missing(
    actor: ObjectDB,
    kind: ShapedInput,
    default: Any,
    bound: dict[str, Any],
) -> object:
    """The input's default shape's first entry, else the line that asks for a target."""
    if (default or kind.shape).needs_room and actor.location is None:
        raise InputRefused(NOT_IN_ROOM_MESSAGE)
    offered = default.offered(actor, bound) if default is not None else None
    if offered:
        return offered[0]
    if kind.optional:
        return _ABSENT
    raise InputRefused(TARGET_MISSING_MESSAGE)


def _require(
    action: Action,
    actor: ObjectDB,
    requirement: Requirement,
    value: object,
) -> None:
    miss = requirement.check(actor, value)
    if miss is None:
        return
    reason, values = miss
    # A reason that names the act reads it as the action's own name.
    values.setdefault("act", action.name)
    raise InputRefused(requirement.line, reason, values)


def offered_rows(
    action: Action,
    actor: ObjectDB,
    input_name: str,
    *,
    bound: dict[str, Any] | None = None,
) -> list[OfferedRow]:
    """The web picker's list for one input of ``action``.

    Every entry the input's shape admits is listed. One that fails a requirement is listed
    with ``available=False`` and the reason, never left out. An input whose shape has no local
    list gives an empty list. ``bound`` holds the inputs already chosen, for a shape such as
    ``WornBy`` that reads one.
    """
    kind = action.inputs.get(input_name)
    if not isinstance(kind, ShapedInput):
        return []
    entries = kind.shape.offered(actor, bound or {}) or []
    rows: list[OfferedRow] = []
    for entry in entries:
        reasons: list[str] = []
        for requirement in kind.needs:
            miss = requirement.check(actor, entry)
            if miss is not None:
                reason, values = miss
                values.setdefault("act", action.name)
                reasons.append(REASON_TEMPLATES[reason].format(**values))
        rows.append(OfferedRow(entry, label_of(entry), available=not reasons, reasons=reasons))
    return rows
