import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def _no_outer_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the repository a commit is made in away from these tests (#5792).

    A commit hook gets ``GIT_DIR`` and ``GIT_INDEX_FILE``, and git prefers them to the folder it
    runs in. A test's throwaway repository would then be the real one.
    """
    for key in [key for key in os.environ if key.startswith("GIT_")]:
        monkeypatch.delenv(key)
