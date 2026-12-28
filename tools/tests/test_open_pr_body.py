"""open-pr.sh builds the PR body from the template and refuses an incomplete one.

A PR needs no review report to open (#5484): the evidence challenge asks for proof on
the PR itself, so the body carries a Verification section and no report line.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
OPEN_PR = ROOT / "tools/skills/issue-to-merged-pr/scripts/open-pr.sh"
ISSUE = "1234"

# Stand-ins for the external commands open-pr.sh calls before its dry-run exit,
# so the body is built exactly as a real run builds it, with no network.
_GH_STUB = """#!/usr/bin/env bash
case "$*" in
  *"issue view"*body*)
    if [[ "${STUB_NO_APPROVAL:-0}" == "1" ]]; then
      LABELS=$'status:implementing'
      BODY=$'## Discovery assessment\n'
      BODY+=$'- Outcome: bounded change.\n'
      BODY+=$'- Success signal: the check passes.\n'
      BODY+=$'- Stakeholder provenance: roles recorded.\n'
      BODY+=$'- Impact: low and reversible.\n'
      BODY+=$'- Lane rationale: existing pattern.\n'
      BODY+=$'- Users: players.\n- Non-goals: unrelated work.\n'
      BODY+=$'- Outcome-changing assumptions: none.\n- Options: one.\n'
      BODY+=$'- Scenarios: one.\n'
      BODY+='<!-- discovery:lane=standard;state=complete -->\n'
      BODY+='<!-- spec:start -->\n### Goal\nExample.\n<!-- spec:end -->'
    else
      LABELS=$'status:implementing\nspec:approved'
      BODY=$'## Discovery assessment\n'
      BODY+=$'- Outcome: bounded change.\n'
      BODY+=$'- Success signal: the check passes.\n'
      BODY+=$'- Stakeholder provenance: roles recorded.\n'
      BODY+=$'- Impact: low and reversible.\n'
      BODY+=$'- Lane rationale: existing pattern.\n'
      BODY+=$'- Users: issue authors.\n- Non-goals: unrelated workflow platform.\n'
      BODY+=$'- Outcome-changing assumptions: issue body is source of truth.\n'
      BODY+=$'- Options: orchestration-first.\n'
      BODY+=$'- Scenarios: clear, ambiguous, and visual work.\n'
      BODY+='<!-- discovery:lane=standard;state=complete -->\n'
      BODY+='<!-- spec:start -->\n### Goal\nExample.\n<!-- spec:end -->'
    fi
    jq -n --arg labels "$LABELS" --arg body "$BODY" \
      '{labels: ($labels | split("\n") | map({name: .})), body: $body}'
    ;;
  *"issue view"*labels*)
    if [[ "${STUB_NO_APPROVAL:-0}" == "1" ]]; then
      echo '{"labels":[{"name":"status:implementing"}]}'
    else
      echo '{"labels":[{"name":"status:implementing"},{"name":"spec:approved"}]}'
    fi
    ;;
  *"issue view"*title*) echo "Stub issue title" ;;
  *"issue view"*assignees*) echo "stub-user" ;;
  "api user"*) echo "stub-user" ;;
  "repo view"*) echo "Arx-Game/arxii" ;;
  "pr create"*) echo "$*" >&2; echo "https://github.com/Arx-Game/arxii/pull/1" ;;
  "pr view"*) echo "1" ;;
  *) echo "unexpected gh call: $*" >&2; exit 1 ;;
