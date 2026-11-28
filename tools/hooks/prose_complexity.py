"""Flag sentences whose structure costs a reader a second read.

This is a pointer, not a gate. It counts the structures that make a sentence
expensive (clauses joined by commas, a trailing ", which" clause, a "both" or
"either" pointing back at the clause before, a long list run together) and
prints the sentences over budget, with the reasons. The writer or the
plain-prose reviewer then decides whether a plainer version exists. A low score
is not a goal: clipped fragments are just as hard to read.

Usage:
    python3 tools/hooks/prose_complexity.py FILE [FILE ...]
    python3 tools/hooks/prose_complexity.py --title "Some title"
    echo "text" | python3 tools/hooks/prose_complexity.py -

Always exits 0.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
import re
import sys

SENTENCE_BUDGET = 3
TITLE_BUDGET = 2
LONG_SENTENCE_WORDS = 30
LONG_TITLE_CHARS = 72
MANY_COMMAS = 3
LIST_ITEMS = 3

TRAILING_RELATIVE = re.compile(r",\s+(which|where|whose|whom|who)\b", re.IGNORECASE)
BACK_POINTER = re.compile(
    r"\b(both|either|neither|the former|the latter|each other)\b(?!\s+(?:of|the|a|an)\b)",
    re.IGNORECASE,
)
# ", with the owner's examples", ", in the beat's own prompt": a comma and then a
# preposition leaves the reader to guess how the phrase relates to the sentence
# (used for it? shown in it? caused by it?). A verb usually says it outright.
PREPOSITIONS = (
    "with|without|for|by|in|at|on|from|to|of|via|through|under|over|after|before|"
    "into|onto|within|across|against|despite|per|among|between|beside|besides"
)
SET_PHRASES = "example|instance|short|turn|fact|particular|general|addition|contrast|case"
COMMA_PREPOSITION = re.compile(rf",\s+({PREPOSITIONS})\b(?!\s+(?:{SET_PHRASES})\b)", re.IGNORECASE)
CLAUSE_JOIN = re.compile(r",\s+(and|but|so|while|though|although|because)\b", re.IGNORECASE)
CODE_SPAN = re.compile(r"`[^`]*`")
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“(*])")


@dataclass
class Finding:
    text: str
    score: int
    reasons: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    return CODE_SPAN.sub("CODE", LINK.sub(r"\1", text))


LIST_ITEM = re.compile(r"^([-*+]|\d+\.)\s+")


def _paragraphs(text: str) -> list[str]:
    """Return the prose paragraphs of a markdown or plain-text document.

    Lines are filtered in document order first, so a code fence, an HTML comment
    and a heading are recognised by where their line starts. Code blocks, HTML
    comments, headings, tables and image lines are skipped and end the paragraph
    they interrupt. Wrapped lines are joined; a blank line or a list item starts
    a new paragraph.
    """
    paragraphs: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            paragraphs.append(" ".join(current))
            current.clear()

    in_code = False
    in_comment = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            flush()
            continue
        if in_code:
            continue
        if in_comment or "<!--" in line:
            in_comment = "-->" not in line
            flush()
            continue
        if not line or line.startswith(("#", "|", "![", "<")):
            flush()
            continue
        if LIST_ITEM.match(line):
            flush()
            line = LIST_ITEM.sub("", line)
        current.append(line)
    flush()
    return paragraphs


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for paragraph in _paragraphs(text):
        sentences.extend(s.strip() for s in SENTENCE_END.split(paragraph) if s.strip())
    return sentences


def score_sentence(sentence: str) -> Finding:
    cleaned = _clean(sentence)
    # Quoted text is a sample, not the writer's own structure: count it as one word.
    unquoted = QUOTED.sub("QUOTE", cleaned)
    finding = Finding(text=sentence, score=0)

    trailing = TRAILING_RELATIVE.findall(unquoted)
    back = BACK_POINTER.findall(unquoted)
    if trailing and back:
        # ", where both are asked": the clause only means something after the
        # reader goes back to find what "both" is. Always over budget.
        finding.score += SENTENCE_BUDGET + 1
        finding.reasons.append(
            f"', {trailing[0].lower()} ...' clause uses '{back[0].lower()}' for things the "
            "main clause named: name them again, in a sentence of their own"
        )
    elif trailing:
        # A plain ", which has no age field" is fine on its own; it adds a little.
        finding.score += len(trailing)
        finding.reasons.append(f"trailing ', {trailing[0].lower()} ...' clause")
    elif back:
        finding.score += 1
        finding.reasons.append(f"'{back[0].lower()}' points back instead of naming its things")
    preposition = COMMA_PREPOSITION.search(unquoted)
    if preposition:
        word = preposition.group(1).lower()
        finding.score += SENTENCE_BUDGET + 1
        finding.reasons.append(
            f"', {word} ...' leaves the reader to guess how it relates to the sentence: "
            "can a verb say it (using, containing, shown in, caused by)"
        )
    joins = CLAUSE_JOIN.findall(unquoted)
    if joins:
        finding.score += len(joins)
        finding.reasons.append(f"{len(joins)} clause(s) joined with a comma and a conjunction")
    commas = unquoted.count(",")
    if commas >= MANY_COMMAS:
        finding.score += commas - 2
        finding.reasons.append(f"{commas} commas")
    words = len(unquoted.split())
    if words > LONG_SENTENCE_WORDS:
        finding.score += (words - LONG_SENTENCE_WORDS) // 10 + 1
        finding.reasons.append(f"{words} words")
    if ";" in unquoted:
        finding.score += 1
        finding.reasons.append("semicolon joins two sentences")
    return finding


def score_title(title: str) -> Finding:
    finding = Finding(text=title, score=0)
    unquoted = QUOTED.sub("QUOTE", title)
    body = unquoted.split(":", 1)[-1]
    items = [part for part in re.split(r",|\band\b", body) if part.strip()]
    if len(items) >= LIST_ITEMS:
        finding.score += len(items) - 1
        finding.reasons.append(
            f"lists {len(items)} things: say what kind of change it is, list them in the body"
        )
    if len(title) > LONG_TITLE_CHARS:
        finding.score += 1
        finding.reasons.append(f"{len(title)} characters")
    return finding


def report(findings: list[Finding], budget: int, label: str) -> list[str]:
    over = [f for f in findings if f.score > budget]
    lines: list[str] = []
    for f in over:
        lines.append(f"[{label} score {f.score}, budget {budget}] {f.text}")
        lines.extend(f"    - {reason}" for reason in f.reasons)
    return lines


def check_text(text: str) -> list[str]:
    return report([score_sentence(s) for s in split_sentences(text)], SENTENCE_BUDGET, "sentence")


def check_title(title: str) -> list[str]:
    return report([score_title(title)], TITLE_BUDGET, "title")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", help="files to check, or - for stdin")
    parser.add_argument("--title", help="an issue or PR title to check")
    args = parser.parse_args(argv)

    lines: list[str] = []
    if args.title:
        lines.extend(check_title(args.title))
    for name in args.files:
        text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
        lines.extend(check_text(text))
    if lines:
        print("These may cost a reader a second read. Is there a plainer way to say each one?")
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
