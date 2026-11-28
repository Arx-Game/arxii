"""watch-ci.sh does not call a PR "OK" while review threads wait (#4882).

Green checks used to print OK even with the code-review bot's blocking comments
unread; the ruleset requires every thread resolved, so that was a false all-clear.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
WATCH = ROOT / "tools/skills/issue-to-merged-pr/scripts/watch-ci.sh"

_GH_STUB = """#!/usr/bin/env bash
case "$*" in
  "pr view"*"statusCheckRollup"*) cat "$STUB_DIR/rollup.json" ;;
  *) echo "unexpected gh call: $*" >&2; exit 1 ;;
esac
"""

GREEN = [
    {"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"}
    for n in ("backend", "frontend", "review")
]


def _threads(*resolved: bool) -> dict:
    nodes = [
        {
            "id": f"T{i}",
            "isResolved": done,
            "path": "tools/x.sh",
            "line": 54,
            "comments": {
                "nodes": [{"author": {"login": "github-actions"}, "body": f"finding {i}\nmore"}]
            },
        }
        for i, done in enumerate(resolved)
    ]
    return {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": nodes}}}}}


def _watch(
    tmp_path: Path, rollup: list, threads: dict | list, script: Path = WATCH
) -> subprocess.CompletedProcess:
    (tmp_path / "gh").write_text(_GH_STUB)
    (tmp_path / "gh").chmod(0o755)
    (tmp_path / "rollup.json").write_text(json.dumps(rollup))
    (tmp_path / "threads.json").write_text(json.dumps(threads))
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "STUB_DIR": str(tmp_path),
        "WATCH_CI_THREADS_JSON_FILE": str(tmp_path / "threads.json"),
    }
    return subprocess.run(
        ["bash", str(script), "5"], env=env, capture_output=True, text=True, check=False
    )


def test_green_checks_with_no_open_thread_are_ok(tmp_path: Path):
    proc = _watch(tmp_path, GREEN, _threads(True))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "OK"


def test_green_checks_with_an_open_thread_are_not_ok(tmp_path: Path):
    proc = _watch(tmp_path, GREEN, _threads(True, False, False))

    assert proc.returncode == 11, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[0] == "REVIEW 2 unresolved thread(s)"
    assert "tools/x.sh:54 [github-actions] finding 1" in lines[1]
    assert lines[1].endswith("(thread T1)")


@pytest.mark.parametrize("conclusion", ["FAILURE", "CANCELLED"])
def test_a_failing_check_still_wins(tmp_path: Path, conclusion: str):
    rollup = [*GREEN, {"name": "pre-commit", "status": "COMPLETED", "conclusion": conclusion}]
    proc = _watch(tmp_path, rollup, _threads(False))
    assert proc.returncode == 5
    assert proc.stdout.strip() == "FAIL pre-commit"


def _run(name: str, conclusion: str, started: str, workflow: str = "Spec evidence") -> dict:
    """One rollup entry; an empty conclusion is a run that has not finished."""
    return {
        "name": name,
        "workflowName": workflow,
        "status": "COMPLETED" if conclusion else "QUEUED",
        "conclusion": conclusion,
        "startedAt": started,
    }


_EARLIER = "2026-11-28T18:45:16Z"
_LATER = "2026-11-28T18:46:26Z"
_NOT_STARTED = "0001-01-01T00:00:00Z"


@pytest.mark.parametrize("newest_first", [False, True])
def test_a_cancelled_older_run_is_ignored_when_the_newest_passed(
    tmp_path: Path, newest_first: bool
):
    """Regression for #5340. A body edit cancels the running check and starts it again."""
    runs = [
        _run("review-evidence", "CANCELLED", _EARLIER),
        _run("review-evidence", "SUCCESS", _LATER),
    ]
    if newest_first:
        runs.reverse()

    proc = _watch(tmp_path, [*GREEN, *runs], _threads(True))

    assert proc.stdout.strip() == "OK"
    assert proc.returncode == 0, proc.stderr


def test_the_newest_run_failing_is_still_a_failure(tmp_path: Path):
    rollup = [
        *GREEN,
        _run("review-evidence", "SUCCESS", _EARLIER),
        _run("review-evidence", "FAILURE", _LATER),
    ]

    proc = _watch(tmp_path, rollup, _threads(True))

    assert proc.stdout.strip() == "FAIL review-evidence"
    assert proc.returncode == 5


def test_a_job_name_shared_by_two_workflows_is_judged_in_each(tmp_path: Path):
    rollup = [
        *GREEN,
        _run("build", "FAILURE", _EARLIER, workflow="CI"),
        _run("build", "SUCCESS", _LATER, workflow="Infra"),
    ]

    proc = _watch(tmp_path, rollup, _threads(True))

    assert proc.stdout.strip() == "FAIL build"
    assert proc.returncode == 5


@pytest.mark.parametrize("started", [_LATER, _NOT_STARTED])
def test_a_newer_unfinished_run_holds_the_verdict(tmp_path: Path, started: str):
    """Regression for #5340. The replacement run has not finished, so nothing has failed."""
    rollup = [
        *GREEN,
        _run("review-evidence", "CANCELLED", _EARLIER),
        _run("review-evidence", "", started),
    ]
    short = tmp_path / "watch-ci-short.sh"
    short.write_text(WATCH.read_text().replace("HARD_CAP=$((25 * 60))", "HARD_CAP=1"))

    proc = _watch(tmp_path, rollup, _threads(True), script=short)

    assert proc.returncode == 6, proc.stdout + proc.stderr
    assert "FAIL" not in proc.stdout


@pytest.mark.parametrize("threads", [[], {"errors": [{"message": "rate limited"}]}])
def test_an_unreadable_thread_lookup_is_not_ok(tmp_path: Path, threads: list | dict):
    """Regression for #5340. A thread lookup nobody could read printed "OK"."""
    proc = _watch(tmp_path, GREEN, threads)

    assert proc.returncode == 1, proc.stdout
    assert "OK" not in proc.stdout
    assert "could not read review threads" in proc.stderr
