"""``bind_inputs``: the one check of what an action was given (#5350).

``Action.run()`` and the round declaration path call it before anything else happens. Each
declared input is found, checked by its shape's ``admits`` and then by what the act needs of
it. The first failure raises ``InputRefused`` with a shared line; a not-found line quotes
only what the client sent, never a name the server looked up.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging
import re
from typing import TYPE_CHECKING, Any, cast

from django.conf import settings
from django.db.models import Choices
from evennia.objects.models import ObjectDB

from actions.errors import (
    NOT_IN_ROOM_MESSAGE,
    REASON_TEMPLATES,
    TARGET_INVALID_MESSAGE,
    TARGET_MISSING_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
    TEXT_INVALID_MESSAGE,
    InputRefused,
    RefusalReason,
    not_found,
)
from actions.inputs.kinds import (
    Choice,
    Flag,
    InputKind,
    Number,
    Pair,
    PairValue,
    ShapedInput,
    Target,
    Text,
)
from actions.inputs.requirements import Requirement
from actions.inputs.shapes import PersonSeen, Shape, label_of, perceives
from actions.kwarg_parsing import truthy_kwarg
from actions.target_menu_types import INPUT_CONTAINER_ITEM, INPUT_OWNER_PERSONA, MENU_TARGET_KEY
from actions.types import PersonInput
from commands.exceptions import CommandError
from commands.parsing import choice_refusal, parse_whole_number
from world.checks.exceptions import ModifierConfigError
from world.items.models import ItemInstance

if TYPE_CHECKING:
    from collections.abc import Mapping

    from actions.base import Action
    from actions.inputs.requirements import Miss

logger = logging.getLogger(__name__)

# ``2-lantern``: the number first, the way the numbered list prints it.
_NUMBER_FIRST = re.compile(r"(?P<number>\d+)-(?P<name>.*)", re.ASCII)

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

    Inputs are bound in the order the action declares them, and ``bound`` holds those already
    resolved, so an action declares an input after every input its shape reads
    (``Shape.reads``). A web id (under the input's ``web_key``) is looked up and then passed
    to ``admits``. An object is passed to ``admits`` again, whoever resolved it. Typed text
    is matched with ``named`` and taken only when it names one thing. ``labels`` holds the
    label the client showed for each id, keyed as the id is, and is what a not-found line
    quotes. Keys the action does not declare, and the web id keys, pass through untouched.
    An action that declares nothing is returned as it came. An input's ``wire`` also writes
    what the bound value means under the other keys the action's body reads.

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
    source, labels = _with_wire_context(action, kwargs, labels or {})
    source = _with_text_keys(action, source)
    typed_menu = MENU_TARGET_KEY in kwargs
    for name, kind in declared.items():
        value = _bind_one(action, actor, name, kind, source, bound, labels)
        if value is _ABSENT:
            continue
        bound[name] = value
        # A typed menu's item wire is read again by the item machinery after the intent event,
        # so a flow that redirects the target is honoured; what it found here only checks the
        # call, and is not put beside the wire as a second target.
        if not (typed_menu and isinstance(kind, Target)):
            result[name] = value
            if kind.wire is not None:
                result.update(kind.wire(value))
    for requirement in needs:
        _require(action, actor, requirement, None)
    return result


def find_named(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, as ``bind_inputs`` takes it
    shape: Shape,
    typed: str,
) -> Any:
    """The one thing ``typed`` names for ``actor`` among what ``shape`` admits.

    For a command whose action is chosen only after the name is read, so no form can bind it.
    Refuses as a bound input is refused: ``'<typed>' not found.``, or the numbered list when
    several match.

    Raises:
        InputRefused: On a name that finds nothing or several things.
    """
    if shape.needs_room and actor.location is None:
        raise InputRefused(NOT_IN_ROOM_MESSAGE)
    found = _pick(shape, actor, typed, {}, typed)
    if not shape.admits(actor, found, {}):
        raise not_found(typed)
    return found


def _with_text_keys(action: Action, kwargs: dict[str, Any]) -> dict[str, Any]:
    """``kwargs`` with each input's value read from the first of its ``text_keys`` the client
    sent, when the key the input is typed under holds nothing. The client's own key stays.

    A pair whose halves name text keys is read from them too (``resonance`` and ``strength``
    for ``kindle``), as the dict the pair is sent as. A number sent under a shaped input's own
    name is the row's number, as it would be typed (``substance: 5``)."""
    read = {
        name: next((kwargs[key] for key in kind.text_keys if not _blank(kwargs.get(key))), None)
        for name, kind in action.inputs.items()
        if kind.text_keys and _blank(kwargs.get(name))
    }
    found = {name: value for name, value in read.items() if value is not None}
    found.update(_pairs_from_text_keys(action, {**kwargs, **found}))
    found.update(_numbers_as_typed(action, {**kwargs, **found}))
    return {**kwargs, **found} if found else kwargs


