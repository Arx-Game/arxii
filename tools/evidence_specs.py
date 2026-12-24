"""The evidence specs a pull request adds or changes (#5745).

A spec in ``frontend/e2e/evidence/`` takes the pictures of a changed screen. CI's
``frontend-e2e`` job runs the ones this lists, and the ``frontend-screenshot`` check
passes when there is at least one. Two kinds are not listed, because CI takes no picture
of them: a deleted spec, and one that needs a server (``live-specs.txt`` and
``manual-specs.txt`` name those).

    python3 tools/evidence_specs.py --base HEAD^1 --head HEAD --output /tmp/specs

writes the paths, relative to ``frontend/`` and separated by NUL so that a space in a
name is safe, and prints ``count=<n>`` for ``$GITHUB_OUTPUT``.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

EVIDENCE_DIR = "frontend/e2e/evidence/"
_SERVER_LISTS = ("frontend/e2e/live-specs.txt", "frontend/e2e/manual-specs.txt")


def changed_evidence_specs(base: str, head: str, root: Path) -> list[str]:
    """Return the evidence specs CI runs for what ``head`` changed since it left ``base``.

    ``-z`` because git quotes an unusual name otherwise; ``--diff-filter=d`` leaves out
    deleted files, and a renamed spec is listed under its new name.
    """
    output = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            "diff",
            "-z",
            "--name-only",
            "--diff-filter=d",
            f"{base}...{head}",
            "--",
            EVIDENCE_DIR,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    need_server = specs_that_need_a_server(root)
    return [
        name for name in output.split("\0") if name.endswith(".spec.ts") and name not in need_server
    ]


def specs_that_need_a_server(root: Path) -> set[str]:
    """Return the specs the two list files name, as paths from the repository root."""
    named: set[str] = set()
    for list_file in _SERVER_LISTS:
        path = root / list_file
        if not path.exists():
            continue
        lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
        named.update(f"frontend/{line}" for line in lines if line and not line.startswith("#"))
    return named


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    specs = changed_evidence_specs(args.base, args.head, root)
    args.output.write_text(
        "\0".join(spec.removeprefix("frontend/") for spec in specs), encoding="utf-8"
    )
    for spec in specs:
        print(f"evidence spec: {spec}", file=sys.stderr)
    print(f"count={len(specs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
