"""Which evidence specs a pull request adds or changes (#5745), read from a real git repo."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import evidence_specs

SCRIPT = Path(evidence_specs.__file__)
EVIDENCE = "frontend/e2e/evidence"


class ChangedEvidenceSpecsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.git("init", "-q", "-b", "main")
        self.write(f"{EVIDENCE}/old-1.spec.ts", "old")
        self.write("frontend/src/Page.tsx", "page")
        self.base = self.commit()

    def git(self, *args: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        return subprocess.run(
            ["git", *identity, "-c", "commit.gpgsign=false", *args],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def changed(self) -> list[str]:
        self.commit()
        return evidence_specs.changed_evidence_specs(self.base, "HEAD", self.repo)

    def test_no_evidence_spec(self) -> None:
        self.write("frontend/src/Page.tsx", "changed")
        self.write("frontend/e2e/other.spec.ts", "not evidence")
        self.write(f"{EVIDENCE}/fixtures/rows.ts", "not a spec")
        self.assertEqual(self.changed(), [])

    def test_added_spec(self) -> None:
        self.write(f"{EVIDENCE}/new-2.spec.ts", "new")
        self.assertEqual(self.changed(), [f"{EVIDENCE}/new-2.spec.ts"])

    def test_changed_spec(self) -> None:
        self.write(f"{EVIDENCE}/old-1.spec.ts", "changed")
        self.assertEqual(self.changed(), [f"{EVIDENCE}/old-1.spec.ts"])

    def test_deleted_spec(self) -> None:
        (self.repo / f"{EVIDENCE}/old-1.spec.ts").unlink()
        self.assertEqual(self.changed(), [])

    def test_renamed_spec_counts_under_its_new_name(self) -> None:
        self.git("mv", f"{EVIDENCE}/old-1.spec.ts", f"{EVIDENCE}/moved-1.spec.ts")
        self.assertEqual(self.changed(), [f"{EVIDENCE}/moved-1.spec.ts"])

    def test_names_with_a_space_or_an_accent_stay_whole(self) -> None:
        self.write(f"{EVIDENCE}/two words.spec.ts", "new")
        self.write(f"{EVIDENCE}/é.spec.ts", "new")
        self.assertEqual(
            sorted(self.changed()),
            [f"{EVIDENCE}/two words.spec.ts", f"{EVIDENCE}/é.spec.ts"],
        )

    def test_a_change_on_main_after_the_branch_left_is_not_the_prs(self) -> None:
        self.git("checkout", "-q", "-b", "pr")
        self.write(f"{EVIDENCE}/mine.spec.ts", "mine")
        self.commit()
        self.git("checkout", "-q", "main")
        self.write(f"{EVIDENCE}/old-1.spec.ts", "changed on main")
        self.commit()
        self.assertEqual(
            evidence_specs.changed_evidence_specs("main", "pr", self.repo),
            [f"{EVIDENCE}/mine.spec.ts"],
        )

    def test_command_leaves_out_a_spec_that_needs_a_server(self) -> None:
        """The command as ci.yml runs it: a file of names for Playwright and a count."""
        (self.repo / "tools").mkdir()
        shutil.copy(SCRIPT, self.repo / "tools/evidence_specs.py")
        self.write("frontend/e2e/live-specs.txt", "# a comment\n\ne2e/evidence/live-3.spec.ts\n")
        self.write(f"{EVIDENCE}/live-3.spec.ts", "live")
        self.write(f"{EVIDENCE}/new-2.spec.ts", "new")
        self.write(f"{EVIDENCE}/two words.spec.ts", "new")
        self.commit()
        # The picture check reads the same list, so a spec CI cannot run does not pass it.
        listed = evidence_specs.changed_evidence_specs("HEAD^1", "HEAD", self.repo)
        self.assertNotIn(f"{EVIDENCE}/live-3.spec.ts", listed)
        output = self.repo / "specs"
        done = subprocess.run(
            [
                sys.executable,
                str(self.repo / "tools/evidence_specs.py"),
                *("--base", "HEAD^1", "--head", "HEAD", "--output", str(output)),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.stdout, "count=2\n")
        self.assertEqual(
            output.read_text(encoding="utf-8").split("\0"),
            ["e2e/evidence/new-2.spec.ts", "e2e/evidence/two words.spec.ts"],
        )


if __name__ == "__main__":
    unittest.main()