esac
"""
_STUBS = {
    "gh": _GH_STUB,
    # A diff of STUB_FILES files with 100 changed lines each; a hash for anything else.
    "git": "#!/usr/bin/env bash\n"
    '[[ "$1" == diff ]] || { echo "' + "a" * 40 + '"; exit 0; }\n'
    'for ((i = 0; i < ${STUB_FILES:-1}; i++)); do printf "60\\t40\\tf%s\\n" "$i"; done\n',
    "uv": "#!/usr/bin/env bash\nexit 0\n",
}


_VERIFICATION = (
    "I opened the settings page as a player and saved a new display name; "
    "the page reloaded with the new name. Screenshot: <link>."
)


def _run_dry_run(
    extra_env: dict[str, str] | None = None, *, dry_run: bool = True
) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as directory:
        for name, script in _STUBS.items():
            stub = Path(directory) / name
            stub.write_text(script, encoding="utf-8")
            stub.chmod(0o755)
        env = {key: value for key, value in os.environ.items() if not key.startswith("PR_")}
        env.update(
            {
                "PR_DISCOVERY_LANE": "standard: stakeholder-approved packet",
                "PR_BRAINSTORM_DEMO": "decision: no visual demo; product brief recorded",
                "PR_QUALITY_REVIEW": "selected: contract; skipped: visual; disposition: pass",
                "PR_VERIFICATION": _VERIFICATION,
            }
        )
        env.update(extra_env or {})
        env["PATH"] = f"{directory}{os.pathsep}{env['PATH']}"
        flags = ["--dry-run"] if dry_run else []
        return subprocess.run(
            ["bash", str(OPEN_PR), *flags, "some-branch", ISSUE],
            capture_output=True,
            text=True,
            env=env,
            cwd=ROOT,
            check=False,
        )


def _dry_run_body(extra_env: dict[str, str] | None = None) -> str:
    result = _run_dry_run(extra_env)
    if result.returncode != 0:
        message = f"open-pr.sh --dry-run failed:\n{result.stderr}"
        raise AssertionError(message)
    _, _, body = result.stdout.partition("  body:\n")
    return "\n".join(line.removeprefix("    ") for line in body.splitlines())


class OpenPrBodyTests(unittest.TestCase):
    def test_body_has_no_review_report(self) -> None:
        """No report line, evidence section or marker: the challenge reads the PR itself."""
        body = _dry_run_body()
        self.assertTrue(body.startswith("Closes #1234\n"))
        self.assertNotIn("- Report:", body)
        self.assertNotIn("Review evidence", body)
        self.assertNotIn("review-evidence-required", body)
        self.assertNotIn("{{", body)

    def test_approval_label_evidence_is_neutral(self) -> None:
        body = _dry_run_body()
        self.assertIn("spec-approved-label-present", body)
        self.assertNotIn("member-approved", body)

    def test_open_pr_rejects_unapproved_standard_issue(self) -> None:
        result = _run_dry_run({"STUB_NO_APPROVAL": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(
            "requires spec:approved" in result.stderr
            or "complete lightweight marker" in result.stderr
        )

    def test_open_pr_requires_quality_review_disposition(self) -> None:
        result = _run_dry_run({"PR_QUALITY_REVIEW": "not recorded"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PR_QUALITY_REVIEW", result.stderr)

    def test_a_large_change_opens_only_with_a_reason(self) -> None:
        """Above 50 files or 10,000 lines the scope is cut first (#5804)."""
        self.assertNotIn("**Size:**", _dry_run_body({"STUB_FILES": "50"}))

        refused = _run_dry_run({"STUB_FILES": "51"})
        self.assertEqual(refused.returncode, 1)
        self.assertIn("changes 51 files and 5100 lines", refused.stderr)
        self.assertIn("Take out scope first", refused.stderr)

        reason = "A regenerated migration chain lands at once."
        body = _dry_run_body({"STUB_FILES": "101", "PR_SIZE_REASON": reason})
        self.assertIn(f"101 files and 10100 changed lines, over the limit. {reason}", body)

    def test_keep_open_override_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for name, script in _STUBS.items():
                stub = Path(directory) / name
                stub.write_text(script, encoding="utf-8")
                stub.chmod(0o755)
            env = {key: value for key, value in os.environ.items() if not key.startswith("PR_")}
            env.update(
                {
                    "PR_KEEP_OPEN": "1",
                    "PR_DISCOVERY_LANE": "standard: stakeholder-approved packet",
                    "PR_BRAINSTORM_DEMO": "decision: no visual demo; product brief recorded",
                    "PR_QUALITY_REVIEW": "selected: contract; skipped: visual; disposition: pass",
                    "PR_VERIFICATION": _VERIFICATION,
                }
            )
            env["PATH"] = f"{directory}{os.pathsep}{env['PATH']}"
            result = subprocess.run(
                ["bash", str(OPEN_PR), "--dry-run", "some-branch", ISSUE],
                capture_output=True,
                text=True,
                env=env,
                cwd=ROOT,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PR_KEEP_OPEN is no longer supported", result.stderr)

    def test_a_pr_opens_as_a_draft_only_when_asked(self) -> None:
        """The gh stub writes the arguments of `gh pr create` to stderr."""
        for value, expected in (("", False), ("0", False), ("1", True)):
            with self.subTest(value=value):
                result = _run_dry_run({"PR_DRAFT": value}, dry_run=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("pr create", result.stderr)
                self.assertEqual("--draft" in result.stderr.split(), expected)

    def test_open_pr_requires_a_verification_report(self) -> None:
        for missing in ("", "   ", "not recorded"):
            with self.subTest(verification=missing):
                result = _run_dry_run({"PR_VERIFICATION": missing})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("PR_VERIFICATION", result.stderr)

    def test_a_real_report_may_say_not_recorded(self) -> None:
        report = "BLOCKED: the browser pass was not recorded; the machine has 6 GB."
        body = _dry_run_body({"PR_VERIFICATION": report})
        self.assertIn(report, body)

    def test_verification_report_lands_in_its_own_section(self) -> None:
        body = _dry_run_body()
        _, _, after_heading = body.partition("## Verification\n\n")
        self.assertTrue(after_heading.startswith(_VERIFICATION), body)


if __name__ == "__main__":
    unittest.main()
