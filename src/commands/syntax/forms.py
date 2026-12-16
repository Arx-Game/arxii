"""Forms: where a command's inputs sit in the typed line, and the one parser that reads it.

A typed line has four parts (#5350): the verb with an optional sub-verb, the head (words and
inputs in a fixed order), clauses (a word and an input, in any order), then switches and
``name=value`` options. A ``Form`` declares the first three as a pattern:

``<input>``
    An input of the form's action, by its name in ``Action.inputs``.
literal words
    ``to`` in ``<item> to <recipient>``. A word written against the input before it
    (``<owner>'s <item>``) is glued: it ends that input's text, with no space before it.
``[word <input>]``
    A clause. Every clause is optional and the clauses may come in any order.
``name=<input>``
    A clause the line must give: written without brackets, a named word and its input. Left
    out, the line is refused with the usage line, though the action may take the input
    optionally (the web sends it only when it changes it).
``[=<input>]``
    A clause whose word is the character ``=``, written against the input before it.
``[pull=<input>]``
    A clause whose word ends in ``=``: the value is written against it (``pull=Ember Strand``)
    and runs to the next clause word, so it may hold spaces.

A flag is a switch (``/thrown``). A ``Choice`` or ``Number`` the pattern does not place is
typed ``name=value`` anywhere in the line. A ``Text`` input is placed one of two ways: last in
the head, where it takes the rest of the line as typed (and the form has no clauses, or only
clauses whose word is a name ending in ``=``, which end it), or in a clause whose word is a name
ending in ``=`` (``[note=<note>]``), where it runs to the next such word of the form or the end
of the line. A form that places a named text writes every clause as
a ``name=`` word, so nothing a person writes in a sentence can cut the text short.

The rule that picks a form, in ``parse_line``: forms are tried in order. A form is taken once
its words match and its deciding input resolves, and its refusals are final from then on. With
none taken, the refusal comes from the last form whose words matched. With no form's words
matching, the player sees the generated usage lines. A bare line reads a form only through a head
input that is a text or a target with a default (``_may_be_left_out``). The deciding input is the
head input the action declares first, not the leftmost typed: ``<item> on <owner>`` is decided
by the owner, since an item can only be found once its owner has (``Shape.reads``). Where a clause
word or ``'s`` appears more than once, each split is tried from the left and the first whose
deciding input resolves is kept.
"""

from __future__ import annotations

from dataclasses import KW_ONLY, dataclass, field
import functools
import re
from typing import TYPE_CHECKING, Any

