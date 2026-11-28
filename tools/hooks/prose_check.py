"""Claude Code PreToolUse hook: point out hard-to-read sentences in an issue or PR.

When an agent runs `gh issue create|edit|comment` or `gh pr create|edit|comment`,
this hook scores the title and body with `prose_complexity` and, if any sentence
is over budget, hands the agent the list as additional context. It never blocks
the command: the agent decides whether each sentence has a plainer version and,
if so, edits the issue or PR straight after.

Always exits 0, and prints nothing when there is nothing to say.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Installed as a sibling copy named arxii_prose_complexity.py; in the checkout it is
# prose_complexity.py.
try:
    import arxii_prose_complexity as prose_complexity  # type: ignore[import-not-found]
except ImportError:
    import prose_complexity  # type: ignore[no-redef]

WRITE_VERBS = {"create", "edit", "comment"}
TITLE_FLAGS = {"--title", "-t"}
BODY_FLAGS = {"--body", "-b"}
BODY_FILE_FLAGS = {"--body-file", "-F"}


def gh_text(command: str) -> tuple[str | None, list[str]]:
    """Return the title and body texts a `gh issue/pr` write command would post."""
    try:
        # punctuation_chars splits "; && |" off the quoted words around them, so
        # `--body "..."; echo` does not read the ";" as part of the body.
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return None, []
    for index, word in enumerate(words):
        if word != "gh" or index + 2 >= len(words):
            continue
        if words[index + 1] not in {"issue", "pr"} or words[index + 2] not in WRITE_VERBS:
            continue
        title: str | None = None
        bodies: list[str] = []
        rest = words[index + 3 :]
        for position, flag in enumerate(rest):
            name, _, inline = flag.partition("=")
            value = inline or (rest[position + 1] if position + 1 < len(rest) else "")
            if name in TITLE_FLAGS:
                title = value
            elif name in BODY_FLAGS:
                bodies.append(value)
            elif name in BODY_FILE_FLAGS and value and value != "-":
                with contextlib.suppress(OSError):
                    bodies.append(Path(value).read_text(encoding="utf-8"))
        return title, bodies
    return None, []


def advice(command: str) -> str:
    title, bodies = gh_text(command)
    lines: list[str] = []
    if title:
        lines.extend(prose_complexity.check_title(title))
    for body in bodies:
        lines.extend(prose_complexity.check_text(body))
    if not lines:
        return ""
    return (
        "Prose check (advisory): these sentences may make the owner read them twice. "
        "For each, decide whether a plainer version exists: say what kind of change a "
        "title is, tell changes as before and now, and name things instead of pointing "
        "back with 'both' or 'either'. Do not chop sentences into fragments to lower "
        "the score. If you rewrite any, edit the issue or PR right after this command.\n"
        + "\n".join(lines)
    )


def main() -> int:
    try:
        event = json.load(sys.stdin)
        command = event.get("tool_input", {}).get("command", "")
        text = advice(command) if isinstance(command, str) else ""
    except Exception:  # noqa: BLE001 - a hook failure must never get in the way
        return 0
    if text:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "additionalContext": text,
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
