"""Staff GitHub-issue filing from reports (#1164)."""

from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.player_submissions.factories import BugReportFactory, SystemErrorReportFactory
from world.player_submissions.github_issues import (
    issue_draft_for_bug,
    issue_draft_for_error,
    redact_text,
)

_BUG = "/api/player-submissions/bug-reports"
_ERR = "/api/player-submissions/system-errors"


class RedactionTests(TestCase):
    def test_strips_names_case_insensitively(self) -> None:
        text = "Bob saw it. bob clicked again."
        assert redact_text(text, ["Bob"]) == "[redacted] saw it. [redacted] clicked again."

    def test_ignores_empty_names(self) -> None:
        assert redact_text("unchanged", [""]) == "unchanged"


class DraftTests(TestCase):
    def test_bug_draft_strips_reporter_identity(self) -> None:
        report = BugReportFactory()
        name = report.reporter_persona.name
        username = report.reporter_account.username
        report.description = f"{name} ({username}) hit a softlock in the tavern."
        report.save(update_fields=["description"])

        draft = issue_draft_for_bug(report)

        assert name not in draft.body
        assert username not in draft.body
        assert "softlock in the tavern" in draft.body
        assert f"#{report.pk}" in draft.title
        # The omit-details stub withholds the description entirely.
        assert "softlock" not in draft.stub_body

    def test_error_draft_includes_traceback_but_stub_omits_it(self) -> None:
        report = SystemErrorReportFactory(traceback="Traceback X\n  raise ValueError")

        draft = issue_draft_for_error(report)

        assert "ValueError" in draft.title
        assert "Traceback X" in draft.body
        assert "Traceback X" not in draft.stub_body


class FileIssueActionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="ghstaff", is_staff=True)
        cls.regular = AccountFactory(username="ghregular")

    def _post(self, account, url, body=None):
        client = APIClient()
        client.force_authenticate(user=account)
        payload = body if body is not None else {"title": "T", "body": "B"}
        return client.post(url, payload, format="json")

    def test_staff_files_system_error_issue(self) -> None:
        report = SystemErrorReportFactory()
        with patch(
            "world.player_submissions.github_issues.create_github_issue",
            return_value=(9, "https://gh/9"),
        ):
            response = self._post(self.staff, f"{_ERR}/{report.pk}/file-issue/")
        assert response.status_code == 201
        report.refresh_from_db()
        assert report.github_issue_url == "https://gh/9"

    def test_non_staff_forbidden(self) -> None:
        report = BugReportFactory()
        response = self._post(self.regular, f"{_BUG}/{report.pk}/file-issue/")
        assert response.status_code == 403
