"""Nicks with limits, matched in time that grows with the line and not past it (#5699).

Evennia turns a nick into a regular expression that may try every way of sharing a line out
among its wildcards, and fills the replacement in with ``str.format``. ``NickHandler`` keeps
Evennia's storage and its rules for what a nick matches, and replaces those two steps:

- each piece of the pattern takes the first place it fits and is never tried again, so a line
  is read once, or three times for some nicks with a ``*``, however many wildcards there are;
- a replacement is text. Only its ``$``-markers are filled in.

``Account`` and ``ObjectParent`` (``typeclasses``) hand this handler out as ``nicks``. The
``nick`` command shows a ``NickRefused`` to the player
(``commands/evennia_overrides/client_settings.py``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import translate
from functools import lru_cache
import re

from django.conf import settings
from evennia.typeclasses.attributes import Attribute, NickHandler as EvenniaNickHandler
from evennia.utils.utils import make_iter

MAX_PATTERN_LENGTH = 80
MAX_REPLACEMENT_LENGTH = 1000
#: Wildcards in a pattern (``$1``, ``*``, ``?``, ``[...]``), and markers in a replacement.
MAX_MARKERS = 10
MAX_NICKS = 100

_MARKER = re.compile(r"\$([1-9][0-9]?)")
_PIECES = re.compile(
    r"\$(?P<marker>[1-9][0-9]?)|(?P<any>\*+)|(?P<one>\?)|(?P<listed>\[!?\]?[^\]]*\])"
    r"|(?P<space>\s+)|(?P<letter>.)",
    re.DOTALL,
)
#: The names of two groups above.
_MARKER_PIECE, _STAR = "marker", "any"
_WILDCARDS = frozenset({_MARKER_PIECE, _STAR, "one", "listed"})


class NickRefused(ValueError):
    """A nick is past a limit. ``user_message`` is the line the player reads."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


def _check(pattern: str, replacement: str) -> None:
    """Raise ``NickRefused`` when the nick is past a limit."""
    if len(pattern) > MAX_PATTERN_LENGTH:
        msg = f"The text a nick matches can be at most {MAX_PATTERN_LENGTH} characters long."
        raise NickRefused(msg)
    if len(replacement) > MAX_REPLACEMENT_LENGTH:
        msg = f"A nick's replacement can be at most {MAX_REPLACEMENT_LENGTH:,} characters long."
        raise NickRefused(msg)
    if sum(piece.lastgroup in _WILDCARDS for piece in _PIECES.finditer(pattern)) > MAX_MARKERS:
        msg = (
            f"The text a nick matches can use at most {MAX_MARKERS} wildcards. "
            "The wildcards are $1 through $99, *, ?, and [...]."
        )
        raise NickRefused(msg)
    if len(_MARKER.findall(replacement)) > MAX_MARKERS:
        msg = f"A nick's replacement can use at most {MAX_MARKERS} $-markers."
        raise NickRefused(msg)
    markers = _MARKER.findall(pattern)
    repeated = next((marker for marker in markers if markers.count(marker) > 1), None)
    if repeated is not None:
        msg = f"The text a nick matches can use each $-marker once. It uses ${repeated} twice."
        raise NickRefused(msg)


def _regex_of(piece: re.Match[str]) -> str:
    """One piece of a pattern as a regular expression that matches in one way only."""
    match piece.lastgroup:
        case "marker":  # noqa: STRING_LITERAL - a group name in the pattern
            return f"(?P<arg{piece['marker']}>.+?)"
        case "any":  # noqa: STRING_LITERAL - a group name in the pattern
            return ".*?"
        case "one":  # noqa: STRING_LITERAL - a group name in the pattern
            return "."
        case "listed":  # noqa: STRING_LITERAL - a group name in the pattern
            return translate(piece[0]).removesuffix(translate("")[-2:])
        case "space":  # noqa: STRING_LITERAL - a group name in the pattern
            # A whole run of spaces, from its first one: never a part of the run. It has at
            # least as many as the nick was written with.
            return rf"(?<!\s)\s{{{len(piece[0])},}}+"
        case _:
            return re.escape(piece[0])


def _compiled(pieces: Iterable[re.Match[str]], end: str = "") -> re.Pattern[str]:
    """Pieces of a pattern, in the order given, as an expression that is never retried.

    A ``$``-marker or ``*`` and the fixed pieces after it form one atomic group: the group
    takes the first place its fixed pieces fit, and a later failure never reopens it. That
    finds a match whenever there is one, since an earlier place only leaves more of the line
    for the rest. The last group is followed by ``end``, so it looks for its place up to there.
    """
    groups = [""]
    for piece in pieces:
        if piece.lastgroup in {_MARKER_PIECE, _STAR}:
            groups.append("")
        groups[-1] += _regex_of(piece)
    groups[-1] += end
    return re.compile(
        groups[0] + "".join(f"(?>{group})" for group in groups[1:]), re.IGNORECASE | re.DOTALL
    )


