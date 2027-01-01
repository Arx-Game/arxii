"""Small player-facing text helpers shared across systems."""

from __future__ import annotations

_VOWELS = frozenset("aeiou")


def with_indefinite_article(noun: str) -> str:
    """``noun`` with "a" or "an" before it, by its first letter: "an axe", "a rapier".

    A blank noun comes back blank. Spelling only: "an hour" and "a unicorn" are beyond it.
    """
    if not noun:
        return noun
    article = "an" if noun[0].lower() in _VOWELS else "a"
    return f"{article} {noun}"


def authored_text_or_blank(text: str) -> str:
    """``text`` as a player may read it: "" when it is empty or a placeholder.

    A text staff has not written yet starts with "PLACEHOLDER" (any case); a player
    sees no text there at all, never the marker (#6163).
    """
    stripped = text.strip()
    if not stripped or stripped.upper().startswith("PLACEHOLDER"):
        return ""
    return text
