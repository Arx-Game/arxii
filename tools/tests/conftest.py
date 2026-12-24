import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent))

# The commit hook runs these tests with GIT_DIR and GIT_INDEX_FILE exported for the commit
# in progress. A test that builds a repo of its own would then write to the real one: on
# 2026-12-24 a `git init` emptied a worktree's index and set core.bare on the shared
# repository (#5802). Cleared here for every test, so no test has to remember.
for _name in [name for name in os.environ if name.startswith("GIT_")]:
    del os.environ[_name]
