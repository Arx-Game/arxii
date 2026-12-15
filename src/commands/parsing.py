"""Shared parsing utilities for command text."""

from __future__ import annotations

from collections.abc import Sequence
import re
from typing import TYPE_CHECKING

from commands.exceptions import CommandError

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


# Matches comma-separated @name tokens at the start of text, e.g. "@bob,@carol waves"
_TARGET_PREFIX_RE = re.compile(
    r"^(@[\w-]+(?:\s*,\s*@[\w-]+)*)\s+(.*)",
    re.DOTALL,
)

_WHOLE_NUMBER_RE = re.compile(r"\d+", re.ASCII)
_SIGNED_WHOLE_NUMBER_RE = re.compile(r"[+-]?\d+", re.ASCII)


def parse_whole_number(
    name: str, value: str, *, minimum: int = 0, maximum: int | None = None
) -> int:
    """Return *value* as a whole number of at least *minimum*, and at most *maximum* if given.

    This is the one place the refusal for a typed number is worded, so every command
    that takes a count refuses it the same way. *name* is the word the player types.
    A leading sign is accepted only when *minimum* is below zero.

    Raises:
        CommandError: If *value* is not a whole number of *minimum* or more, or is past
            *maximum*.
    """
    pattern = _SIGNED_WHOLE_NUMBER_RE if minimum < 0 else _WHOLE_NUMBER_RE
    token = value.strip()
    if pattern.fullmatch(token) is None or int(token) < minimum:
        msg = f"'{name}' must be a whole number of {minimum} or more."
        raise CommandError(msg)
    if maximum is not None and int(token) > maximum:
        raise CommandError(whole_number_range_refusal(name, minimum, maximum))
    return int(token)


def whole_number_range_refusal(name: str, minimum: int, maximum: int) -> str:
    """The one refusal for a number past its ceiling, as the command and the web both word it."""
    return f"'{name}' must be a whole number from {minimum} to {maximum}."


def parse_choice(name: str, value: str, choices: Sequence[str]) -> str:
    """Return the entry of *choices* that *value* names, ignoring case and outer spaces.

    This is the one place the refusal for a typed choice is worded, so every command
    that takes one of a fixed list refuses it the same way and lists what is valid.
    *name* is the word the player types. The entry comes back as *choices* lists it.

    Raises:
        CommandError: If *value* matches none of *choices*.
    """
    token = value.strip().lower()
    for choice in choices:
        if choice.lower() == token:
            return choice
    raise CommandError(choice_refusal(name, choices))


def choice_refusal(name: str, choices: Sequence[str]) -> str:
    """The one refusal for a value that is not one of ``choices``, listing them."""
    return f"'{name}' must be one of: {', '.join(choices)}."


def parse_targets_from_text(
    text: str,
    location: ObjectDB,
    *,
    viewer: ObjectDB,
) -> tuple[str, list[ObjectDB]]:
    """Extract @name targets from the start of command text.

    Parses comma-separated @name tokens at the beginning of the text.
    Resolves each name against characters in the location.

    Known limitation: multi-word character names (e.g. "Crucible Mundi")
    cannot be parsed from ``@Crucible Mundi`` because the space terminates
    the token. The frontend autocomplete inserts single-token names that
    work correctly; manual typing of multi-word @targets is not supported.
    Hyphens and underscores are accepted within tokens (``@Crucible-Mundi``).

    A leading ``@@`` is an escape (#4346): the text keeps one ``@`` and targets
    nobody, so ``@@everyone`` reads "@everyone" instead of losing the word. It
    is the same escape the web composer offers (``//`` for a literal slash).

    Args:
        text: The raw command text, e.g. "@bob,@carol waves hello".
        location: The room to resolve names against.
        viewer: The one typing, whose knowledge decides which names reach whom.

    Returns:
        (remaining_text, resolved_targets) — remaining text has the
        @prefix stripped. Unresolved names are silently skipped.
    """
    if not text.startswith("@"):
        return text, []
    if text.startswith("@@"):
        return text[1:], []

    match = _TARGET_PREFIX_RE.match(text)
    if not match:
        return text, []

    target_part = match.group(1)
    remaining = match.group(2).strip()

    # Parse comma-separated @names
    target_names = [
        name.strip().lstrip("@") for name in target_part.split(",") if name.strip().startswith("@")
    ]

    # Resolve names against room contents (case-insensitive) — shared with the REST
    # submit-pose `target_names` field so a directed pose resolves identically
    # regardless of which surface sent it (#2156).
    from world.scenes.interaction_services import resolve_characters_by_name  # noqa: PLC0415

    targets = resolve_characters_by_name(target_names, location, viewer=viewer)

    return remaining, targets


def parse_key_values(rest: str, *, multiword_keys: frozenset[str]) -> dict[str, str]:
    """Split ``key=value [key=value ...]`` into a kwargs dict.

    A multiword key (in ``multiword_keys``) consumes tokens until the next ``key=`` token, so
    ``note=Hello there`` yields note="Hello there". A bare token that is not part of a
    multiword value is an error.

    Raises:
        CommandError: On a bare token no key owns.
    """
    kwargs: dict[str, str] = {}
    key = ""
    parts: list[str] = []
    for token in rest.split():
        if "=" in token and not token.startswith("="):
            if key:
                kwargs[key] = " ".join(parts).strip()
            key, _, value = token.partition("=")
            parts = [value] if value else []
        elif key and key in multiword_keys:
            parts.append(token)
        elif key:
            msg = (
                f"Unexpected argument '{token}' after '{key}='. "
                "Multi-word values are only allowed for the multi-word keys."
            )
            raise CommandError(msg)
        else:
            msg = f"Unexpected argument '{token}'."
            raise CommandError(msg)
    if key:
        kwargs[key] = " ".join(parts).strip()
    return kwargs
