"""Shared tmp-bare-origin + clone git fixture helpers for content-session tests (#3018).

Used by both the library-level session tests (``test_content_session.py``)
and the admin row-export view tests
(``web.admin.tests.test_content_row_export_views``), so the two suites can
never drift on what a "content repo checkout" fixture looks like. Never the
network, never the real lore checkout - a throwaway bare "origin" plus a
configured clone, both in a tmp dir the caller owns and cleans up.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
from unittest import TestCase, mock

from core_management.regeneration import tools_module

# ``tools/git_env.py`` is the one shared scrub (``tools/tests`` imports it too). A git hook
# exports GIT_DIR, GIT_COMMON_DIR and friends, and a git subprocess that inherits them works
# on the repository they name, not the temp one: the incident of 2026-12-13 marked the real
# repository ``core.bare = true`` this way.
clean_git_env = tools_module("git_env").clean_git_env


def isolate_git_env(testcase: TestCase) -> None:
    """Drop every ``GIT_`` variable from ``os.environ`` for one test, restoring it after.

    For tests whose code under test runs git itself (``content_push._run_git``), where
    passing ``env=`` to a subprocess call is not possible.
    """
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    testcase.addCleanup(patcher.stop)
    for key in [key for key in os.environ if key.startswith("GIT_")]:
        del os.environ[key]


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a git command in ``repo``, raising on failure."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env=clean_git_env(),
    )


def init_origin_and_clone(origin: Path, clone: Path) -> None:
    """Bare origin + a configured clone, seeded with one commit on main and pushed."""
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(origin)],
        capture_output=True,
        check=True,
        env=clean_git_env(),
    )
    subprocess.run(
        ["git", "clone", str(origin), str(clone)],
        capture_output=True,
        check=True,
        env=clean_git_env(),
    )
    run_git(clone, "config", "user.email", "test@example.com")
    run_git(clone, "config", "user.name", "Test")
    (clone / "README.md").write_text("# test repo\n", encoding="utf-8")
    run_git(clone, "add", ".")
    run_git(clone, "commit", "-m", "initial")
    run_git(clone, "push", "-u", "origin", "main")
