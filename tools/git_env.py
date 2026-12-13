"""The caller's environment minus git's own variables, for tests that run git in a temp repo.

A git hook (and any process started from one) runs with ``GIT_DIR``,
``GIT_INDEX_FILE``, ``GIT_COMMON_DIR`` and friends exported for the operation in
progress. A ``git`` subprocess started from a test inherits them and works on the
repository they name instead of the temp repo: ``git -C <tmp> commit`` lands in the real
repository, and ``git init --bare <tmp>`` with ``GIT_COMMON_DIR`` set writes
``core.bare = true`` into the real repository's shared config, after which every
checkout and worktree refuses git commands (incident, 2026-12-13).

Stdlib only, so both ``tools/tests`` (``tools/`` is on ``sys.path`` through its
conftest) and the Django tests (``core_management.regeneration.tools_module``) can import
it.
"""

from __future__ import annotations

from collections.abc import Mapping
import os


def clean_git_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return ``environ`` (default ``os.environ``) without any ``GIT_`` variable."""
    source = os.environ if environ is None else environ
    return {key: value for key, value in source.items() if not key.startswith("GIT_")}
