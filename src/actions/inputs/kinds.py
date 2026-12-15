"""The kinds of input an action declares (#5350).

An action declares an input only when a command or a web control reads it. Each kind knows the
key the web sends it under (``web_key``), so the picker, the dispatch and the help read one
declaration. ``bind_inputs`` (``binding.py``) is what reads them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import KW_ONLY, dataclass, replace
from enum import StrEnum
from typing import Any

from actions.inputs.requirements import Requirement
from actions.inputs.shapes import GAME_OBJECT_ID_SUFFIX, Shape


@dataclass(frozen=True)
class IdUnder:
    """A ``wire`` that writes the bound row's number under ``key``: nothing for a value that is
    no row."""

    key: str

    def __call__(self, value: Any) -> Mapping[str, Any]:
        number = value.pk if hasattr(value, "pk") else None
        return {} if number is None else {self.key: number}


@dataclass(frozen=True)
class KeyUnder:
    """A ``wire`` that writes the bound value, as it is, under ``key``."""

    key: str

    def __call__(self, value: Any) -> Mapping[str, Any]:
        return {self.key: value}


@dataclass(frozen=True)
class InputKind:
    """What every input has: whether it may be left out, and the key the web sends it under.

    ``kwarg_for_web`` overrides the key; left None, a shaped input is sent as
    ``<name>_<shape suffix>`` (``recipient_persona_id``), once for each suffix its shape lists,
    and an option as ``<name>``.

    ``many`` lets the input take a list (#5350, the council ruling on ``cast``): typed as
    comma-separated entries, sent by the web as a list, bound to a list. Each entry is found and
    checked as a single value would be, and the first entry that fails refuses with its own
    line. It is one of two additions to how a value is typed, with ``Pair``; a third needs the
    maintainer.

    ``wire`` is what the bound value means to a body that reads other keys than the input's
    own (#5350): a callable from the bound value to the keys it is also written under
    (``IdUnder("opponent_id")`` writes the row's number). ``bind_inputs`` applies it once the
    input is bound, so an action never reads its inputs a second time after the binding.
    """

    _: KW_ONLY
    optional: bool = False
    kwarg_for_web: str | None = None
    many: bool = False
    wire: Callable[[Any], Mapping[str, Any]] | None = None
    # Other keys a client sends the value under, as the words a player would type for it (a
    # name, a line of text). ``bind_inputs`` reads the first one sent when the input's own
    # name is blank, so the web's older key never goes unread.
    text_keys: tuple[str, ...] = ()
    # The word a refusal and a usage line call this input, when its name is not the word a
    # player types (an input that must keep a structured name). Left None, the name is it.
    label: str | None = None

    def typed_word(self, name: str) -> str:
        """The word a player is told this input is: its ``label``, else its name."""
        return self.label or name

    def web_key(self, name: str) -> str:
        return self.kwarg_for_web or name


@dataclass(frozen=True)
class ShapedInput(InputKind):
    """An input found through a shape, then checked against what the act needs of it."""

    shape: Shape
    _: KW_ONLY
    needs: tuple[Requirement, ...] = ()
    # Keys under which a client sends the number of the thing's game object (an item's body in
    # the world), as the wardrobe sends ``target_id``. Each is read as that object and found
    # as the item or person it is; a key the shape already reads keeps its own meaning.
    object_id_keys: tuple[str, ...] = ()
    # Other keys a client sends the row's own number under, read as ``<name>_<suffix>`` is.
    id_keys: tuple[str, ...] = ()

    def web_keys(self, name: str) -> dict[str, str]:
        """Each key the web may send an id under, with the shape suffix it stands for."""
        suffixes = self.shape.web_suffixes
        if self.kwarg_for_web:
            suffix = next(
                (each for each in suffixes if f"{name}_{each}" == self.kwarg_for_web), suffixes[0]
            )
            keys = {self.kwarg_for_web: suffix}
        else:
            keys = {f"{name}_{each}": each for each in suffixes}
        for key in self.id_keys:
            keys.setdefault(key, suffixes[0])
        for key in self.object_id_keys:
            keys.setdefault(key, GAME_OBJECT_ID_SUFFIX)
        return keys


@dataclass(frozen=True)
class Target(ShapedInput):
    """Who or what the act is aimed at. ``default`` is the shape used when none is given."""

    _: KW_ONLY
    default: Shape | None = None


@dataclass(frozen=True)
class Tool(ShapedInput):
    """What the actor acts with: a technique, a wielded weapon."""


@dataclass(frozen=True)
class Record(ShapedInput):
    """A row the game showed the actor, by id or name: a request, an offer."""


@dataclass(frozen=True)
class Choice(InputKind):
    """One value from a fixed list, typed ``name=value``."""

    enum: type[StrEnum]


@dataclass(frozen=True)
class Number(InputKind):
    """A whole number. ``reader`` turns typed text into one (an amount of coin), or gives None
    when the text is not a number of this kind. A number already sent as a number is never
    read again."""

    _: KW_ONLY
    minimum: int
    maximum: int | None = None
    reader: Callable[[str], int | None] | None = None


@dataclass(frozen=True)
class Flag(InputKind):
    """On or off, typed as a switch."""


@dataclass(frozen=True)
class Text(InputKind):
    """Words as typed. A form places it one of two ways.

    In the head, as the last input: it takes the rest of the line, and the form has no clauses,
    so ``say note=hello`` is said whole. Or in a clause whose word is a name ending in ``=``
    (``[note=<note>]``): it runs to the next such word of the form or to the end of the line,
    keeping its spacing, and every clause of that form is written as a ``name=`` word.
    """


@dataclass(frozen=True)
class PairValue:
    """What a ``Pair`` binds to: the first half, and the second or None when it was left out."""

    first: Any
    second: Any = None


@dataclass(frozen=True)
class Pair(InputKind):
    """A value made of two parts, typed ``a:b`` and bound to ``PairValue(first, second)``.

    Each half is any input kind and is found, read and checked by that kind, so a shaped half
    uses ``named()`` and ``admits()`` and a ``Choice`` or ``Number`` half reads its own text. A
    refusal quotes the half that failed, never the whole entry. Typed, the whole entry is tried
    as a name first, then each colon from the left, so a name that holds a colon still
    resolves. On the web a pair is a dict whose keys are the halves' ``kwarg_for_web``
    (``first`` and ``second`` where a half has none): ``{"resonance_id": 4, "points": 3}``. With
    ``many`` it is a list of them. ``optional_second`` lets the second half be left out.
    """

    first: InputKind
    second: InputKind
    _: KW_ONLY
    optional_second: bool = False


def sent_as[K: InputKind](old: str, kind: K) -> K:
    """``kind``, named a plain word a player types, that a client still sends as ``old``.

    The client's ``old`` key is read when its own is blank, and the bound value is also
    written under ``old``, so the web payload and a body that reads ``old`` are unchanged.
    For a Choice, a Number or a Text; a shaped input names its id keys instead.
    """
    return replace(kind, kwarg_for_web=old, text_keys=(*kind.text_keys, old), wire=KeyUnder(old))
