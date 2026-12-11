"""Fill the words in braces in a line someone typed, without running any of it.

One parser (:func:`line_pieces`) serves two kinds of line: staff's reactive condition lines
(``world.conditions.reactive_narration``) and the perk and scar lines that are told about a
persona (#5403). The text is parsed and never ``str.format``-ed, so an attribute, an index,
a conversion or a format spec is refused rather than evaluated, and a filled-in value is
never read again as markup.

A persona line takes ``{name}``, ``{they}``, ``{them}``, ``{their}``, the same four with a
capital first letter, and verbs such as ``{touches}``. A verb agrees with the nearest
subject slot before it: ``{name}`` is singular, and ``{they}`` is plural only when the
persona's subject pronoun is "they". A verb with no subject slot before it is refused,
because there is nothing for it to agree with.

Save-time check: :func:`persona_line_problem`. Read-time fill: :func:`fill_persona_line`.
The two share one reading of the line, so a line that saves is a line that fills.

Every template someone writes with words in braces refuses a word it does not fill with
the one sentence :func:`unknown_keyword_problem` makes from that template's own list
(owner ruling on #5505, 2026-12-11): never a sentence of its own per surface.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from string import Formatter
from typing import TYPE_CHECKING

from evennia.utils.verb_conjugation.conjugate import (
    verb_actor_stance_components,
    verb_infinitive,
)

if TYPE_CHECKING:
    from world.character_sheets.types import PronounsData

UNCLOSED_BRACE_PROBLEM = (
    "A curly brace in this line is not closed. Write {{ or }} for a literal brace."
)


def unknown_keyword_problem(keywords: Iterable[str], *, more: str = "") -> str:
    """The refusal for a written template holding something in braces it does not fill.

    ``keywords`` are the words the template fills, without braces, in the order to list
    them; ``more`` describes any open-ended kind it also fills, such as verbs. One sentence
    for every template, so a player or staff member reads the same rule everywhere.
    """
    listed = [f"{{{keyword}}}" for keyword in keywords]
    if more:
        listed.append(more)
    return f"Braces are reserved for keywords. Valid keywords: {', '.join(listed)}"


VERB_WITHOUT_SUBJECT_PROBLEM = "A verb in braces needs {name} or {they} before it."

#: A persona with no pronouns uses these.
_DEFAULT_PRONOUNS: PronounsData = {"subject": "they", "object": "them", "possessive": "their"}

_NAME_SLOT = "name"
_SUBJECT_SLOT = "they"
_SLOTS = (_NAME_SLOT, _SUBJECT_SLOT, "them", "their")
#: Every spelling of a fixed slot, mapped to its lowercase slot.
_FIXED_SLOTS = {spelling: slot for slot in _SLOTS for spelling in (slot, slot.capitalize())}
UNKNOWN_SLOT_PROBLEM = unknown_keyword_problem(_SLOTS, more="a verb such as {touches}")
_SUBJECT_SLOTS = frozenset({_NAME_SLOT, _SUBJECT_SLOT})

#: Evennia's verb table gives these an "s" in the singular ("she wills").
_UNCHANGING_VERBS = frozenset({"might", "shall", "should", "will", "would"})
#: Verbs Evennia's table reads as something else: "find" and "bind" have no row (only
#: "found" and "bound"), "feed" is read as the past of "fee", and "lay" has no row.
#: Each spelling -> (singular, plural).
_MISSING_VERBS = {
    spelling: forms
    for forms in (("finds", "find"), ("binds", "bind"), ("feeds", "feed"), ("lays", "lay"))
    for spelling in forms
}

_FORMATTER = Formatter()


def line_pieces(text: str) -> Iterator[tuple[str, str | None, bool]]:
    """Yield ``(literal, slot, decorated)`` for each piece of ``text``.

    ``slot`` is the word between braces, or None when only literal text is left.
    ``decorated`` is True when the slot carries a conversion or a format spec; an empty
    format spec (``{name:}``) is not reported. Raises ``ValueError`` while iterating, on
    reaching a brace that is not closed.
    """
    for literal, slot, spec, conversion in _FORMATTER.parse(text):
        yield literal, slot, bool(spec or conversion)


def _is_verb(word: str) -> bool:
    """True for one lowercase word that is a verb here or in Evennia's verb table."""
    if word in _MISSING_VERBS:
        return True
    return word.isascii() and word.isalpha() and word.islower() and bool(verb_infinitive(word))