from actions.errors import NOT_FOUND_TEMPLATE, InputRefused, not_found
from actions.inputs.binding import bind_inputs
from actions.inputs.kinds import (
    Choice,
    Flag,
    InputKind,
    Number,
    Pair,
    ShapedInput,
    Target,
    Text,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from evennia.objects.models import ObjectDB

    from actions.base import Action
    from commands.command import ArxCommand

# One pattern token: a clause (``[with <weapon>]``, ``[=<guess>]``), an input (``<weapon>``)
# or a literal word. Anything else in a pattern is whitespace.
_TOKEN = re.compile(
    r"""
    \[(?P<clause_word>[^\s<>\[\]]+)\s*<(?P<clause_input>\w+)>\]
    | (?P<required_word>[A-Za-z_]\w*=)<(?P<required_input>\w+)>
    | <(?P<input>\w+)>
    | (?P<word>[^\s<>\[\]]+)
    """,
    re.VERBOSE,
)
# A clause word that is a name: ``note=``, not ``with`` and not the bare ``=``.
_NAME_WORD = re.compile(r"[A-Za-z_]\w*=")
# A ``name=`` word standing alone in a value: a clause or option the form does not have.
_STRAY_NAME_WORD = re.compile(r"(?<!\S)[A-Za-z_]\w*=")
# ``name=value`` as one whitespace-free token.
_OPTION = re.compile(r"(?P<name>[A-Za-z_]\w*)=(?P<value>\S+)")


def _holds_text(kind: InputKind) -> bool:
    """Whether the input is a ``Text``, or a ``Pair`` with a ``Text`` half."""
    if isinstance(kind, Pair):
        return _holds_text(kind.first) or _holds_text(kind.second)
    return isinstance(kind, Text)


@dataclass(frozen=True)
class Slot:
    """An input in the head of a form."""

    name: str


@dataclass(frozen=True)
class Word:
    """A literal word in the head of a form. ``glued`` means it is written against the input
    before it, so it ends that input's text without a space."""

    text: str
    glued: bool = False

    def marker(self) -> re.Pattern[str]:
        word = re.escape(self.text)
        if self.text == "=":
            # ``whisper Bob=hello``: ``=`` splits with or without space on either side, and
            # the first one from the left is tried first (a Text after it keeps the rest).
            return re.compile("=")
        if self.glued:
            return re.compile(rf"(?<=\S){word}(?=\s|$)", re.IGNORECASE)
        return re.compile(rf"(?<!\S){word}(?!\S)", re.IGNORECASE)


@dataclass(frozen=True)
class Clause:
    """``[word <input>]``: optional, and in any order among the clauses."""

    word: str
    name: str
    # A clause written without brackets must be typed, whatever its input allows.
    required: bool = False

    @property
    def named(self) -> bool:
        """Whether the word is a name that ends in ``=`` (``note=``), not a plain word or ``=``."""
        return _NAME_WORD.fullmatch(self.word) is not None

    def marker(self) -> re.Pattern[str]:
        word = re.escape(self.word)
        if self.word == "=":
            # ``Hobb=The Void``: ``=`` splits with or without space on either side.
            return re.compile("=")
        if self.word.endswith("="):
            # ``pull=Ember Strand``: the word is written against its value.
            return re.compile(rf"(?<!\S){word}", re.IGNORECASE)
        if self.word[0].isalnum():
            return re.compile(rf"(?<!\S){word}(?!\S)", re.IGNORECASE)
        return re.compile(word)


@dataclass(frozen=True)
class Form:
    """Where one action's inputs sit in a typed line.

    ``sub_verb`` is a word after the verb (``org invite ...``) or a switch of it
    (``market/finish ...``): either spelling reaches the form.

    ``verb`` is an alias of the command that has forms of its own (``identify`` for ``study``):
    a line typed under that alias reads only the forms that name it, and a line typed under any
    other verb never reads them. ``sets`` presets inputs as if the player had typed them
    (``study``'s ``purpose`` for ``sense``), so a preset is found and checked by the same shape.
    """

    pattern: str
    action: type[Action]
    _: KW_ONLY
    sub_verb: str | None = None
    verb: str | None = None
    sets: tuple[tuple[str, str], ...] = ()
    head: tuple[Slot | Word, ...] = field(init=False, repr=False, compare=False)
    clauses: tuple[Clause, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        head: list[Slot | Word] = []
        clauses: list[Clause] = []
        rest = _TOKEN.sub("", self.pattern)
        if rest.strip():
            msg = f"Form {self.pattern!r}: cannot read {rest.strip()!r}."
            raise ValueError(msg)
        for found in _TOKEN.finditer(self.pattern):
            if found["clause_word"]:
                clauses.append(Clause(found["clause_word"], found["clause_input"]))
            elif found["required_word"]:
                clauses.append(
                    Clause(found["required_word"], found["required_input"], required=True)
                )
            elif clauses:
                msg = f"Form {self.pattern!r}: the head comes before the clauses."
                raise ValueError(msg)
            elif found["input"]:
                head.append(Slot(found["input"]))
            else:
                start = found.start()
                head.append(
                    Word(found["word"], glued=start > 0 and not self.pattern[start - 1].isspace())
                )
        object.__setattr__(self, "head", tuple(head))
        object.__setattr__(self, "clauses", tuple(clauses))
        self._validate()

    def _validate(self) -> None:
        placed = self.placed
        if len(set(placed)) != len(placed):
            msg = f"Form {self.pattern!r}: an input is placed twice."
            raise ValueError(msg)
        for name in placed:
            kind = self.action.inputs.get(name)
            if kind is None or isinstance(kind, Flag):
                msg = f"Form {self.pattern!r}: {name!r} is not an input a line can place."
                raise ValueError(msg)
        for name, _typed in self.sets:
            if name not in self.action.inputs or name in placed:
                msg = f"Form {self.pattern!r}: {name!r} is not an input to preset."
                raise ValueError(msg)
        self._validate_text()
        self._validate_head_reads()
        for before, after in zip(self.head, self.head[1:], strict=False):
            if isinstance(before, Slot) and isinstance(after, Slot):
                msg = f"Form {self.pattern!r}: two inputs need a word between them."
                raise ValueError(msg)

    def _validate_head_reads(self) -> None:
        """A head input reads no clause, since a clause may be left out."""
        clause_names = {clause.name for clause in self.clauses}
        for part in self.head:
            if not isinstance(part, Slot):
                continue
            kind = self.action.inputs[part.name]
            waits_on = (
                clause_names.intersection(kind.shape.reads)
                if isinstance(kind, ShapedInput)
                else set()
            )
            if waits_on:
                msg = (
                    f"Form {self.pattern!r}: {part.name!r} reads {min(waits_on)!r}, "
                    "which is a clause and may be left out."
                )
                raise ValueError(msg)

    def _validate_text(self) -> None:
        """A text is placed in one of two ways.

        In the head, as its last input: it takes the rest of the line, which a clause word
        would cut short, so the form has no clauses, or only ``named`` ones (``<target>
        [edge=<edge>]``) that end it. Or in a clause that is ``named`` (``[note=<note>]``), and
        then every clause of the form is named, so no word a person writes in a sentence
        (``for``, ``with``, a bare ``=``) can end it. A ``Pair`` with a ``Text`` half counts as
        a text.
        """
        for index, part in enumerate(self.head):
            holds = isinstance(part, Slot) and _holds_text(self.action.inputs[part.name])
            if holds and (
                index != len(self.head) - 1 or not all(each.named for each in self.clauses)
            ):
                msg = f"Form {self.pattern!r}: text takes the rest of the line, so it comes last."
                raise ValueError(msg)
        for clause in self.clauses:
            if _holds_text(self.action.inputs[clause.name]) and not all(
                each.named for each in self.clauses
            ):
                msg = (
                    f"Form {self.pattern!r}: {clause.name!r} is text, so it and every clause of "
                    "the form are written as name= words."
                )
                raise ValueError(msg)

    @property
    def head_ends_in_text(self) -> bool:
        """Whether the head's last input is a text, which takes the rest of the line."""
        last = self.head[-1] if self.head else None
        return isinstance(last, Slot) and _holds_text(self.action.inputs[last.name])

    @property
    def placed(self) -> tuple[str, ...]:
        """The inputs the pattern places, in the order it writes them."""
        return (
            *(part.name for part in self.head if isinstance(part, Slot)),
            *(clause.name for clause in self.clauses),
        )

    @property
    def flags(self) -> tuple[str, ...]:
        """The action's flags: the switches this form takes."""
        return tuple(name for name, kind in self.action.inputs.items() if isinstance(kind, Flag))

    @property
    def options(self) -> tuple[str, ...]:
        """The choices and numbers the pattern leaves out: typed ``name=value``."""
        return tuple(
            name
            for name, kind in self.action.inputs.items()
            if isinstance(kind, (Choice, Number)) and name not in self.placed
        )

    @property
    def deciding_input(self) -> str | None:
        """The head input the action declares first: the one whose resolving takes the form.

        Not the leftmost typed. ``<item> on <owner>`` is decided by the owner, because the item
        cannot resolve until its owner has (``Shape.reads``). None for a head with no input.
        """
        slots = {part.name for part in self.head if isinstance(part, Slot)}
        return next((name for name in self.action.inputs if name in slots), None)


@dataclass
class ParsedLine:
    """The action a line reaches and its resolved kwargs: only the inputs the line gave."""

    action: type[Action]
    kwargs: dict[str, Any]


@dataclass
class _Read:
    """A form whose words matched: what was typed for each input, before binding."""

    form: Form
    typed: dict[str, Any]


def _marks(pattern: re.Pattern[str], text: str, start: int) -> Iterator[re.Match[str]]:
    """Where ``pattern`` occurs at or after ``start``, left to right."""
    position = start
    while (found := pattern.search(text, position)) is not None:
        yield found
        position = found.end() if found.end() > found.start() else found.end() + 1


def _head_reads(
    form: Form, index: int, text: str, position: int, out: dict[str, str]
) -> Iterator[tuple[dict[str, str], int]]:
    """Each way the head from ``index`` reads ``text`` from ``position``, left splits first.

    Yields what each head input holds and where the clauses begin.
    """
    if index == len(form.head):
        yield out, position
        return
    part = form.head[index]
    if isinstance(part, Word):
        found = part.marker().match(text, _skip(text, position, glued=part.glued))
        if found is not None:
            yield from _head_reads(form, index + 1, text, found.end(), out)
        return
    following = form.head[index + 1] if index + 1 < len(form.head) else None
    if isinstance(following, Word):
        stops = [(mark.start(), mark.end()) for mark in _marks(following.marker(), text, position)]
        resume = index + 2
    else:
        stops = [
            (mark.start(), mark.start())
            for clause in form.clauses
            for mark in _marks(clause.marker(), text, position)
        ]
        stops = [*sorted(stops), (len(text), len(text))]
        resume = index + 1
    for start, end in stops:
        value = text[position:start].strip()
        if value or _may_be_left_out(form, part.name):
            held = {**out, part.name: value} if value else out
            yield from _head_reads(form, resume, text, end, held)


def _skip(text: str, position: int, *, glued: bool) -> int:
    """``position`` past any spaces, unless the word is written against what came before."""
    if glued:
        return position
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def _may_be_left_out(form: Form, name: str) -> bool:
    """Whether the line may give nothing for the head input ``name``.

    A text left out is the action's own prompt (``Say what?``), and a target with a default
    falls back on it. Any other input the action takes optionally is optional for the web, which
    sends one of several alternatives (``study`` takes a target or an opponent), so a line that
    names none of them is not a read of the form: a bare ``study`` is shown the usage lines. A
    command that means a bare line (``glance``, ``look``) has a form with an empty pattern.
    """
    kind = form.action.inputs[name]
    if not kind.optional:
        return False
    return _holds_text(kind) or (isinstance(kind, Target) and kind.default is not None)


def _clause_reads(
    clauses: Sequence[Clause], text: str, position: int, used: frozenset[str], out: dict[str, str]
) -> Iterator[dict[str, str]]:
    """Each way the clauses read ``text`` from ``position``.

    A clause's value runs to the next clause word not yet used, so a repeated word inside a
    value (``Dance with Shadows``) stays in the value. The shortest value is tried first.
    """
    position = _skip(text, position, glued=False)
    if position >= len(text):
        yield out
        return
    for clause in clauses:
        if clause.name in used:
            continue
        opening = clause.marker().match(text, position)
        if opening is None:
            continue
        others = [other for other in clauses if other.name not in used and other is not clause]
        ends = sorted(
            mark.start() for other in others for mark in _marks(other.marker(), text, opening.end())
        )
        for stop in (*ends, len(text)):
            value = text[opening.end() : stop].strip()
            if value:
                yield from _clause_reads(
                    clauses, text, stop, used | {clause.name}, {**out, clause.name: value}
                )


def _reads(form: Form, text: str) -> Iterator[dict[str, str]]:
    """Every way ``form``'s pattern reads ``text``, the leftmost splits first."""
    for held, position in _head_reads(form, 0, text, 0, {}):
        yield from _clause_reads(form.clauses, text, position, frozenset(), held)


def _split_switches(
    form: Form, switches: Sequence[str], text: str
) -> tuple[dict[str, bool], str] | None:
    """The flags the switches set and the text left once the sub-verb is read, or None.

    None when a switch is no flag of the form's action, or the form's sub-verb is missing.
    """
    remaining = [switch.lower() for switch in switches]
    if form.sub_verb is not None:
        wanted = form.sub_verb.lower()
        if wanted in remaining:
            remaining.remove(wanted)
        else:
            first, _, rest = text.partition(" ") if text else ("", "", "")
            if first.lower() != wanted:
                return None
            text = rest.strip()
    if any(switch not in form.flags for switch in remaining):
        return None
    return dict.fromkeys(remaining, True), text


def _take_options(form: Form, text: str) -> tuple[dict[str, str], str]:
    """The ``name=value`` options of ``text`` and the text without them.

    With a head text the rest of the line is the player's words, so only the options typed
    before them are read. Any other form reads an option wherever it stands: each option token
    is cut out where it is, with the space before it, and the rest keeps its spacing.
    """
    if not form.options:
        return {}, text
    options: dict[str, str] = {}
    cuts: list[tuple[int, int]] = []
    for token in re.finditer(r"\S+", text):
        found = _OPTION.fullmatch(token[0])
        if found is not None and found["name"].lower() in form.options:
            options[found["name"].lower()] = found["value"]
            cuts.append(token.span())
        elif form.head_ends_in_text:
            return options, text[token.start() :].strip()
    if form.head_ends_in_text:
        return options, ""
    for start, end in reversed(cuts):
        text = _without_span(text, start, end)
    return options, text


def _without_span(text: str, start: int, end: int) -> str:
    """``text`` with the token at ``start:end`` cut out, with the space before it. A token at
    the very start takes the space after it instead."""
    before = start
    while before > 0 and text[before - 1].isspace():
        before -= 1
    after = end
    if before == 0:
        while after < len(text) and text[after].isspace():
            after += 1
    return text[:before] + text[after:]


def _stray_name_word(read: _Read) -> bool:
    """Whether a value the line gave holds a ``name=`` word that is no part of the form.

    ``cast X pull=Strand resonance=Wrath`` has no ``resonance=`` clause, and its words must not
    be swallowed whole into the pull's value. Only a form that has named clauses is read so, and
    never a text, which is the player's own words.
    """
    form = read.form
    if not any(clause.named for clause in form.clauses):
        return False
    for name, value in read.typed.items():
        kind = form.action.inputs.get(name)
        if kind is None or not isinstance(value, str) or _holds_text(kind):
            continue
        if _STRAY_NAME_WORD.search(value):
            return True
    return False


def input_required(kind: InputKind) -> bool:
    """Whether the line must give the input: not optional, and with no default to fall back on.

    The usage line prints such an input without brackets, and the parser refuses a line that
    leaves it out, so what is printed and what is refused are the same.
    """
    return not kind.optional and not (isinstance(kind, Target) and kind.default is not None)


def _missing_clause(read: _Read, *, bare: bool) -> str | None:
    """The name of a clause the line must give and did not.

    One the form writes without brackets, or a named text the action requires. On a bare line
    (nothing typed after the verb, a switch or an option aside) also a clause whose input the
    action requires: the usage line prints it without brackets, and a bare ``thread imbue``
    is shown that line, not the action's "Choose a target first.".
    """
    for clause in read.form.clauses:
        kind = read.form.action.inputs[clause.name]
        must = clause.required or (_holds_text(kind) and not kind.optional)
        if (must or (bare and input_required(kind))) and clause.name not in read.typed:
            return clause.name
    return None


@functools.cache
def _only(action: type[Action], name: str) -> type[Any]:
    """``action`` declaring just the one input ``name``: what resolving that input binds."""
    return type(action.__name__, (action,), {"inputs": {name: action.inputs[name]}, "needs": ()})


def _instance(action: type[Any]) -> Action:
    """An instance of a registered action class; each one declares its own field defaults."""
    return action()


def _resolves(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    form: Form,
    name: str,
    typed: str,
) -> bool:
    """Whether ``typed`` resolves for the input ``name`` of ``form``.

    A shaped input resolves when its name finds something, however it is refused after:
    a refusal that follows finding is final. A choice or a number resolves when it reads.
    """
    kind: InputKind = form.action.inputs[name]
    if isinstance(kind, Text):
        return True
    try:
        bind_inputs(_instance(_only(form.action, name)), actor, {name: typed}, labels={name: typed})
    except InputRefused as refused:
        if isinstance(kind, Pair) or kind.many:
            # An entry or half is quoted alone, so any not-found line is a name not found.
            return not _is_not_found(refused.line)
        if isinstance(kind, ShapedInput):
            return refused.line != NOT_FOUND_TEMPLATE.format(typed=typed)
        return False
    return True


def _is_not_found(line: str) -> bool:
    prefix, suffix = NOT_FOUND_TEMPLATE.split("{typed}")
    return line.startswith(prefix) and line.endswith(suffix)


def _read_form(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    form: Form,
    text: str,
    switches: Sequence[str],
) -> tuple[_Read, bool] | None:
    """The line read by ``form`` and whether the form is taken, or None if its words differ."""
    split = _split_switches(form, switches, text)
    if split is None:
        return None
    flags, text = split
    options, text = _take_options(form, text)
    first = form.deciding_input
    seen: dict[str, bool] = {}
    leftmost: _Read | None = None
    for typed in _reads(form, text):
        read = _Read(form, {**typed, **options, **flags, **dict(form.sets)})
        leftmost = leftmost or read
        if first is None or first not in typed:
            return read, True
        if typed[first] not in seen:
            seen[typed[first]] = _resolves(actor, form, first, typed[first])
        if seen[typed[first]]:
            return read, True
    return (leftmost, False) if leftmost is not None else None


def _bind(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    read: _Read,
) -> dict[str, Any]:
    """``read`` bound by the action's inputs, keeping only the inputs the line gave.

    Left out are the defaults, which ``run()`` applies itself, so a default is never checked
    by a shape that did not produce it.
    """
    labels = {name: typed for name, typed in read.typed.items() if isinstance(typed, str)}
    bound = bind_inputs(_instance(read.form.action), actor, dict(read.typed), labels=labels)
    return {name: bound[name] for name in read.typed if name in bound}


def parse_line(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    command: ArxCommand,
    args: str,
    switches: Sequence[str],
) -> ParsedLine:
    """The action a typed line reaches, with its inputs resolved.

    Raises:
        InputRefused: With the generated usage lines when no form's words match, else with
            the shared refusal of the form the rule picked.
    """
    text = (args or "").strip()
    last: _Read | None = None
    unread: list[Form] = []
    for form in _forms_for_verb(command):
        outcome = _read_form(actor, form, text, switches)
        if outcome is None:
            if _sub_verb_unread(form, switches, text):
                unread.append(form)
            continue
        read, taken = outcome
        if taken:
            return _taken_line(actor, command, read, text)
        if _outranks(last, form):
            # A form named by a sub-verb the line began with outranks a plain form that read
            # the same line whole, so the refusal names the part the sub-verb was given.
            last = read
    if last is None or (unread and last.form.sub_verb is None):
        raise InputRefused(_usage_shown(command, unread))
    _bind(actor, last)
    first = last.form.deciding_input
    raise not_found(str(last.typed.get(first or "", text)))


def _forms_for_verb(command: ArxCommand) -> tuple[Form, ...]:
    """The forms the verb the player typed reads: an alias that has forms of its own reads
    only those, and every other verb reads the forms that name none."""
    claimed = {form.verb for form in command.forms if form.verb}
    typed = (command.cmdname or command.key).lower()
    wanted = typed if typed in claimed else None
    return tuple(form for form in command.forms if form.verb == wanted)


def _sub_verb_unread(form: Form, switches: Sequence[str], text: str) -> bool:
    """Whether the line began with the form's sub-verb but gave it nothing the form reads."""
    return bool(form.sub_verb) and _split_switches(form, switches, text) is not None


def _outranks(last: _Read | None, form: Form) -> bool:
    """Whether a form that read the line whole replaces the one kept so far."""
    return last is None or form.sub_verb is not None or last.form.sub_verb is None


def _taken_line(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    command: ArxCommand,
    read: _Read,
    text: str,
) -> ParsedLine:
    """The line a taken form reads, bound; a clause or word it must have is refused as usage."""
    from commands.syntax.usage import usage_line  # noqa: PLC0415 - usage reads forms

    if _missing_clause(read, bare=not text) is not None or _stray_name_word(read):
        raise InputRefused(usage_line(type(command), read.form))
    return ParsedLine(read.form.action, _bind(actor, read))


def _usage_shown(command: ArxCommand, unread: list[Form]) -> str:
    """The usage a line that matched no form is refused with.

    A line that began with a sub-verb but gave it nothing to read is shown the usage of every
    form under that sub-verb, not read whole by a plain form after it.
    """
    from commands.syntax.usage import usage_line, usage_lines  # noqa: PLC0415 - usage reads forms

    shown = [form for form in unread if form.sub_verb == unread[0].sub_verb]
    if shown:
        return "\n".join(usage_line(type(command), form) for form in shown)
    return "\n".join(usage_lines(type(command), _forms_for_verb(command)))
