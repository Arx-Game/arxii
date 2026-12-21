"""Usage lines and help text, generated from a command's forms (#5350).

Help never holds a hand-written usage block. Each form writes one line: the key with its flags
as switches, the sub-verb, the head, the clauses, then the ``name=value`` options. The
description is the command's own docstring, word for word, with its old ``Usage:`` block left
out.
"""

from __future__ import annotations

from collections.abc import Sequence
import inspect
from typing import TYPE_CHECKING

from actions.inputs.kinds import Choice, InputKind
from commands.syntax.forms import Form, Word, input_required

if TYPE_CHECKING:
    from commands.command import ArxCommand


def on_screen(text: str) -> str:
    """``text`` as Evennia sends it to a player: each ``|`` doubled.

    Evennia reads ``|m`` and ``|h`` as colour codes in what it sends, so a choice list
    (``<very_low|low|medium|high>``) lost its bar and the letter after it. ``||`` prints as one.
    """
    return text.replace("|", "||")


def _placeholder(form: Form, name: str) -> str:
    """``<name>``, or ``<a|b|c>`` for a choice, which lists what it accepts."""
    kind: InputKind = form.action.inputs[name]
    if isinstance(kind, Choice):
        return "<" + "|".join(member.value for member in kind.enum) + ">"
    return f"<{kind.typed_word(name)}>"


def _head_text(form: Form) -> str:
    text = ""
    for part in form.head:
        shown = part.text if isinstance(part, Word) else _placeholder(form, part.name)
        glued = isinstance(part, Word) and part.glued
        # What follows a glued ``=`` is written against it: ``<receivers>=<text>``.
        text += shown if glued or not text or text.endswith("=") else f" {shown}"
    return text


def _clause_text(form: Form) -> str:
    text = ""
    for clause in form.clauses:
        shown = _placeholder(form, clause.name)
        if clause.word.endswith("="):
            lead, body = " ", f"{clause.word}{shown}"
        elif clause.word[0].isalnum():
            lead, body = " ", f"{clause.word} {shown}"
        else:
            lead, body = "", f"{clause.word}{shown}"
        # An input the line must give is not in brackets.
        must = clause.required or input_required(form.action.inputs[clause.name])
        text += f"{lead}{body}" if must else f"{lead}[{body}]"
    return text


def _shown_options(command: type[ArxCommand], form: Form) -> tuple[str, ...]:
    """The options the form's line prints: those no longer spelling of the same line words.

    ``feel <mood> depth <depth> because <reason>`` is the longer spelling of
    ``feel <mood> because <reason>``: the same action under the same verb, with every input the
    shorter line places and ``depth`` as a word. The shorter line does not print
    ``[depth=<number>]`` again. The parser still reads it.
    """
    worded: set[str] = set()
    for other in command.forms:
        if (other.action, other.verb, other.sub_verb) != (form.action, form.verb, form.sub_verb):
            continue
        if set(form.placed) <= set(other.placed):
            worded.update(other.placed)
    return tuple(name for name in form.options if name not in worded)


def _option_text(form: Form, names: tuple[str, ...]) -> str:
    text = ""
    for name in names:
        kind = form.action.inputs[name]
        value = _placeholder(form, name) if isinstance(kind, Choice) else "<number>"
        shown = f"{name}={value}"
        text += f" [{shown}]" if kind.optional else f" {shown}"
    return text


def usage_line(command: type[ArxCommand], form: Form) -> str:
    """The line one form is typed as: the switches, the words, the options."""
    flags = "".join(f"[/{flag}]" for flag in form.flags)
    line = (form.verb or command.key) + flags
    if form.sub_verb:
        line += f" {form.sub_verb}"
    head = _head_text(form)
    options = _option_text(form, _shown_options(command, form))
    if form.head_ends_in_text:
        # The parser reads options only before the words of a head text, so the line prints
        # them where they are read.
        line += options
        return (f"{line} {head}" if head else line) + _clause_text(form)
    if head:
        line += f" {head}"
    return line + _clause_text(form) + options


def usage_lines(command: type[ArxCommand], forms: Sequence[Form] | None = None) -> list[str]:
    """One usage line per form, as the player types it: the switches, the words, the options.

    Two forms that read the same are listed once. ``forms`` narrows the list to the forms a
    typed verb reads; left out, every form of the command is listed.
    """
    lines: list[str] = []
    for form in command.forms if forms is None else forms:
        line = usage_line(command, form)
        if line not in lines:
            lines.append(line)
    return lines


def description_without_usage(doc: str | None) -> str:
    """``doc`` as help prints it: dedented, with its ``Usage:`` block left out.

    The block is the ``Usage:`` line and the indented lines after it. Every other line is kept
    as written.
    """
    lines = inspect.cleandoc(doc or "").splitlines()
    kept: list[str] = []
    skipping = False
    for line in lines:
        if line.strip().startswith("Usage:") and not line[:1].isspace():
            skipping = True
            continue
        if skipping and (not line.strip() or line[:1].isspace()):
            continue
        skipping = False
        kept.append(line)
    text = "\n".join(kept)
    # Taking the block out leaves the blank lines that framed it; one is enough.
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()
