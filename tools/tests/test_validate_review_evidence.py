"""Tests for the PR body checks: the closing issue and the screenshot of a screen change."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest
from unittest import mock

_VALIDATOR_SPEC = importlib.util.spec_from_file_location(
    "validate_review_evidence", Path(__file__).resolve().parents[1] / "validate_review_evidence.py"
)
if _VALIDATOR_SPEC is None or _VALIDATOR_SPEC.loader is None:
    raise SystemExit
_VALIDATOR = importlib.util.module_from_spec(_VALIDATOR_SPEC)
_VALIDATOR_SPEC.loader.exec_module(_VALIDATOR)


class ClosingIssueTests(unittest.TestCase):
    def test_unlinked_pr_has_no_opt_in_issue(self) -> None:
        self.assertIsNone(_VALIDATOR.linked_issue_number("Dependabot update\n"))

    def test_linked_issue_number_ignores_unrelated_issue_mentions(self) -> None:
        body = "See #3748 for context.\n\nRefs #3750.\n"
        self.assertEqual(_VALIDATOR.linked_issue_number(body), "3750")

    def test_closing_issue_number_ignores_reference_only(self) -> None:
        self.assertIsNone(_VALIDATOR.closing_issue_number("Refs #3750\n"))
        self.assertEqual(_VALIDATOR.closing_issue_number("Closes #3750\n"), "3750")

    def test_closing_issue_number_found_anywhere_in_the_body(self) -> None:
        """#3938: the line need not be the first thing in the body."""
        body = "Summary\n\nCloses #3750\n"
        self.assertEqual(_VALIDATOR.closing_issue_number(body), "3750")

    def test_closing_issue_number_ignores_mid_line_occurrence(self) -> None:
        """It must still be its own line, not merely present somewhere in one."""
        body = "See Closes #3750 in the summary above.\n"
        self.assertIsNone(_VALIDATOR.closing_issue_number(body))

    def test_dependabot_accounts_are_exempt_from_closing_issue_requirement(self) -> None:
        self.assertTrue(_VALIDATOR.is_dependabot_login("dependabot[bot]"))
        self.assertTrue(_VALIDATOR.is_dependabot_login("dependabot-preview[bot]"))
        self.assertFalse(_VALIDATOR.is_dependabot_login("release-bot[bot]"))
        self.assertFalse(_VALIDATOR.is_dependabot_login(None))


REPO = "Arx-Game/arxii"
SCREEN = ["frontend/src/roster/CharacterSheet.tsx", "src/world/roster/views.py"]
SONAR_BADGE = (
    "![Quality Gate passed](https://sonarcloud.io/api/project_badges/quality_gate?project=arxii)"
)


class FrontendScreenshotTests(unittest.TestCase):
    """Regression for #5310: a PR that changed screen code reached main with no picture."""

    def test_screen_change_without_a_screenshot_is_refused(self) -> None:
        """Regression for #5310. A bot's badge image is not a screenshot of the change."""
        errors = _VALIDATOR.frontend_screenshot_errors(
            f"Closes #1\n{SONAR_BADGE}\n", SCREEN, REPO, []
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("frontend/e2e/evidence/", errors[0])
        self.assertIn("No visual change:", errors[0])

    def test_an_evidence_spec_in_the_diff_needs_no_image_in_the_body(self) -> None:
        """#5745: CI takes the pictures of the specs that the PR adds or changes."""
        specs = ["frontend/e2e/evidence/sheet-1.spec.ts"]
        self.assertEqual(
            _VALIDATOR.frontend_screenshot_errors("Closes #1\n", SCREEN, REPO, specs), []
        )

    def test_an_image_dropped_into_the_body_still_passes(self) -> None:
        """#5745: a person can still show the screen by hand, if the image loads."""
        body = "Closes #1\n![sheet](https://github.com/user-attachments/assets/abc)\n"
        with mock.patch.object(_VALIDATOR, "unreachable_images", return_value=[]) as check:
            self.assertEqual(_VALIDATOR.frontend_screenshot_errors(body, SCREEN, REPO, []), [])
        check.assert_called_once_with(["https://github.com/user-attachments/assets/abc"])

    def test_stated_reason_or_test_only_change_needs_no_screenshot(self) -> None:
        """Regression for #5310. Test files and a stated reason are not screen changes."""
        body = "Closes #1\nNo visual change: renames a prop; the page renders the same.\n"
        self.assertEqual(_VALIDATOR.frontend_screenshot_errors(body, SCREEN, REPO, []), [])
        tests_only = ["frontend/src/roster/__tests__/Sheet.test.tsx", "frontend/src/test/x.tsx"]
        self.assertEqual(
            _VALIDATOR.frontend_screenshot_errors("Closes #1\n", tests_only, REPO, []), []
        )

    def test_placeholder_reason_does_not_count(self) -> None:
        """Regression for #5310. `No visual change: <reason>` copied verbatim is no reason."""
        body = "Closes #1\nNo visual change: <reason>\n"
        self.assertEqual(len(_VALIDATOR.frontend_screenshot_errors(body, SCREEN, REPO, [])), 1)

    def test_only_images_this_repository_hosts_count(self) -> None:
        """Regression for #5310. Raw links into another repository are not this PR's evidence."""
        own = f"![sheet](https://raw.githubusercontent.com/{REPO}/{'a' * 40}/01-sheet.png)"
        other = f"![x](https://raw.githubusercontent.com/someone/else/{'a' * 40}/x.png)"
        attached = '<img src="https://github.com/user-attachments/assets/abc" width="400">'
        found = _VALIDATOR.hosted_image_urls(f"{own}\n{other}\n{attached}\n{SONAR_BADGE}", REPO)
        self.assertEqual(
            found,
            [
                f"https://raw.githubusercontent.com/{REPO}/{'a' * 40}/01-sheet.png",
                "https://github.com/user-attachments/assets/abc",
            ],
        )


class NoIssueTests(unittest.TestCase):
    def test_chore_pr_states_why_it_closes_no_issue(self) -> None:
        """Regression for #5310. Chore and dependency PRs failed the closes-an-issue rule."""
        body = "Bumps four dev dependencies.\n\nNo issue: routine dependency update.\n"
        self.assertEqual(_VALIDATOR.no_issue_reason(body), "routine dependency update.")
        self.assertIsNone(_VALIDATOR.no_issue_reason("Bumps things.\nNo issue: TBD\n"))
        self.assertIsNone(_VALIDATOR.no_issue_reason("Bumps things, no issue: none.\n"))


if __name__ == "__main__":
    unittest.main()
