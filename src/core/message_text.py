"""Putting a player's words into a message template without the template reading them (#5759).

``send_message``, ``message_location`` and a room's ``msg_contents`` treat the text they are
given as a template. Evennia's parser reads it first (``$You()``, with a backslash to escape
one character), then ``str.format_map`` fills its ``{caller}`` markers. Text a player wrote is
not a template, so it goes through ``as_written`` on its way into one. ``fill_template`` reads
the template for one listener, for all three.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import re

from evennia.utils import funcparser

#: Every run of backslashes, and every ``$`` that no backslash stands before.
_PARSER_MARKS = re.compile(r"\\+|(?<!\\)\$")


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
    return _braces_as_written(escaped)


def _braces_as_written(text: str) -> str:
    return text.replace("{", "{{").replace("}", "}}")


def _name_as_written(callable_: Callable[..., str]) -> Callable[..., str]:
    """``$You()`` and its kin put a name into the text ``str.format_map`` reads next, and a
    name is a player's words too."""

    def named(*args: object, **kwargs: object) -> str:
        return _braces_as_written(callable_(*args, **kwargs))

    return named


_PARSER = funcparser.FuncParser(
    {
        **funcparser.ACTOR_STANCE_CALLABLES,
        **{
            key: _name_as_written(funcparser.ACTOR_STANCE_CALLABLES[key])
            for key in ("you", "You", "your", "Your", "obj", "Obj")
        },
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
    """``template`` as ``receiver`` reads it: ``$You()`` and ``{key}`` filled with the names
    they see, and nothing in a name or a value read as a marker."""
    parsed = _PARSER.parse(
        template, raise_errors=raise_errors, caller=caller, receiver=receiver, mapping=mapping
    )
    return parsed.format_map(
        {
            key: (
                value.get_display_name(looker=receiver)
                if hasattr(value, "get_display_name")
                else str(value)
            )
            for key, value in mapping.items()
        }
    )
