"""The tests in this folder leave the repository they are committed from alone (#5792)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def test_a_commit_hook_s_repository_is_left_alone(tmp_path: Path) -> None:
    """Regression for #5792.

    git gives a hook ``GIT_DIR``. A test that ran ``git init`` for a throwaway repository
    initialised that one instead. From a worktree this wrote ``core.bare = true`` in the settings
    that all worktrees share, and git then refused to work in any of them.
    """
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    outer = tmp_path / "outer"
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(outer), *identity, *args],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    outer.mkdir()
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "first")
    git("worktree", "add", "-q", str(tmp_path / "tree"))
    before = (outer / ".git/config").read_text(encoding="utf-8"), git("log", "--all", "--format=%H")

    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test_evidence_specs.py", "-k", "test_added_spec"],
        cwd=HERE,
        env={**env, "GIT_DIR": str(outer / ".git/worktrees/tree")},
        check=False,
        capture_output=True,
        text=True,
    )

    after = (outer / ".git/config").read_text(encoding="utf-8"), git("log", "--all", "--format=%H")
    assert after == before
    assert done.returncode == 0, done.stdout