def _agree(verb: str, *, plural: bool) -> str:
    """``verb`` as it reads after a singular or a plural subject."""
    if verb in _UNCHANGING_VERBS:
        return verb
    if verb in _MISSING_VERBS:
        singular_form, plural_form = _MISSING_VERBS[verb]
        return plural_form if plural else singular_form
    return verb_actor_stance_components(verb, plural)[1]


def _slot_problem(slot: str, *, decorated: bool, subject: str) -> str:
    """Why one slot of a persona line cannot be used after ``subject``, or ''."""
    fixed = _FIXED_SLOTS.get(slot)
    if decorated or (fixed is None and not _is_verb(slot)):
        return UNKNOWN_SLOT_PROBLEM
    if fixed is None and not subject:
        return VERB_WITHOUT_SUBJECT_PROBLEM
    return ""


def _read_persona_line(line: str) -> tuple[list[tuple[str, str | None, str]], str]:
    """The line's ``(literal, slot, subject)`` pieces, or why it cannot be used.

    ``subject`` is the nearest subject slot at or before the piece, lowercase, or ''.
    """
    pieces: list[tuple[str, str | None, str]] = []
    plain: list[str] = []  # the line as it reads with every slot written plainly
    subject = ""
    try:
        for literal, slot, decorated in line_pieces(line):
            plain.append(literal.replace("{", "{{").replace("}", "}}"))
            if slot is not None:
                plain.append("{" + slot + "}")
                problem = _slot_problem(slot, decorated=decorated, subject=subject)
                if problem:
                    return [], problem
                fixed = _FIXED_SLOTS.get(slot)
                if fixed in _SUBJECT_SLOTS:
                    subject = fixed
            pieces.append((literal, slot, subject))
    except ValueError:
        return [], UNCLOSED_BRACE_PROBLEM
    # An empty format spec ({name:}) is the one extra the parser does not report.
    if "".join(plain) != line:
        return [], UNKNOWN_SLOT_PROBLEM
    return pieces, ""


def persona_line_problem(text: str) -> str:
    """Why this persona line cannot be saved, or '' when it can. A blank line can."""
    _pieces, problem = _read_persona_line(text.strip())
    return problem


def fill_persona_line(text: str, name: str, pronouns: PronounsData | None = None) -> str | None:
    """Fill a persona line for the persona called ``name``, or None when it cannot be used.

    ``pronouns`` None means they/them/their. None is returned for a blank line, for a line
    :func:`persona_line_problem` refuses, and for a slot whose name or pronoun is blank.
    Never raises, so a caller can fall back to another text.
    """
    line = text.strip()
    pieces, problem = _read_persona_line(line)
    if not line or problem:
        return None
    forms = pronouns or _DEFAULT_PRONOUNS
    values = {
        _NAME_SLOT: name,
        _SUBJECT_SLOT: forms["subject"],
        "them": forms["object"],
        "their": forms["possessive"],
    }
    plural_pronoun = forms["subject"].strip().lower() == _SUBJECT_SLOT

    parts: list[str] = []
    for literal, slot, subject in pieces:
        parts.append(literal)
        if slot is None:
            continue
        fixed = _FIXED_SLOTS.get(slot)
        if fixed is None:
            parts.append(_agree(slot, plural=subject == _SUBJECT_SLOT and plural_pronoun))
            continue
        value = values[fixed]
        if not value.strip():
            return None
        # Only the first letter changes: "the Stag" becomes "The Stag", not "The stag".
        parts.append(value if slot == fixed else value[0].upper() + value[1:])
    return "".join(parts)
