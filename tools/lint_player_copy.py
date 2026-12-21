"""Flag the mechanical shapes the owner rejects in text players read.

The lintable subset of his player-copy rules (memory
``feedback-player-copy-no-commas-no-empty-lines``,
``feedback-player-copy-magic-voice-not-service-desk``,
``feedback-player-text-no-prepositions-no-abstract-verbs``). The
``player-copy-reviewer`` agent reads a diff's strings for the whole set; this
hook catches the instances a regex can name. Which strings count as player text,
and which paths are excluded as staff, admin or GM tooling, is decided in
``tools/player_copy.py``.

Rules, each a token in ``tools/player_copy_baseline.txt``:

- ``COMMA_IN_SHORT_LINE``: a comma after a word, in a string of at most
  ``SHORT_LINE_WORDS`` words (slots such as ``{name}`` do not count as words).
  "Commas are the enemy" (2026-11-29); "if we have a user-facing construction
  that contains a comma you may be stepping away from God's light" (2026-11-30),
  on "Your cast's own resonance, whole". A number like ``1,000`` is not a hit.
- ``SERVICE_DESK``: "confirm to", "proceed anyway" or "are you sure". "They're
  calling down magic, not calling their banker when he might be out to lunch"
  (2026-12-02). The checkbox or button carries the consent.
- ``TRAILING_PARTICIPLE``: a sentence that ends in a clause hung on a comma by a
  participle and a preposition (", leaving them with nothing", ", drawn from
  the well"). Kept narrow on purpose: an ``-ing`` word followed by a preposition,
  or an ``-ed`` word followed by "by", and only in the last clause of a sentence.
- ``NOBODY_CLAUSE``: "nobody" or "no one" (with an optional "else") followed by a
  verb or an auxiliary: "danger nobody wrote down", "a row nobody reads", "nobody
  is told", "no one can". "'nobody <x>' is very much a claudism" (2026-12-13, on a
  GM dialog caption). The plain wording names the actual thing: "Use this for
  danger the story has not covered". A presence fact is not a hit: "Nobody else
  here.", "No one is home.", "No one is out in public spaces.", "No one has honored
  this deed yet." (an empty state says a fact about the world, not about the
  screen). The existing "nobody else can/may/sees" captions stay with
  ``tools/lint_overexplaining_copy.py``.

Suppress with ``# noqa: PLAYER_COPY - <reason>`` (``// noqa: ...`` or
``{/* noqa: ... */}`` in TSX) on the string's line or the line above. A bare
token with no reason does not suppress: it is indistinguishable from an oversight.

Grandfathering is a count ratchet, like ``tools/lint_noqa_ratchet.py``: the hook
counts every hit in the repo and fails when a rule's total is above its baseline
(a new hit) or below it (a fix landed; lower the baseline to lock it in). On a
failure it lists the hits in the files that differ from HEAD (the commit being
made), so the author sees which line. ``--list`` prints every hit in the repo.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys

from player_copy import HELP_KIND_PREFIX, PlayerString, extract, is_player_facing_path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_FILE = REPO_ROOT / "tools" / "player_copy_baseline.txt"

#: A string this short reads as a label or a status line, where a comma is a smell.
SHORT_LINE_WORDS = 8

#: A trailing participle hangs off a clause of at least this many words.
MIN_HEAD_WORDS = 2
#: A suppression reason shorter than this is no reason.
MIN_REASON_CHARS = 3

SUPPRESSION = re.compile(r"noqa:\s*PLAYER_COPY\b(?P<reason>[^\n]*)", re.IGNORECASE)

_SLOT = re.compile(r"\{[^{}]*\}|%\([a-z_]+\)[sd]|%[sd]")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")
# A comma that follows a word or a closing bracket or quote, not one between digits.
_COMMA = re.compile(r"(?<=[A-Za-z)\"'’])\s*,\s+(?=\S)")
_SERVICE_DESK = re.compile(r"\b(confirm to|proceed anyway|are you sure)\b", re.IGNORECASE)
_PREPOSITIONS = (
    "about|across|after|against|at|before|beyond|by|for|from|in|into|of|off|on|onto|"
    "out|over|through|to|toward|towards|under|upon|with|within|without"
)
# -ing words that are nouns or prepositions, never a participle hung on a comma.
_NOT_PARTICIPLES = frozenset(
    {
        "anything",
        "bring",
        "building",
        "ceiling",
        "during",
        "evening",
        "everything",
        "king",
        "morning",
        "nothing",
        "ring",
        "something",
        "spring",
        "string",
        "thing",
        "wedding",
        "wing",
    }
)
_TRAILING = re.compile(
    rf",\s+(?P<word>[A-Za-z]+ing|[A-Za-z]+ed(?=\s+by\b))\s+(?:{_PREPOSITIONS})\b[^,;:]*$",
    re.IGNORECASE,
)
_SUBORDINATE_START = re.compile(
    r"^\W*(after|although|as|because|before|if|once|since|though|unless|until|when|"
    r"whenever|where|while)\b",
    re.IGNORECASE,
)
# "nobody"/"no one", an optional "else", then the next word. A verb, an auxiliary or a
# modal after it makes a clause; a place or a noun ("here", "home", "in the room") does not.
_NOBODY = re.compile(
    r"\b(?:nobody|no one)(?:\s+else)?\s+(?P<word>[A-Za-z]+(?:['’][a-z]+)?)", re.IGNORECASE
)
_NOBODY_AUXILIARIES = frozenset(
    {
        "is", "are", "was", "were", "be", "been", "am", "has", "have", "had", "will",
        "would", "can", "could", "may", "might", "must", "should", "shall", "do", "does",
        "did", "need",
        "isn't", "aren't", "wasn't", "weren't", "hasn't", "haven't", "hadn't", "won't",
        "wouldn't", "can't", "couldn't", "mustn't", "shouldn't", "doesn't", "didn't",
        "don't",
        # An adverb ahead of the verb: "nobody ever reads", "nobody really knows".
        "ever", "never", "always", "really", "actually", "yet", "still", "even", "just",
        "usually", "often", "likely", "truly", "simply", "quite",
    }
)  # fmt: skip
# Irregular verbs and short verbs the suffix test misses: "nobody wrote", "nobody sees".
_NOBODY_VERBS = frozenset(
    {
        "wrote", "knew", "told", "saw", "heard", "felt", "found", "made", "took", "gave",
        "got", "went", "came", "thought", "meant", "said", "left", "sent", "kept", "held",
        "put", "ran", "won", "lost", "met", "paid", "built", "taught", "caught", "brought",
        "bought", "sold", "stood", "spoke", "chose", "forgot", "began", "drew", "read",
        "sees", "says", "asks", "owns", "uses", "tries",
    }
)  # fmt: skip
# Words ending in -s or -ed after "nobody" that are not a verb.
_NOBODY_NOT_VERBS = frozenset(
    {
        "sometimes", "besides", "perhaps", "this", "his", "its", "yes", "less",
        "plus", "thus", "towards", "afterwards", "upstairs", "downstairs", "indoors",
        "outdoors", "nowadays", "ahead", "instead", "indeed", "seed", "weed",
        "feed", "speed", "breed", "hundred",
    }
)  # fmt: skip
#: A word of at least this many letters ending in -s or -ed is read as a verb.
_MIN_VERB_SUFFIX_LETTERS = 4
_SENTENCE_END = re.compile(r"[.!?…]+[\"'’)]*(?:\s+|$)")

RULES = ("COMMA_IN_SHORT_LINE", "SERVICE_DESK", "TRAILING_PARTICIPLE", "NOBODY_CLAUSE")
_AUXILIARY_BE = frozenset({"is", "are", "was", "were"})
_AUXILIARY_HAVE = frozenset({"has", "have", "had"})
# Past participles that do not end in -ed: "No one is told", "nobody is seen".
_IRREGULAR_PARTICIPLES = frozenset(
    {
        "told", "seen", "known", "given", "shown", "heard", "read", "written", "made",
        "taken", "kept", "sent", "held", "found", "lost", "paid", "built", "taught",
        "caught", "brought", "bought", "sold", "chosen", "spoken", "forgotten", "drawn",
    }
)  # fmt: skip
_NEXT_WORD = re.compile(r"^\s+([A-Za-z]+)")
_YET = re.compile(r"\byet\b", re.IGNORECASE)


def _is_participle(word: str) -> bool:
    lowered = word.lower()
    return lowered.endswith("ed") or lowered in _IRREGULAR_PARTICIPLES


def _is_presence_fact(word: str, rest: str) -> bool:
    """True for an empty state that says a fact about the world, not the screen.

    "No one is out in public spaces." (a state or a place after "is"), "No one has
    honored this deed yet." and "Nobody nominated yet this week." (an -ed word and
    "yet"). "No one is told" and "nobody wrote down" are claudisms, not presence facts.
    """
    lowered = word.lower()
    sentence = _SENTENCE_END.split(rest, maxsplit=1)[0]
    following = _NEXT_WORD.match(rest)
    if lowered in _AUXILIARY_BE:
        if following is None:
            return False
        next_word = following.group(1)
        return not (_is_participle(next_word) or next_word.lower().endswith("ing"))
    if lowered in _AUXILIARY_HAVE:
        return (
            following is not None
            and _is_participle(following.group(1))
            and bool(_YET.search(sentence))
        )
    return lowered.endswith("ed") and bool(_YET.search(sentence))


@dataclass(frozen=True)
class Hit:
    rule: str
    string: PlayerString
    detail: str

    def render(self) -> str:
        s = self.string
        return f"{s.path}:{s.line}: {self.rule} {self.detail}: {s.text!r}"


def _sentences(text: str) -> Iterator[str]:
    start = 0
    for match in _SENTENCE_END.finditer(text):
        yield text[start : match.start()]
        start = match.end()
    if start < len(text):
        yield text[start:]


def _is_clause_word(word: str) -> bool:
    lowered = word.lower().replace("’", "'")
    if lowered in _NOBODY_NOT_VERBS or lowered.endswith("'s"):
        return False
    if lowered in _NOBODY_AUXILIARIES or lowered in _NOBODY_VERBS:
        return True
    return (
        len(lowered) >= _MIN_VERB_SUFFIX_LETTERS
        and lowered.endswith(("ed", "s"))
        and not lowered.endswith("ss")
    )


def _nobody_clause(literal: str) -> str | None:
    """The first "nobody <verb>" phrase in ``literal``, or None."""
    for match in _NOBODY.finditer(literal):
        word = match.group("word")
        if not _is_clause_word(word):
            continue
        if _is_presence_fact(word, literal[match.end() :]):
            continue
        return match.group(0)
    return None


def check_string(string: PlayerString) -> Iterator[Hit]:
    """Yield every rule ``string`` breaks."""
    text = string.text
    literal = _SLOT.sub(" ", text)
    nobody = _nobody_clause(literal)
    if nobody:
        yield Hit("NOBODY_CLAUSE", string, f'("{nobody}")')
    words = _WORD.findall(literal)
    if 0 < len(words) <= SHORT_LINE_WORDS and _COMMA.search(literal):
        yield Hit("COMMA_IN_SHORT_LINE", string, f"(a comma in a {len(words)}-word line)")
    desk = _SERVICE_DESK.search(text)
    if desk:
        yield Hit("SERVICE_DESK", string, f'("{desk.group(0)}")')
    for raw_sentence in _sentences(literal):
        sentence = raw_sentence.strip()
        trailing = _TRAILING.search(sentence)
        if trailing is None or trailing.group("word").lower() in _NOT_PARTICIPLES:
            continue
        # The clause before the comma must stand alone: "You slip in, keeping to the
        # shadows." is a hit; "When on, signing in asks for a code." is a subject.
        head = sentence[: trailing.start()]
        if len(_WORD.findall(head)) < MIN_HEAD_WORDS or _SUBORDINATE_START.match(head):
            continue
        yield Hit("TRAILING_PARTICIPLE", string, f'(", {trailing.group("word")} ...")')
        break


def _suppressed(lines: list[str], string: PlayerString) -> bool | None:
    """True when suppressed with a reason, None when the token has no reason."""
    first = max(0, string.line - 2)
    for line in lines[first : string.end_line]:
        match = SUPPRESSION.search(line)
        if match:
            reason = re.sub(r"^[\s:–—-]+|\*/\}?\s*$", "", match.group("reason")).strip()
            return True if len(reason) >= MIN_REASON_CHARS else None
    return False


def check_source(source: str, path: str) -> Iterator[Hit]:
    """Yield every unsuppressed hit in one file. A reasonless noqa is its own hit."""
    lines = source.split("\n")
    for string in extract(source, path):
        if string.kind.startswith(HELP_KIND_PREFIX):
            # A command's help is prose. These rules were written for short lines and
            # labels; the player-copy-reviewer agent reads help instead (#5628).
            continue
        hits = list(check_string(string))
        if not hits:
            continue
        state = _suppressed(lines, string)
        if state is True:
            continue
        if state is None:
            yield Hit(hits[0].rule, string, "(the noqa: PLAYER_COPY here gives no reason)")
            continue
        yield from hits


def repo_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "src", "frontend/src"],  # noqa: S607 - git on PATH
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [path for path in out.split() if is_player_facing_path(path)]


def scan(paths: Iterable[str]) -> list[Hit]:
    hits: list[Hit] = []
    for path in paths:
        full = REPO_ROOT / path
        if not full.is_file():
            continue
        hits.extend(check_source(full.read_text(encoding="utf-8"), path))
    return hits


def read_baseline() -> dict[str, int]:
    baseline: dict[str, int] = {}
    for raw in BASELINE_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            rule, _, count = line.partition(" ")
            baseline[rule] = int(count)
    return baseline


def changed_files() -> set[str]:
    """Files that differ from HEAD, staged or not: the commit being made."""
    out = subprocess.run(
        ["git", "diff", "--name-only", "HEAD"],  # noqa: S607 - git on PATH
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return set(out.split())


def main(argv: list[str]) -> int:
    all_hits = scan(repo_files())
    if argv[:1] == ["--list"]:
        for hit in all_hits:
            print(hit.render())
        return 0
    changed = changed_files()
    baseline = read_baseline()
    failures: list[str] = []
    for rule in RULES:
        actual = sum(1 for hit in all_hits if hit.rule == rule)
        allowed = baseline.get(rule, 0)
        if actual > allowed:
            local = [
                hit.render() for hit in all_hits if hit.rule == rule and hit.string.path in changed
            ]
            failures.append(
                f"{rule}: {actual} hits in player text, above the baseline of {allowed}.\n"
                "  Rewrite the line (see tools/agents/player-copy-reviewer.md for the owner's\n"
                "  rules), or add `noqa: PLAYER_COPY - <reason>` where the shape is right.\n"
                "  Hits in the files this commit changes (grandfathered ones included):\n    "
                + ("\n    ".join(local) or "(none here; run with --list to see every hit)")
            )
        elif actual < allowed:
            failures.append(
                f"{rule}: {actual} hits in player text, below the baseline of {allowed}.\n"
                f"  A fix landed. Lock it in: lower the {rule} line in\n"
                f"  {BASELINE_FILE.relative_to(REPO_ROOT)} to {actual}."
            )
    if failures:
        print("player-copy lint failed:\n\n" + "\n\n".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
