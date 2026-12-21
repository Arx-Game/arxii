"""Split every backend test module into CI shards of about equal run time.

    uv run python tools/split_test_labels.py --part 1 --of 12

prints the dotted labels of shard 1 of 12, ready to pass to ``arx test``. There is
no list of apps to maintain: every run re-discovers the modules under ``src/`` and
checks that the shards hold each one exactly once, so a new test module cannot be
left out of CI.

Shards are balanced with the seconds recorded in ``test_module_seconds.tsv``. A
module with no record is estimated from its ``def test_`` count. A stale record
only unbalances the shards. To refresh it from a green CI run:

    gh run download <run-id> -p 'class-times-*' -d /tmp/times
    uv run python tools/split_test_labels.py --record /tmp/times
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys
from typing import NoReturn

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
TIMINGS_FILE = Path(__file__).resolve().parent / "test_module_seconds.tsv"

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


def load_timings() -> dict[str, float]:
    """The recorded seconds of each module, or nothing before the first record."""
    if not TIMINGS_FILE.exists():
        return {}
    rows = (line.split("\t") for line in TIMINGS_FILE.read_text(encoding="utf-8").splitlines())
    return {label: float(seconds) for label, seconds in rows}


def partition(weights: dict[str, float], parts: int) -> list[list[str]]:
    """Assign the heaviest module first, each to the lightest shard so far."""
    bins: list[list[str]] = [[] for _ in range(parts)]
    totals = [0.0] * parts
    for label, weight in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])):
        lightest = totals.index(min(totals))
        totals[lightest] += weight
        bins[lightest].append(label)
    return [sorted(labels) for labels in bins]


def record(directory: Path) -> None:
    """Rewrite the timings file from the per-class figures CI uploaded."""
    seconds: defaultdict[str, float] = defaultdict(float)
    for path in directory.rglob("class-times.tsv"):
        for line in path.read_text(encoding="utf-8").splitlines():
            module, _class_name, spent = line.split("\t")
            seconds[module] += float(spent)
    if not seconds:
        _fail(f"no class-times.tsv found under {directory}")
    known = discover_test_modules()
    lines = [f"{module}\t{seconds[module]:.1f}\n" for module in sorted(seconds) if module in known]
    TIMINGS_FILE.write_text("".join(lines), encoding="utf-8")
    print(f"recorded {len(lines)} modules", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", type=int, help="1-indexed shard to print")
    parser.add_argument("--of", type=int, dest="parts", help="Total shards")
    parser.add_argument("--record", type=Path, help="Directory of downloaded CI timings")
    args = parser.parse_args()

    if args.record:
        record(args.record)
        return 0
    if args.part is None or args.parts is None or not 1 <= args.part <= args.parts:
        parser.error("give --part and --of, with 1 <= part <= of, or --record")

    modules = discover_test_modules()
    timings = load_timings()
    shards = partition(
        {
            label: timings.get(label, count * SECONDS_PER_UNTIMED_TEST)
            for label, count in modules.items()
        },
        args.parts,
    )

    # Emit nothing sooner than run a subset.
    if sorted(label for shard in shards for label in shard) != sorted(modules) or not all(shards):
        _fail("the shards are not a complete, non-overlapping cover of the test modules")

    print(" ".join(shards[args.part - 1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
