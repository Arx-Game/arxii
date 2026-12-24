"""Putting a player's words into a message template without the template reading them (#5759).

``send_message``, ``message_location`` and Evennia's ``msg_contents`` treat the text they are
given as a template. Evennia's parser reads it first (``$You()``, with a backslash to escape
one character), then ``str.format_map`` fills its ``{caller}`` markers. Text a player wrote is
not a template, so it goes through ``as_written`` on its way into one.
"""

from __future__ import annotations

import re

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
    return escaped.replace("{", "{{").replace("}", "}}")
