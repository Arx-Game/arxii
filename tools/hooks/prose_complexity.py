"""Flag sentences whose structure costs a reader a second read.

This is a pointer, not a gate. It counts the structures that make a sentence
expensive (clauses joined by commas, a trailing ", which" clause, a clause hung
on a comma by a participle, a "both" or "either" pointing back at the clause
before, a long list run together, a short slogan that ends on a bare verb) and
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
# ", bought with points a thread earns", ", made by the implementer": a comma, a past
# participle and a preposition hang a clause on the noun before it and leave out who
# does the thing. The owner called this shape the most noticeable agent habit of all
# (the title of #4458, 2026-12-02).
IRREGULAR_PARTICIPLES = (
    "bought|paid|built|made|kept|held|written|shown|given|taken|set|read|sold|told|found|"
    "drawn|run|sent|spent|worn|known|seen|done|left|put|cut|fed|led|won|hung|brought|"
    "taught|caught|chosen|driven|hidden"
)
COMMA_PARTICIPLE = re.compile(
    rf",\s+(\w+ed|{IRREGULAR_PARTICIPLES})\s+({PREPOSITIONS}|as)\b", re.IGNORECASE
)
# ", each naming its demo screen", ", replacing the old commands": the same habit with
# an -ing word. Nouns and prepositions that end in -ing are common, so this one only
# adds to a score and never puts a sentence over budget alone.
NOT_PARTICIPLES = (
    "during|including|according|regarding|nothing|something|anything|everything|string|"
    "spring|evening|morning|building|meeting|setting|warning|ceiling|sibling|surprising|"
    "existing|missing|remaining|pending|ongoing|outstanding|working|interesting"
)
COMMA_ING = re.compile(
    rf",\s+(?:each\s+|all\s+)?(?!(?:{NOT_PARTICIPLES})\b)(\w{{3,}}ing)\b", re.IGNORECASE
)
# "three points, yours to spend": an agent addressing a user where nobody else is in
# the picture. The owner called the "yours to <verb>" address glaring (2026-12-02).
YOURS_TO = re.compile(r"\byours\s+to\s+\w+", re.IGNORECASE)
# "Yours to hold." "Mistakes cost." "Order matters.": a slogan of a few words that ends
# on a bare verb, with nothing for the verb to act on. The owner called it the most
# distinctive tell of Claude's writing and said no human writes that way (2026-12-15).
# A pattern cannot tell a verb from a noun, so it looks for the two shapes that
# carry the habit: a short sentence ending "to <verb>", and a two-word sentence of a
# bare noun and a verb. A pronoun subject ("It works.") is ordinary speech and passes.
SHORT_TO_VERB = re.compile(r"^(?:\w+\s+){0,2}to\s+(?!date\b|scale\b)[a-z]+[.!]$")
BARE_SLOGAN = re.compile(r"^([A-Z][a-z]+)\s+([a-z]+)[.!]$")
PRONOUN_SUBJECTS = frozenset(
    [
        "it",
        "this",
        "that",
        "these",
        "those",
        "he",
        "she",
        "they",
        "we",
        "i",
        "you",
        "nobody",
        "everybody",
        "somebody",
        "everyone",
        "someone",
        "nothing",
        "everything",
        "something",
        "none",
        "all",
        "both",
        "each",
    ]
)
NOT_VERB_ENDINGS = frozenset(
    [
        "here",
        "there",
        "now",
        "too",
        "again",
        "yet",
        "later",
        "first",
        "last",
        "fine",
        "enough",
        "ready",
        "done",
        "open",
        "closed",
        "true",
        "false",
        "wrong",
        "right",
        "so",
        "well",
        "also",
        "instead",
        "alone",
    ]
)
CLAUSE_JOIN = re.compile(r",\s+(and|but|so|while|though|although|because)\b", re.IGNORECASE)
CODE_SPAN = re.compile(r"`[^`]*`")
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# A sentence may end inside bold or italics ("**Mistakes cost.** That is ...").
SENTENCE_END = re.compile(r"(?:(?<=[.!?])|(?<=[.!?]\*)|(?<=[.!?]\*\*))\s+(?=[A-Z\"“(*])")


@dataclass
class Finding:
    text: str
    score: int
    reasons: list[str] = field(default_factory=list)


def _hung_clauses(unquoted: str, finding: Finding, over_budget: int) -> None:
    """Score a clause hung on a comma, and a "yours to" address to the reader."""
    preposition = COMMA_PREPOSITION.search(unquoted)
    if preposition:
        word = preposition.group(1).lower()
        finding.score += over_budget
        finding.reasons.append(
            f"', {word} ...' leaves the reader to guess how it relates to the sentence: "
            "can a verb say it (using, containing, shown in, caused by)"
        )
    participle = COMMA_PARTICIPLE.search(unquoted)
    if participle:
        words = f"{participle.group(1).lower()} {participle.group(2).lower()}"
        finding.score += over_budget
        finding.reasons.append(
            f"', {words} ...' hangs a clause on the comma and leaves out who does it: "
            "write a sentence in which a person or thing does something"
        )
    address = YOURS_TO.search(unquoted)
    if address:
        finding.score += over_budget
        finding.reasons.append(
            f"'{address.group(0).lower()}' addresses the reader with nobody to contrast them "
            "with: name the state or the thing"
        )
    hanging = COMMA_ING.search(unquoted)
    if hanging:
        finding.score += 2
        finding.reasons.append(
            f"', {hanging.group(1).lower()} ...' hangs a clause on the comma: "
            "can it be a sentence of its own"
        )


def _verb_final_slogan(unquoted: str, finding: Finding, over_budget: int) -> None:
    """Score a short sentence that ends on a bare verb ("Mistakes cost.")."""
    sentence = unquoted.strip().strip("*_").strip()
    slogan = SHORT_TO_VERB.match(sentence)
    if not slogan:
        bare = BARE_SLOGAN.match(sentence)
        if (
            bare
            and bare.group(1).lower() not in PRONOUN_SUBJECTS
            and bare.group(2) not in NOT_VERB_ENDINGS
            and not bare.group(2).endswith(("ed", "ly"))
        ):
            slogan = bare
    if slogan:
        finding.score += over_budget
        finding.reasons.append(
            "a short sentence that ends on a bare verb reads as a slogan no person would "
            "write: say what the verb acts on, or fold it into the sentence before"
        )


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
            "main clause named: name them again in a sentence of their own"
        )
    elif trailing:
        # A plain ", which has no age field" is fine on its own; it adds a little.
        finding.score += len(trailing)
        finding.reasons.append(f"trailing ', {trailing[0].lower()} ...' clause")
    elif back:
        finding.score += 1
        finding.reasons.append(f"'{back[0].lower()}' points back instead of naming its things")
    _hung_clauses(unquoted, finding, SENTENCE_BUDGET + 1)
    _verb_final_slogan(unquoted, finding, SENTENCE_BUDGET + 1)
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
    _hung_clauses(unquoted, finding, TITLE_BUDGET + 1)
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
