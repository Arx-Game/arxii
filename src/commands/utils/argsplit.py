"""Splitting command arguments on a keyword, without a backtracking regex.

`^(.+?)\\s+from\\s+(.+)$` and its siblings were spread across the telnet
commands. A lazy `.+?` followed by a literal makes the engine retry the literal
at every position, which is superlinear on input that never contains the keyword
(SonarCloud `python:S8786`). Splitting on the keyword does the same job in one
pass, and reads as what it is.
"""

from __future__ import annotations

import re


def split_on_keyword(args: str, keyword: str) -> tuple[str, str] | None:
    """Split ``"<left> <keyword> <right>"`` at the first keyword occurrence.

    Returns ``None`` when the keyword is absent or either side is empty, which is
    the same "no match" the regexes signalled. Matching is case-insensitive and
    the keyword must be surrounded by whitespace, so "from" inside a word does
    not split.

    Args:
        args: The raw argument string.
        keyword: The infix word to split on, e.g. ``"from"``.

    Returns:
        The trimmed left and right halves, or None.
    """
    parts = re.split(rf"\s+{re.escape(keyword)}\s+", args, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) != 2:  # noqa: PLR2004 - a split yields exactly two halves or it did not match
        return None
    left, right = parts[0].strip(), parts[1].strip()
    if not left or not right:
        return None
    return left, right


def strip_leading_word(args: str, word: str) -> str | None:
    """Return what follows ``word`` at the start of ``args``, or None.

    Replaces ``^word\\s+(.+)$``, where the `\\s+`/`(.+)` pair backtracks.
    """
    stripped = args.lstrip()
    if not stripped.lower().startswith(word.lower()):
        return None
    rest = stripped[len(word) :]
    if rest and not rest[0].isspace():
        return None  # a longer word that merely starts with `word`
    rest = rest.strip()
    return rest or None


def split_possessive(args: str) -> tuple[str, str] | None:
    """Split ``"alice's sword"`` into ``("alice", "sword")``.

    Splits at the first apostrophe followed by ``s`` and whitespace, so a name with an
    apostrophe of its own (``"L'Aurelia's cape"``) keeps it (#5350). Scans rather than
    matching a pattern, so there is no backtracking to bound. Returns ``None`` when there
    is no such mark (``"alice'sword"`` is one word, not a possessive) or either side is
    empty.
    """
    marker = args.find("'")
    while marker != -1:
        after = args[marker + 1 : marker + 3]
        if after[:1].lower() == "s" and after[1:].isspace():
            owner, item = args[:marker].strip(), args[marker + 2 :].strip()
            if not owner or not item:
                return None
            return owner, item
        marker = args.find("'", marker + 1)
    return None


def split_bracketed_prefix(
    text: str, opener: str, closer: str, *, max_len: int = 50
) -> tuple[str, str] | None:
    """Split ``"(tongue) rest"`` into ``("tongue", "rest")``.

    Scans for the closing delimiter rather than matching a pattern, so there is no
    backtracking to bound. Returns ``None`` when the text does not open with
    ``opener``, when the delimiter is unclosed or longer than ``max_len``, when the
    closer is not followed by whitespace, or when either side is empty.
    """
    if not text.startswith(opener):
        return None
    close = text.find(closer, len(opener))
    if close == -1 or close - len(opener) > max_len:
        return None
    inner = text[len(opener) : close].strip()
    rest = text[close + len(closer) :]
    if not rest[:1].isspace():
        return None
    rest = rest.strip()
    if not inner or not rest:
        return None
    return inner, rest
