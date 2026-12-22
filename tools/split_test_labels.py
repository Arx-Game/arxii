"""Split every backend test module into CI shards of about equal run time.

    python3 tools/split_test_labels.py --plan plan/ --of 12 --times times/
    python3 tools/split_test_labels.py --part 1 --of 12 --times times/

``--plan`` writes ``shard-1.txt`` to ``shard-12.txt`` (the dotted labels of each
shard, ready to pass to ``arx test``) and ``shard-count``. CI runs it once, then
every shard reads its own file, so the shards cannot disagree about the split.
``--part`` prints a single shard, for a local look.

There is no list of apps or timings to maintain. Each run re-discovers the modules
under ``src/`` and checks that the shards hold each one exactly once, so a new test
module cannot be left out of CI. ``--times`` names a directory of the
``class-times.tsv`` files CI uploads from every shard (``gh run download <run-id>
-p 'class-times-*' -D times``); the shards are balanced on those seconds. A module
with no timing is estimated from its ``def test_`` count, and a missing or stale
timing only unbalances the shards.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys
from typing import NoReturn

SRC_DIR = Path(__file__).resolve().parent.parent / "src"

#: These match ``test*.py`` and hold no tests: the test runner, the test settings,
#: and the settings shim for spawned workers.
CONFIG_DIR = SRC_DIR / "server" / "conf"
SETTINGS_SHIM = SRC_DIR / "test_settings.py"

SECONDS_PER_UNTIMED_TEST = 0.25

_TEST_DEF_RE = re.compile(r"^\s*(?:async )?def test_", re.MULTILINE)


def _fail(message: str) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def discover_test_modules() -> dict[str, int]:
    """Map each test module (dotted label) to its ``def test_`` count.

    The file pattern is Django's own, ``test*.py``, so a split run covers what a
    run of the whole tree would.
    """
    modules: dict[str, int] = {}
    for path in sorted(SRC_DIR.rglob("test*.py")):
        parts = path.relative_to(SRC_DIR).parts
        if (
            path.parent == CONFIG_DIR
            or path == SETTINGS_SHIM
            or any(p.startswith(".") or p == "node_modules" for p in parts)
        ):
            continue
        label = ".".join(path.relative_to(SRC_DIR).with_suffix("").parts)
        modules[label] = len(_TEST_DEF_RE.findall(path.read_text(encoding="utf-8")))
    if not modules:
        _fail(f"no test modules found under {SRC_DIR}")
    return modules


def load_timings(directory: Path | None, known: set[str]) -> dict[str, float]:
    """Sum the seconds of each known module from the ``class-times.tsv`` files below ``directory``.

    A line that does not parse is skipped: timings only steer the balance, so a bad
    one must never stop a run.
    """
    seconds: defaultdict[str, float] = defaultdict(float)
    if directory is None:
        return {}
    for path in sorted(directory.rglob("class-times.tsv")):
        for line in path.read_text(encoding="utf-8").splitlines():
            module, _, rest = line.partition("\t")
            try:
                spent = float(rest.rpartition("\t")[2])
            except ValueError:
                continue
            if module in known and spent >= 0:
                seconds[module] += spent
    return dict(seconds)


def partition(weights: dict[str, float], parts: int) -> list[list[str]]:
    """Assign the heaviest module first, each to the lightest shard so far."""
    bins: list[list[str]] = [[] for _ in range(parts)]
    totals = [0.0] * parts
    for label, weight in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])):
        lightest = totals.index(min(totals))
        totals[lightest] += weight
        bins[lightest].append(label)
    return [sorted(labels) for labels in bins]


def split(modules: dict[str, int], timings: dict[str, float], parts: int) -> list[list[str]]:
    """Return ``parts`` shards that hold every module exactly once."""
    shards = partition(
        {
            label: timings.get(label, count * SECONDS_PER_UNTIMED_TEST)
            for label, count in modules.items()
        },
        parts,
    )
    if sorted(label for shard in shards for label in shard) != sorted(modules) or not all(shards):
        _fail("the shards are not a complete, non-overlapping cover of the test modules")
    return shards


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--of", type=int, dest="parts", required=True, help="Total shards")
    parser.add_argument("--part", type=int, help="1-indexed shard to print")
    parser.add_argument("--plan", type=Path, help="Directory to write every shard's labels to")
    parser.add_argument("--times", type=Path, help="Directory of downloaded class-times files")
    args = parser.parse_args()

    if (args.part is None) == (args.plan is None):
        parser.error("give exactly one of --part and --plan")
    if args.parts < 1 or (args.part is not None and not 1 <= args.part <= args.parts):
        parser.error("need 1 <= part <= of")

    modules = discover_test_modules()
    timings = load_timings(args.times, set(modules))
    shards = split(modules, timings, args.parts)
    print(f"{len(timings)} of {len(modules)} modules timed", file=sys.stderr)

    if args.part is not None:
        print(" ".join(shards[args.part - 1]))
        return 0
    args.plan.mkdir(parents=True, exist_ok=True)
    for number, labels in enumerate(shards, start=1):
        (args.plan / f"shard-{number}.txt").write_text(" ".join(labels) + "\n", encoding="utf-8")
    (args.plan / "shard-count").write_text(f"{args.parts}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
