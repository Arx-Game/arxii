"""The git fixture helpers must never touch the repository the caller's environment names."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
from unittest import mock

from django.test import SimpleTestCase, tag

from core_management.tests._git_fixtures import init_origin_and_clone


def _bare_git(*args: str, cwd: Path) -> str:
    """Run git in ``cwd`` with every GIT_ variable removed, and return its stdout."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


class GitFixtureEnvironmentTests(SimpleTestCase):
    """A hook exports GIT_DIR and friends; the fixtures must not follow them."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.guarded = self.tmp / "guarded"
        self.guarded.mkdir()
        _bare_git("init", "-b", "main", cwd=self.guarded)
        _bare_git(
            "-c",
            "user.email=guard@example.com",
            "-c",
            "user.name=Guard",
            "commit",
            "--allow-empty",
            "-m",
            "guarded",
            cwd=self.guarded,
        )
        self.config_before = (self.guarded / ".git" / "config").read_text(encoding="utf-8")

    def _assert_guarded_repo_untouched(self) -> None:
        config_after = (self.guarded / ".git" / "config").read_text(encoding="utf-8")
        assert _bare_git("config", "core.bare", cwd=self.guarded) == "false"
        assert config_after == self.config_before
        assert _bare_git("log", "--format=%s", cwd=self.guarded) == "guarded"

    def _run_fixture_under(self, exported: dict[str, str]) -> None:
        with mock.patch.dict(os.environ, exported):
            init_origin_and_clone(self.tmp / "origin.git", self.tmp / "clone")

    @tag("regression")
    def test_git_dir_in_the_environment_does_not_reach_the_named_repo(self) -> None:
        """Regression for the core.bare incident (2026-12-13).

        A commit hook exports ``GIT_DIR``; the fixture's ``git -C <clone> config``,
        ``commit`` and ``push`` then ran against the repository ``GIT_DIR`` names
        (the real one) and wrote into its config and history.
        """
        self._run_fixture_under(
            {
                "GIT_DIR": str(self.guarded / ".git"),
                "GIT_INDEX_FILE": str(self.guarded / ".git" / "index"),
            }
        )
        self._assert_guarded_repo_untouched()

    @tag("regression")
    def test_git_common_dir_in_the_environment_does_not_mark_the_named_repo_bare(self) -> None:
        """Regression for the core.bare incident (2026-12-13).

        With ``GIT_COMMON_DIR`` exported, ``git init --bare <path>`` writes
        ``core.bare = true`` into the shared repository config instead of making
        ``<path>``, and every checkout then refuses git commands.
        """
        self._run_fixture_under({"GIT_COMMON_DIR": str(self.guarded / ".git")})
        self._assert_guarded_repo_untouched()