def _pairs_from_text_keys(action: Action, kwargs: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each pair the client sent as its halves' own text keys, as the dict it is bound from."""
    found: dict[str, dict[str, Any]] = {}
    for name, kind in action.inputs.items():
        if not isinstance(kind, Pair) or not _blank(kwargs.get(name)):
            continue
        sent = {
            half.kwarg_for_web or place: value
            for place, half in (("first", kind.first), ("second", kind.second))
            if (
                value := next(
                    (kwargs[k] for k in half.text_keys if not _blank(kwargs.get(k))), None
                )
            )
            is not None
        }
        if sent:
            found[name] = sent
    return found


def _numbers_as_typed(action: Action, kwargs: dict[str, Any]) -> dict[str, str]:
    """A whole number sent under a shaped input's name, as the digits a player would type."""
    return {
        name: str(kwargs[name])
        for name, kind in action.inputs.items()
        if isinstance(kind, ShapedInput)
        and name not in kind.id_keys
        and _is_number(kwargs.get(name))
    }


def _is_number(raw: object) -> bool:
    return isinstance(raw, int) and not isinstance(raw, bool)


def _with_wire_context(
    action: Action, kwargs: dict[str, Any], labels: Mapping[str, str]
) -> tuple[dict[str, Any], Mapping[str, str]]:
    """``kwargs`` and ``labels`` with the owner and the container an item wire carries inside
    it also under the keys the action's inputs read them from.

    The web names an item and where it is in one wire, and a typed line names them as two
    inputs; this is the one place the wire is read as both, so each is found and refused by the
    same shape and quoted as the item the client showed.
    """
    wire = kwargs.get(MENU_TARGET_KEY)
    if not isinstance(wire, dict):
        return kwargs, labels
    read = {
        key
        for name, kind in action.inputs.items()
        if isinstance(kind, ShapedInput)
        for key in kind.web_keys(name)
    }
    lifted = {
        key: wire[key]
        for key in (INPUT_OWNER_PERSONA, INPUT_CONTAINER_ITEM)
        if key in read and wire.get(key) is not None and kwargs.get(key) is None
    }
    if not lifted:
        return kwargs, labels
    shown = labels.get(MENU_TARGET_KEY)
    named = {key: shown for key in lifted if shown is not None and key not in labels}
    return {**kwargs, **lifted}, {**labels, **named}


def _bind_one(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: InputKind,
    kwargs: dict[str, Any],
    bound: dict[str, Any],
    labels: Mapping[str, str],
) -> object:
    if kind.many and not isinstance(kind, Flag):
        return _bind_many(action, actor, name, kind, kwargs, bound, labels)
    return _bind_single(action, actor, name, kind, kwargs, bound, labels)


def _bind_single(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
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
    if isinstance(kind, Pair):
        return _bind_pair(action, actor, name, kind, raw, bound)
    if isinstance(kind, Choice):
        return _bind_choice(name, kind, raw)
    if isinstance(kind, Number):
        return _bind_number(name, kind, raw)
    return _bind_text(raw) if isinstance(kind, Text) else raw


def _bind_text(raw: object) -> str:
    """Words as sent. Text the database cannot hold is refused here, for every action (#5759):
    past this point the save would raise and the player would be told nothing."""
    text = str(raw)
    try:
        storable = b"\0" not in text.encode()
    except UnicodeEncodeError:
        storable = False
    if not storable:
        raise InputRefused(TEXT_INVALID_MESSAGE)
    return text


def _entries(name: str, kind: InputKind, kwargs: dict[str, Any]) -> list[dict[str, Any]]:
    """What a ``many`` input was given, as the kwargs one entry would have been given in.

    Typed text is split at commas. A list is taken entry by entry. A shaped input's web ids
    are a list under its web key, one entry each.
    """
    raw = kwargs.get(name)
    if not _blank(raw):
        return [{name: each} for each in _listed(raw)]
    if not isinstance(kind, ShapedInput):
        return []
    for key in kind.web_keys(name):
        if not _blank(kwargs.get(key)) and _is_sent_id(kind, key, kwargs[key]):
            return [{key: each} for each in _listed(kwargs[key])]
    return []


def _is_sent_id(kind: ShapedInput, key: str, raw: object) -> bool:
    """Whether ``raw`` under ``key`` is an id the client sent for ``kind``.

    A key that is one of the input's ``id_keys`` only (``target`` on ``taunt``) carries a
    row's number from the web; anything else there is another caller's value, such as the
    character one action hands another, and is left to the action that reads it.
    """
    if key not in kind.id_keys or key == kind.kwarg_for_web:
        return True
    entries = raw if isinstance(raw, (list, tuple)) else [raw]
    return all(_is_number(each) or (isinstance(each, str) and each.isdigit()) for each in entries)


def _listed(raw: object) -> list[Any]:
    """The entries of ``raw``: comma-separated text, a list, or one value."""
    if isinstance(raw, str):
        return [each.strip() for each in raw.split(",") if each.strip()]
    if isinstance(raw, (list, tuple)):
        return [each for each in raw if not _blank(each)]
    return [raw]


def _bind_many(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: InputKind,
    kwargs: dict[str, Any],
    bound: dict[str, Any],
    labels: Mapping[str, str],
) -> object:
    """Each entry bound as a single value would be; the first that fails refuses.

    A label names the one thing the client showed for an id, so it is kept only when there is
    one entry. A typed entry is quoted as typed.
    """
    entries = _entries(name, kind, kwargs)
    if not entries:
        if not isinstance(kind, ShapedInput):
            return _absent_option(name, kind)
        # A shaped input left out reads its default, which is one value.
        value = _bind_shaped(action, actor, name, kind, kwargs, bound, labels)
        return value if value is _ABSENT else [value]
    quoted = labels if len(entries) == 1 and name not in entries[0] else {}
    values = [_bind_single(action, actor, name, kind, entry, bound, quoted) for entry in entries]
    return [each for each in values if each is not _ABSENT]


def _replaced(kind: InputKind, **changes: Any) -> InputKind:
    """``kind`` with ``changes`` made, as the kind it is (SonarCloud reads ``replace`` as
    returning any dataclass, so the cast states what ``ty`` already knows)."""
    return cast("InputKind", replace(kind, **changes))  # ty: ignore[redundant-cast]


def _missing_half(name: str, half: InputKind) -> InputRefused:
    """The line a half left out is refused with: the half's own, as when it is left out alone."""
    try:
        _absent_option(name, _replaced(half, optional=False))
    except InputRefused as refused:
        return refused
    return InputRefused(TARGET_MISSING_MESSAGE)


def _half(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    half: InputKind,
    kwargs: dict[str, Any],
    bound: dict[str, Any],
) -> Any:
    """One half of a pair, bound as the input it is. Never optional here: a half that may be
    left out is the pair's ``optional_second``."""
    if isinstance(half, ShapedInput):
        half = _replaced(half, optional=False)
    value = _bind_single(action, actor, name, half, kwargs, bound, {})
    if value is _ABSENT:
        raise _missing_half(name, half)
    return value


def _bind_pair(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: Pair,
    raw: object,
    bound: dict[str, Any],
) -> PairValue:
    if isinstance(raw, PairValue):
        return _pair_of_values(action, actor, name, kind, raw, bound)
    if isinstance(raw, dict):
        return _pair_from_dict(action, actor, name, kind, raw, bound)
    return _pair_from_text(action, actor, name, kind, str(raw), bound)


def _pair_of_values(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: Pair,
    value: PairValue,
    bound: dict[str, Any],
) -> PairValue:
    """A pair that was already bound is checked again, half by half."""
    first = _half(action, actor, name, kind.first, {name: value.first}, bound)
    if value.second is None and kind.optional_second:
        return PairValue(first)
    return PairValue(first, _half(action, actor, name, kind.second, {name: value.second}, bound))


def _web_half(half: InputKind, key: str) -> InputKind:
    """``half`` sent under ``key`` (a shaped half's id key) when the half names no key."""
    if isinstance(half, ShapedInput) and half.kwarg_for_web is None:
        return _replaced(half, kwarg_for_web=key)
    return half


def _web_value(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    half: InputKind,
    key: str,
    sent: object,
    bound: dict[str, Any],
) -> Any:
    """One half of a pair the web sent as a dict entry. A shaped half is sent as an id (a
    number or its digits), and anything else is already the thing."""
    half = _web_half(half, key)
    is_id = isinstance(sent, (int, str)) and isinstance(half, ShapedInput)
    return _half(action, actor, name, half, {key if is_id else name: sent}, bound)


def _pair_from_dict(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: Pair,
    sent: dict[str, Any],
    bound: dict[str, Any],
) -> PairValue:
    first_key = kind.first.kwarg_for_web or "first"
    second_key = kind.second.kwarg_for_web or "second"
    first = _web_value(action, actor, name, kind.first, first_key, sent.get(first_key), bound)
    if _blank(sent.get(second_key)) and kind.optional_second:
        return PairValue(first)
    second = _web_value(action, actor, name, kind.second, second_key, sent.get(second_key), bound)
    return PairValue(first, second)


def _try_first_half(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: Pair,
    text: str,
    bound: dict[str, Any],
) -> tuple[Any, InputRefused | None, bool]:
    """The first half read from ``text``, the refusal if any, and whether it counts as found.

    A shaped half is found once its name finds something, however it is refused after. A
    ``Choice`` or ``Number`` half is found when it reads.
    """
    if not text.strip():
        return None, _missing_half(name, kind.first), False
    try:
        return _half(action, actor, name, kind.first, {name: text}, bound), None, True
    except InputRefused as refused:
        found = isinstance(kind.first, ShapedInput) and refused.line != not_found(text).line
        return None, refused, found


def _first_half_and_rest(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: Pair,
    text: str,
    bound: dict[str, Any],
) -> tuple[Any, str | None]:
    """The first half and the text left after it. The whole entry is tried as one name first,
    then each colon from the left; the first split whose first half is found is kept. With none
    found, the first colon splits and the first half refuses as not found."""
    cuts = [len(text), *(at for at, char in enumerate(text) if char == ":")]
    refusals: list[InputRefused | None] = []
    for cut in cuts:
        value, refused, found = _try_first_half(
            action, actor, name, kind, text[:cut].strip(), bound
        )
        refusals.append(refused)
        if found:
            if refused is not None:
                raise refused
            return value, text[cut + 1 :] if cut < len(text) else None
    if len(cuts) == 1 and not kind.optional_second:
        # No colon at all: the half the entry lacks is named before a name that finds nothing
        # (``burn=5`` is points with no resonance, and is asked for the pair, not '5').
        raise _missing_half(name, kind.second)
    raise (refusals[1] if len(refusals) > 1 else refusals[0]) or not_found(text)


def _pair_from_text(  # noqa: PLR0913 - one input needs the actor, the action and what is bound
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: Pair,
    text: str,
    bound: dict[str, Any],
) -> PairValue:
    """A pair typed ``a:b``, split where the first half is found (``_first_half_and_rest``)."""
    first, rest = _first_half_and_rest(action, actor, name, kind, text.strip(), bound)
    if rest is None or not rest.strip():
        if kind.optional_second:
            return PairValue(first)
        raise _missing_half(name, kind.second)
    return PairValue(first, _half(action, actor, name, kind.second, {name: rest.strip()}, bound))


def _absent_option(name: str, kind: InputKind) -> object:
    """What an option left out is bound to: nothing when optional, else the line that asks."""
    if kind.optional:
        return _ABSENT
    if isinstance(kind, Choice):
        _choice(kind.typed_word(name), kind, "")
    if isinstance(kind, Number):
        _number(kind.typed_word(name), kind, "")
    raise InputRefused(TARGET_MISSING_MESSAGE)


def _plain(text: str) -> str:
    """``text`` lower-cased, with runs of spaces and underscores read as one space."""
    return re.sub(r"[\s_]+", " ", text.strip().lower())


def _choice(name: str, kind: Choice, text: str) -> Any:
    """The enum member ``text`` names, with the one line ``choice_refusal`` words.

    A member is named by its value or its label, in any case and with spaces for underscores
    (``left_arm``, ``left arm`` and ``Left Arm`` are one member).
    """
    typed = _plain(text)
    for member in kind.enum:
        names = [member.value, member.name]
        if isinstance(member, Choices):
            names.append(str(member.label))
        if typed in {_plain(each) for each in names}:
            return member
    # The refusal lists the values as a player types them: lowercase.
    values = [str(member.value).lower() for member in kind.enum]
    raise InputRefused(choice_refusal(name, values))


def _bind_choice(name: str, kind: Choice, raw: object) -> Any:
    word = kind.typed_word(name)
    return _choice(word, kind, str(raw.value if isinstance(raw, kind.enum) else raw))


def _number(name: str, kind: Number, text: str, *, typed: bool = True) -> int:
    """``text`` as a whole number in range, with the lines ``parse_whole_number`` words.

    Typed text goes through the kind's reader first; a reader that finds no number in it
    leaves the text empty, which is refused as a missing number. ``typed`` is False for a
    number that was already a number, which is only checked against its range.
    """
    try:
        if typed and kind.reader is not None and text.strip():
            read = kind.reader(text)
            text = "" if read is None else str(read)
        return parse_whole_number(name, text, minimum=kind.minimum, maximum=kind.maximum)
    except CommandError as exc:
        raise InputRefused(exc.msg) from exc


def _bind_number(name: str, kind: Number, raw: object) -> int:
    word = kind.typed_word(name)
    if isinstance(raw, bool):
        return _number(word, kind, "")
    if isinstance(raw, int):
        return _number(word, kind, str(raw), typed=False)
    return _number(word, kind, str(raw))


def _bind_shaped(  # noqa: PLR0913 - the one place a shaped input is read and checked
    action: Action,
    actor: ObjectDB,
    name: str,
    kind: ShapedInput,
    kwargs: dict[str, Any],
    bound: dict[str, Any],
    labels: Mapping[str, str],
) -> object:
    shape = kind.shape
    raw = kwargs.get(name)
    # An input that lists its own name among its ``id_keys`` is sent the row's number under it.
    by_number = name in kind.id_keys and _is_number(raw)
    sent = _sent_id(kind, name, kwargs) if _blank(raw) or by_number else None
    if _blank(raw) and sent is None:
        default = kind.default if isinstance(kind, Target) else None
        if kind.optional and default is None:
            return _ABSENT
        return _default_or_missing(actor, kind, default, bound)
    if shape.needs_room and actor.location is None:
        raise InputRefused(NOT_IN_ROOM_MESSAGE)
    found = _found_and_admitted(actor, shape, name, raw, sent, bound, labels)
    # An object a caller passed in process is bound as a typed name or an id would be; what a
    # name or an id found is already that value.
    found = shape.as_value(found)
    if isinstance(shape, PersonSeen) and shape.not_self and _is_actor(actor, found):
        raise InputRefused(TARGET_INVALID_MESSAGE)
    for requirement in kind.needs:
        _require(action, actor, requirement, found)
    return found


def _found_and_admitted(  # noqa: PLR0913 - one input needs the actor, what it was sent and bound
    actor: ObjectDB,
    shape: Shape,
    name: str,
    raw: object,
    sent: tuple[str, object, str] | None,
    bound: dict[str, Any],
    labels: Mapping[str, str],
) -> Any:
    """The thing a web id, typed text or a passed object names, once the shape admits it."""
    raw_id = sent[1] if sent is not None else None
    quoted = labels.get(sent[0] if sent is not None else "") or labels.get(name)
    if sent is not None:
        found = shape.lookup_id(actor, raw_id, sent[2])
        if found is None:
            raise _unfound(actor, quoted, raw_id, None)
    elif isinstance(raw, str):
        found = _pick(shape, actor, raw, bound, quoted or raw)
    else:
        found = raw
        quoted = quoted or label_of(found)
    if not shape.admits(actor, found, bound):
        raise _unfound(actor, quoted, raw_id, found)
    return found


def _unfound(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    quoted: str | None,
    raw_id: object,
    found: object | None,
) -> InputRefused:
    """The refusal for a thing the actor may not use, quoting what the client showed.

    A client that sent no label is quoted its id, which it chose itself. The typed menu's wire
    is a dict and is never printed: with no label it is quoted the name of the item it points
    at while that item is in the actor's reach and perceived by her, else the number the client
    sent in it, so an item she cannot see reads as an id nobody has and never gives its name
    away. A thing she sees but may not use is refused by the shape's rule, not here.
    """
    if quoted:
        return not_found(quoted)
    if not isinstance(raw_id, dict):
        return not_found(str(raw_id))
    if isinstance(found, ItemInstance) and _in_reach(actor, found):
        return not_found(found.display_name)
    # Out of sight or out of her reach reads as an id nobody has: "not found.", quoting the
    # number the client itself sent, so the line gives no item's name away.
    sent = raw_id.get("target_id")
    return not_found(str(sent)) if sent is not None else InputRefused(TARGET_INVALID_MESSAGE)


def _in_reach(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    item: ItemInstance,
) -> bool:
    """Whether the item is carried by the actor, or lies in her hands or room and is
    perceived by her."""
    if actor.carried_items.get(item.pk) is not None:
        return True
    game_object = item.game_object
    return (
        game_object is not None
        and game_object.location in (actor, actor.location)
        and perceives(actor, game_object)
    )


def _sent_id(
    kind: ShapedInput, name: str, kwargs: dict[str, Any]
) -> tuple[str, object, str] | None:
    """The web id sent for ``name``: the key it came under, the id and the shape suffix of
    that key; the first key the web sent, or None when it sent none."""
    for key, suffix in kind.web_keys(name).items():
        if not _blank(kwargs.get(key)) and _is_sent_id(kind, key, kwargs[key]):
            return key, kwargs[key], suffix
    return None


def _narrowed(text: str) -> tuple[str, int] | None:
    """``("lantern", 2)`` for ``2-lantern``, the way a numbered list is narrowed, else None.

    Evennia's own search reads ``lantern-2`` (``SEARCH_MULTIMATCH_REGEX``); that spelling
    works as it did.
    """
    typed = text.strip()
    for pattern in (_NUMBER_FIRST, re.compile(settings.SEARCH_MULTIMATCH_REGEX, re.IGNORECASE)):
        found = pattern.match(typed)
        if found is not None and found.group("name").strip():
            return found.group("name").strip(), int(found.group("number"))
    return None


def _numbered_list(shape: Shape, typed: str, matches: list[Any]) -> str:
    """The lines Evennia's search words for several matches, numbered across all of them.

    The number is the one ``2-lantern`` narrows by: the place of the row among everything the
    typed name finds, so the numbers read 1 to N whatever the rows are called. Each row prints
    its own label, the name a player types for it.
    """
    lines = [f"More than one match for '{typed}' (please narrow target):"]
    lines.extend(f" {number}-{shape.label(match)}" for number, match in enumerate(matches, 1))
    return "\n".join(lines)


def _choices(shape: Shape, actor: ObjectDB, bound: dict[str, Any]) -> list[str]:
    """The names a typed word could have been, for a shape that lists them, else nothing."""
    if not shape.lists_choices:
        return []
    return [shape.label(row) for row in shape.offered(actor, bound) or []]


def _pick(
    shape: Shape,
    actor: ObjectDB,
    typed: str,
    bound: dict[str, Any],
    quoted: str,
) -> Any:
    """The one thing typed text names among what the shape admits.

    Several matches are refused with the numbered list, and ``2-lantern`` picks the second.
    Only what ``named`` returns is counted, so a concealed character is in neither.
    """
    matches = shape.named(actor, typed, bound)
    if not matches:
        narrowed = _narrowed(typed)
        if narrowed is not None:
            name, number = narrowed
            # The list numbers every row the typed name finds, so ``2-name`` is the second
            # row ``name`` finds, whatever the rows are labelled.
            listed = shape.named(actor, name, bound)
            if 1 <= number <= len(listed):
                return listed[number - 1]
        raise not_found(quoted, _choices(shape, actor, bound))
    if len(matches) > 1:
        raise InputRefused(_numbered_list(shape, typed.strip(), matches))
    return matches[0]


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
    reason = default.empty_reason(actor, bound) if default is not None else None
    if reason is not None:
        # The state of things left nothing to read (no vote is open): not a target left out.
        raise InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason)
    raise InputRefused(TARGET_MISSING_MESSAGE)


def _require(
    action: Action,
    actor: ObjectDB,
    requirement: Requirement,
    value: object,
) -> None:
    miss = _checked(requirement, actor, value, action)
    if miss is None:
        return
    reason, values = miss
    # A reason that names the act reads it as the action's own name.
    values.setdefault("act", action.name)
    raise InputRefused(requirement.line, reason, values)


def _checked(
    requirement: Requirement,
    actor: ObjectDB,
    value: object,
    action: Action,
) -> Miss | None:
    """``requirement.check``, where a missing authored row is a refusal and a logged error.

    A requirement reads authored tables (the CHECK scale a capability's level is read on). When
    a row it needs is not there, the player is told the act cannot be done now and staff read
    why in the log; nothing leaves the action as a traceback.
    """
    try:
        return requirement.check(actor, value)
    except ModifierConfigError as error:
        logger.exception(
            "%s needs an authored row that is missing, checking %s for %s",
            action.key,
            requirement,
            actor,
        )
        raise InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.NOT_SET_UP) from error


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
    ``ItemSeen`` that reads one.
    """
    kind = action.inputs.get(input_name)
    if not isinstance(kind, ShapedInput):
        return []
    entries = kind.shape.offered(actor, bound or {}) or []
    rows: list[OfferedRow] = []
    for entry in entries:
        available, reasons = _availability(action, actor, kind, entry)
        rows.append(
            OfferedRow(entry, kind.shape.label(entry), available=available, reasons=reasons)
        )
    return rows


def _availability(
    action: Action,
    actor: ObjectDB,
    kind: ShapedInput,
    entry: Any,
) -> tuple[bool, list[str]]:
    """Whether ``entry`` meets every requirement of the input, and the reasons it does not."""
    reasons: list[str] = []
    available = True
    for requirement in kind.needs:
        try:
            miss = _checked(requirement, actor, entry, action)
        except InputRefused as refused:
            available = False
            reasons.append(refused.user_message)
            continue
        # A miss whose reason would show what she may not see lists the entry as any
        # other, and the attempt is refused in the shared line.
        if miss is not None and requirement.greys(actor, entry):
            available = False
            reason, values = miss
            values.setdefault("act", action.name)
            if reason is not None:
                reasons.append(REASON_TEMPLATES[reason].format(**values))
    return available, reasons
