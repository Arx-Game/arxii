"""Shared parsing utilities for command text."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
import re
from typing import TYPE_CHECKING

from commands.exceptions import CommandError
from core.plain_names import plain

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


# One word of an ``@`` target, read when no full name of somebody here fits.
_TARGET_WORD_RE = re.compile(r"[\w-]+")
# What joins two targets: "@bob, @carol waves".
_NEXT_TARGET_RE = re.compile(r"\s*,\s*@")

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


def _name_at(text: str, start: int, names: Iterable[str]) -> str | None:
    """The target the line names from ``start``, as typed, or None when no name is there.

    The longest of ``names`` that the line spells out in full, in any case, ending where a
    word does ("Ser Aldric" is not spelled by "Ser Aldrics"); else one word.
    """
    longest = ""
    for name in names:
        end = start + len(name)
        spelled = text[start:end]
        if (
            len(name) > len(longest)
            and plain(spelled) == plain(name)
            and _TARGET_WORD_RE.match(text, end) is None
        ):
            longest = spelled
    if longest:
        return longest
    word = _TARGET_WORD_RE.match(text, start)
    return word.group() if word else None


def read_target_list(text: str, names: Sequence[str]) -> tuple[str, list[str]] | None:
    """Split a leading ``@name, @name`` list off ``text``: the rest of the line, and the names.

    ``names`` are the full names somebody here answers to; ``_name_at`` says how each target
    is read. The list ends at a space, so ``@Bob's sword`` and ``@Bob`` alone open with no
    list and give None. The web composer reads a line the same way
    (``frontend/src/game/composerLine.ts``).
    """
    read: list[str] = []
    found: tuple[str, list[str]] | None = None
    start = 1 if text.startswith("@") else None
    while start is not None:
        name = _name_at(text, start, names)
        if name is None:
            break
        read.append(name)
        end = start + len(name)
        if text[end : end + 1].isspace():
            found = (text[end:].strip(), list(read))
        joined = _NEXT_TARGET_RE.match(text, end)
        start = joined.end() if joined else None
    return found


def parse_targets_from_text(
    text: str,
    location: ObjectDB,
    *,
    viewer: ObjectDB,
) -> tuple[str, list[ObjectDB]]:
    """Extract @name targets from the start of command text.

    Parses comma-separated @name tokens at the beginning of the text. A target is the
    longest name of somebody here that the line spells out in full, so
    ``@Ser Aldric nods.`` addresses Ser Aldric (#5703). When no full name fits, ``@`` reads
    one word (letters, digits, underscores and hyphens).

    Only people the viewer perceives, by names the viewer may know, count as somebody here
    (``name_search.names_here``). A match takes the whole name off the line, so matching
    anyone else would tell the viewer, by the missing words, that the person is there.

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

    # The names resolve through the helper the REST submit-pose `target_names` field uses, so
    # a directed pose reaches the same people whichever surface sent it (#2156).
    from world.scenes.interaction_services import resolve_characters_by_name  # noqa: PLC0415
    from world.scenes.name_search import names_here  # noqa: PLC0415

    listed = read_target_list(text, names_here(viewer, location))
    if listed is None:
        return text, []
    remaining, target_names = listed
    return remaining, resolve_characters_by_name(target_names, location, viewer=viewer)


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