@dataclass(frozen=True)
class _Matcher:
    """A nick that may be used, ready to match. The last two are set only for a nick with a
    ``$``-marker somewhere after its last ``*``."""

    head: re.Pattern[str]
    tail_backwards: re.Pattern[str] | None = None
    tail: re.Pattern[str] | None = None

    def match(self, line: str) -> dict[str, str] | None:
        """What each marker caught, or None when the line does not match.

        The last ``*`` takes as much of the line as it can, as Evennia's does, so what follows
        it starts at the last place it fits. Reading the line backwards finds that place in one
        pass. Reading on from there fills the markers.
        """
        head = self.head.match(line)
        if head is None or self.tail is None or self.tail_backwards is None:
            return head and head.groupdict()
        backwards = self.tail_backwards.match(line[::-1])
        start = len(line) - backwards.end() if backwards else -1
        tail = self.tail.match(line, start) if start >= head.end() else None
        return tail and head.groupdict() | tail.groupdict()


@lru_cache(maxsize=4096)
def _matcher(pattern: str, replacement: str) -> _Matcher | None:
    """What a saved nick matches with, or None for one past a limit."""
    try:
        _check(pattern, replacement)
    except NickRefused:
        return None
    pieces = list(_PIECES.finditer(pattern))
    kinds = [piece.lastgroup for piece in pieces]
    last_star = max((at for at, kind in enumerate(kinds) if kind == _STAR), default=None)
    if last_star is None or _MARKER_PIECE not in kinds[last_star:]:
        return _Matcher(_compiled(pieces, r"\Z"))
    tail = pieces[last_star + 1 :]
    return _Matcher(
        _compiled(pieces[:last_star]), _compiled(reversed(tail)), _compiled(tail, r"\Z")
    )


def expand(pattern: str, replacement: str, line: str) -> str | None:
    """What the nick ``pattern`` -> ``replacement`` turns ``line`` into, or None for no match."""
    matcher = _matcher(pattern, replacement)
    # The line break that came over the wire is no part of what was typed.
    found = matcher.match(line.rstrip("\r\n")) if matcher else None
    if found is None:
        return None
    return _MARKER.sub(lambda marker: found.get(f"arg{marker[1]}", ""), replacement)


class NickHandler(EvenniaNickHandler):
    """Evennia's nicks, checked against the limits when saved and again when used."""

    def add(
        self,
        pattern: str,
        replacement: str,
        category: str = "inputline",
        pattern_is_regex: bool = False,
        **kwargs: object,
    ) -> None:
        """Save a nick, or raise ``NickRefused`` when it is past a limit.

        ``pattern_is_regex`` is Evennia's own spelling for its channel aliases, whose command
        Arx removed (#3299). Those rows are still saved; nothing reads them as a regex.
        """
        if not pattern_is_regex:
            _check(pattern, replacement)
            if len(self.all()) >= MAX_NICKS and not self.has(pattern, category=category):
                msg = (
                    f"You can have at most {MAX_NICKS} nicks. "
                    "Remove one with nick/delete before you add another."
                )
                raise NickRefused(msg)
        super().add(
            pattern, replacement, category=category, pattern_is_regex=pattern_is_regex, **kwargs
        )

    def _saved(self, categories: Iterable[str]) -> dict[str, Attribute]:
        """This object's nicks in ``categories`` by key, no more than the most it can have."""
        rows = [
            nick
            for category in categories
            for nick in make_iter(self.get(category=category, return_obj=True))
            if nick and nick.key
        ]
        return {nick.key: nick for nick in rows[:MAX_NICKS]}

    def nickreplace(
        self,
        raw_string: str,
        categories: str | Iterable[str] = ("inputline", "channel"),
        include_account: bool = True,
    ) -> str:
        """``raw_string`` as the first nick that matches it rewrites it.

        A line longer than telnet accepts is never a nick's; it comes back as it was sent. So
        does an object: Evennia's ``search`` hands over what it was given.
        """
        if not isinstance(raw_string, str) or len(raw_string) > settings.MAX_CHAR_LIMIT:
            return raw_string
        categories = make_iter(categories)
        nicks = self._saved(categories)
        if include_account and self.obj.has_account:
            nicks |= self.obj.account.nicks._saved(categories)  # noqa: SLF001 - the same class
        for nick in nicks.values():
            _regex, _template, pattern, replacement = nick.value
            expanded = expand(pattern, replacement, raw_string)
            if expanded is not None:
                return expanded
        return raw_string
