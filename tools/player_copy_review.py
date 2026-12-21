"""List the player text a diff adds or changes, as a review table for the owner.

Usage:
    python3 tools/player_copy_review.py 5508                 # a PR number
    python3 tools/player_copy_review.py origin/main...HEAD   # a git range
    python3 tools/player_copy_review.py 5508 --out tmp/5508-player-copy.md

Each string a player reads (see ``tools/player_copy.py`` for what counts and
which staff, admin and GM paths are skipped) becomes one row: where it is sent
from (file, line and function, with a note on how it is shown and its
placeholders), the text today, and two blank columns, "Proposed" for the
``player-copy-reviewer`` agent's rewrite and "Your wording" for the owner.

The coordinator's flow (the ``issue-to-merged-pr`` skill, "Player text"):
run this, run ``player-copy-reviewer`` on the table and fix what it finds, then
load the result into an editable Claude Doc for the owner. This script only
produces the table; it never calls Claude or Claude Docs.

When the diff has no player text the output is empty (and ``--out`` writes an
empty file), which ``.github/workflows/player-copy-review.yml`` reads as
"post nothing".

Standard library only: the CI job runs it with the runner's ``python3``.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from player_copy import HELP_KIND_PREFIX, PlayerString, extract, is_player_facing_path

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

KIND_NOTES = {
    "msg": "sent to the player with msg",
    "msg_contents": "sent to everyone in the room",
    "CommandError": "a command refusal",
    "user_message": "a refusal the player reads",
    "send_narrative_message": "a narrative message",
    "create_interaction": "an Interaction in the scene log",
    "record_interaction": "an Interaction in the scene log",
    "constant": "a module constant of player text, sent from elsewhere",
    "jsx": "text on the screen",
    "toast": "a toast",
}


def _git(*args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", *args],  # noqa: S607 - git on PATH
        capture_output=True,
        text=True,
        check=True,
    ).stdout


NETWORK_ATTEMPTS = 3
NETWORK_WAIT_SECONDS = 5


def _network(*argv: str) -> str:
    """Run a command that talks to GitHub, and try again when it fails.

    One failed fetch stopped the check on PR #5586, and the log held none of git's
    own words (#5589). Each failed try prints the command's error text, and the
    last one ends the script with it.
    """
    command = " ".join(argv)
    error = ""
    for attempt in range(1, NETWORK_ATTEMPTS + 1):
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            list(argv),
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode == 0:
            return done.stdout
        error = done.stderr.strip()
        print(f"`{command}` failed, try {attempt} of {NETWORK_ATTEMPTS}: {error}", file=sys.stderr)
        if attempt < NETWORK_ATTEMPTS:
            time.sleep(NETWORK_WAIT_SECONDS)
    msg = f"`{command}` failed {NETWORK_ATTEMPTS} times: {error}"
    raise SystemExit(msg)


def _gh(*args: str) -> str:
    return _network("gh", *args)


def added_lines(diff: str) -> dict[str, set[int]]:
    """Map each file in a unified diff to the new-side line numbers it adds."""
    result: dict[str, set[int]] = defaultdict(set)
    path: str | None = None
    line = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            path = None if target == "/dev/null" else target.removeprefix("b/")
            continue
        if raw.startswith(("--- ", "diff --git")):
            continue
        hunk = _HUNK.match(raw)
        if hunk:
            line = int(hunk.group(1))
            continue
        if path is None:
            continue
        if raw.startswith("+"):
            result[path].add(line)
            line += 1
        elif raw.startswith(" "):
            line += 1
    return dict(result)


def _ensure_commit(sha: str, pr: str | None) -> None:
    probe = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"],  # noqa: S607 - git on PATH
        capture_output=True,
        check=False,
    )
    if probe.returncode == 0:
        return
    ref = f"pull/{pr}/head" if pr else sha
    _network("git", "fetch", "--no-tags", "--depth=1", "origin", ref)


def pr_diff(pr: str) -> str:
    """A PR's diff, rebuilt from the per-file patches of the files API.

    ``gh pr diff`` refuses a diff over 20,000 lines; the files API pages instead.
    A file whose patch GitHub omits (a very large one) is skipped, and said so.
    """
    patches = _gh(
        "api",
        "--paginate",
        f"repos/{{owner}}/{{repo}}/pulls/{pr}/files",
        "--jq",
        '.[] | "+++ b/" + .filename + "\n" + (.patch // "")',
    )
    for skipped in re.findall(r"^\+\+\+ b/(.+)\n(?=\+\+\+ |\Z)", patches, re.MULTILINE):
        print(f"no patch from GitHub for {skipped}; not read", file=sys.stderr)
    return patches


def resolve(target: str) -> tuple[str, str, str]:
    """Return (label, unified diff, head revision) for a PR number or a git range."""
    if target.isdigit():
        head = _gh("pr", "view", target, "--json", "headRefOid", "--jq", ".headRefOid").strip()
        _ensure_commit(head, target)
        return f"PR #{target}", pr_diff(target), head
    if ".." not in target:
        msg = f"expected a PR number or a git range like origin/main...HEAD, got {target!r}"
        raise SystemExit(msg)
    head = re.split(r"\.\.\.?", target)[1] or "HEAD"
    return target, _git("diff", "--unified=0", target), head


def changed_strings(diff: str, read: Callable[[str], str | None]) -> list[PlayerString]:
    """Player strings whose lines the diff adds or changes, in file and line order."""
    found: list[PlayerString] = []
    for path, lines in sorted(added_lines(diff).items()):
        if not is_player_facing_path(path):
            continue
        source = read(path)
        if source is None:
            continue
        found.extend(
            string
            for string in extract(source, path)
            if any(string.line <= n <= string.end_line for n in lines)
        )
    return found


def _cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")


def where_and_when(string: PlayerString) -> str:
    kind = string.kind
    if kind.startswith("prop:"):
        note = f"the {kind.removeprefix('prop:')} of a control"
    elif kind.startswith(HELP_KIND_PREFIX):
        note = f'the help a player reads for "{kind.removeprefix(HELP_KIND_PREFIX)}"'
    elif kind.startswith("narrate"):
        note = "narration"
    elif kind.startswith("broadcast"):
        note = "a line broadcast to the room or scene"
    elif kind.endswith("Result"):
        note = f"the outcome the actor reads ({kind})"
    else:
        note = KIND_NOTES.get(kind, f"passed to {kind}")
    if string.placeholders:
        note += "; fills " + ", ".join(f"`{slot}`" for slot in string.placeholders)
    return f"`{string.path}:{string.line}` `{string.function}`: {note}"


def render(label: str, strings: list[PlayerString], limit: int | None = None) -> str:
    if not strings:
        return ""
    shown = strings if limit is None else strings[:limit]
    rows = [
        f"| {index} | {_cell(where_and_when(s))} | {_cell(s.text)} |  |  |"
        for index, s in enumerate(shown, start=1)
    ]
    if len(shown) < len(strings):
        rows.append(f"\n{len(strings) - len(shown)} more strings are not shown (--limit).")
    return "\n".join(
        [
            f"# Player text in {label}",
            "",
            f"{len(strings)} strings a player reads, new or changed. Slots in braces are",
            "filled in when the line is shown.",
            "",
            "| # | Where and when | Today | Proposed | Your wording |",
            "|---|---|---|---|---|",
            *rows,
            "",
        ]
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("target", help="a PR number, or a git range like origin/main...HEAD")
    parser.add_argument("--out", type=Path, help="write the table here instead of stdout")
    parser.add_argument("--limit", type=int, help="list at most this many strings")
    args = parser.parse_args(argv)

    label, diff, head = resolve(args.target)

    def read(path: str) -> str | None:
        try:
            return _git("show", f"{head}:{path}")
        except subprocess.CalledProcessError:
            return None

    strings = changed_strings(diff, read)
    table = render(label, strings, args.limit)
    if args.out:
        args.out.write_text(table, encoding="utf-8")
        print(f"{len(strings)} player strings -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(table)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
