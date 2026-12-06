"""The short phrase that says an action as someone tries it on a target (#5381).

Owner ruling of 2026-12-06: while a social action waits for its target's answer, the
people who can see the interaction it came with read "<Actor> is trying to <phrase>.",
for example "Tehom is trying to intimidate Ser Aldric." The phrase is one staff-written
field on the action's template (``ActionTemplate.attempt_phrase``), with the target
placed in it: ``intimidate {target}``, ``flirt with {target}``, ``calm {target} down``.

This is not a template language. A phrase is plain text with these placeholders and no
others, each written in braces:

- ``{target}``: the target, as the reader knows them. Required in a phrase that is not
  blank.
- ``{they}``, ``{them}``, ``{their}``: the target's pronouns, for a phrase such as
  ``talk {target} out of {their} rage``.

A blank phrase falls back to the action's name in lower case followed by the target
("Intimidate" reads "intimidate Ser Aldric"), so a row staff have not written a phrase
for still reads as a sentence.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from django.core.exceptions import ValidationError

#: The longest phrase staff may write.
ATTEMPT_PHRASE_MAX_LENGTH = 120

TARGET_PLACEHOLDER = "target"

#: Every placeholder a phrase may use.
ATTEMPT_PHRASE_PLACEHOLDERS = frozenset({TARGET_PLACEHOLDER, "they", "them", "their"})

_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
_BRACE_RE = re.compile(r"[{}]")


@dataclass(frozen=True)
class TargetPronouns:
    """The target's pronouns as a phrase uses them. The default is the neutral set."""

    they: str = "they"
    them: str = "them"
    their: str = "their"


NEUTRAL_PRONOUNS = TargetPronouns()


def pronouns_from(subject: str, objective: str, possessive: str) -> TargetPronouns:
    """A set of pronouns from a sheet's three fields, each falling back to the neutral word."""
    return TargetPronouns(
        they=subject.strip() or NEUTRAL_PRONOUNS.they,
        them=objective.strip() or NEUTRAL_PRONOUNS.them,
        their=possessive.strip() or NEUTRAL_PRONOUNS.their,
    )


def validate_attempt_phrase(phrase: str) -> None:
    """Refuse a phrase staff could not mean: an unknown placeholder, or no target in it.

    A blank phrase is allowed and means "use the fallback". Raises ``ValidationError``
    with the sentence staff read beside the field.
    """
    if not phrase.strip():
        return
    used = _PLACEHOLDER_RE.findall(phrase)
    unknown = sorted({name for name in used if name not in ATTEMPT_PHRASE_PLACEHOLDERS})
    if unknown:
        allowed = ", ".join(f"{{{name}}}" for name in sorted(ATTEMPT_PHRASE_PLACEHOLDERS))
        unknown_text = ", ".join(f"{{{name}}}" for name in unknown)
        msg = f"Unknown placeholder {unknown_text}. A phrase may use {allowed}."
        raise ValidationError(msg)
    if _BRACE_RE.search(_PLACEHOLDER_RE.sub("", phrase)):
        msg = "A brace must open and close around a placeholder, as in {target}."
        raise ValidationError(msg)
    if TARGET_PLACEHOLDER not in used:
        msg = "The phrase must say where the target goes: put {target} in it."
        raise ValidationError(msg)


def render_attempt_phrase(
    phrase: str,
    *,
    action_name: str,
    target_name: str,
    pronouns: TargetPronouns = NEUTRAL_PRONOUNS,
) -> str:
    """The act with the target in it: "intimidate Ser Aldric", "calm Ser Aldric down".

    A blank ``phrase`` reads as the action's name in lower case followed by the target.
    An unknown placeholder (a row saved before the field was validated) is left as
    written rather than raising, so a feed never fails on staff's text. Names are placed
    as text, never read again for placeholders.
    """
    if not phrase.strip():
        return f"{action_name.lower()} {target_name}"
    values = {
        TARGET_PLACEHOLDER: target_name,
        "they": pronouns.they,
        "them": pronouns.them,
        "their": pronouns.their,
    }
    return _PLACEHOLDER_RE.sub(lambda match: values.get(match.group(1), match.group(0)), phrase)


__all__ = [
    "ATTEMPT_PHRASE_MAX_LENGTH",
    "ATTEMPT_PHRASE_PLACEHOLDERS",
    "NEUTRAL_PRONOUNS",
    "TargetPronouns",
    "pronouns_from",
    "render_attempt_phrase",
    "validate_attempt_phrase",
]
