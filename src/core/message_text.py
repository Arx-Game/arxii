"""Putting a player's words into a message template without the template reading them (#5759).

``send_message``, ``message_location`` and a room's ``msg_contents`` treat the text they are
given as a template. Evennia's parser reads it first (``$You()``, with a backslash to escape
one character), then the ``{caller}`` markers are filled. Text a player wrote is not a
template, so it goes through ``as_written`` on its way into one. ``fill_template`` reads the
template for one listener, for all three.
"""

from __future__ import annotations

from collections.abc import Mapping
import re

from evennia.utils import funcparser

#: Every run of backslashes, and every ``$`` that no backslash stands before.
_PARSER_MARKS = re.compile(r"\\+|(?<!\\)\$")
#: A doubled brace, which shows as one, and a ``{key}``.
_BRACES = re.compile(r"\{\{|\}\}|\{(\w+)\}")


def as_written(text: str) -> str:
    """``text`` escaped so that a message template shows it exactly as it was written.

    Use it once, where the text goes into the template, and never on text that is saved or
    returned: the escape is undone only by the sending. A finished line that needs no marker
    filled goes through whole; a line that keeps a marker (``$You() $conj(say) "..."``) has
    only its players' parts escaped. A value passed in ``mapping`` is never read as a
    template and must not be escaped.

    Follow it with ordinary text or the end of the line. A trailing backslash placed directly
    before a ``$You()`` marker, or before another escaped part that opens with a backslash,
    would run into it.
    """
    # The parser drops one backslash of a run and keeps the character after it, so a run
    # carries one more than it shows.
    escaped = _PARSER_MARKS.sub(lambda mark: "\\$" if mark[0] == "$" else mark[0] + "\\", text)
    return escaped.replace("{", "{{").replace("}", "}}")


#: The names and verbs of a template. Evennia's set also holds text tools such as ``$space`` and
#: ``$pad``, which no template here uses: they stay as text.
_PARSER = funcparser.FuncParser(
    {
        name: function
        for name, function in funcparser.ACTOR_STANCE_CALLABLES.items()
        if name not in funcparser.FUNCPARSER_CALLABLES
    }
)


def fill_template(
    template: str,
    *,
    caller: object,
    receiver: object,
    mapping: Mapping[str, object],
    raise_errors: bool = False,
) -> str:
    """``template`` as ``receiver`` reads it: ``$You()`` and each ``{key}`` of ``mapping``
    filled with the names they see. Any other brace is text and stays, so a finished line that
    holds a name such as ``Corin {the Quick}`` reads as it is."""

    def shown(brace: re.Match[str]) -> str:
        key = brace[1]
        if key is None:
            return brace[0][0]
        if key not in mapping:
            return brace[0]
        value = mapping[key]
        if hasattr(value, "get_display_name"):
            return value.get_display_name(looker=receiver)
        return str(value)

    return _BRACES.sub(
        shown,
        _PARSER.parse(
            template, raise_errors=raise_errors, caller=caller, receiver=receiver, mapping=mapping
        ),
    )
