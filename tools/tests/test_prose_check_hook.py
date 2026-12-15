"""The advisory hook that points out hard-to-read sentences in an issue or PR.

Each test pipes a PreToolUse payload into the installed copy of the hook, the way
Claude Code runs it, and reads the advice back from stdout. The sample sentences
are the owner's own examples from PR #5332 (2026-11-28) and the rewrites the
owner gave for them.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from hooks.install import run
import pytest

BAD_TITLE = (
    "Character creation: Review's age link opens Appearance, no family heading over "
    "nothing, the careers allowance said once, and the stage list in plain words"
)
BAD_BODY = (
    "Review's Age and Birthday rows open Appearance, where both are asked. "
    "They opened Heritage, which has no field for either."
)
GOOD_BODY = (
    "Previously, Review's Age and Birthday rows opened heritage, which didn't contain "
    "age or birthday fields. Now it opens appearance, which contains their fields."
)


@pytest.fixture
def installed(tmp_path: Path) -> str:
    run(tmp_path)
    settings = json.loads((tmp_path / "settings.json").read_text())
    [group] = [g for g in settings["hooks"]["PreToolUse"] if g["matcher"] == "Bash"]
    return group["hooks"][0]["command"]


def advise(command: str, gh_command: str) -> str:
    stdin = {"tool_name": "Bash", "tool_input": {"command": gh_command}}
    result = subprocess.run(
        ["sh", "-c", command], input=json.dumps(stdin), capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    if not result.stdout:
        return ""
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


def test_a_title_listing_four_changes_is_pointed_out(installed):
    text = advise(installed, f'gh issue create --title "{BAD_TITLE}" --body "Fine."')
    assert "lists 4 things" in text


def test_a_clause_that_points_back_with_both_or_either_is_pointed_out(installed, tmp_path):
    body = tmp_path / "body.md"
    body.write_text(BAD_BODY)
    text = advise(installed, f"gh pr edit 12 --body-file {body}")
    assert "where both are asked" in text
    assert "which has no field for either" in text


def test_the_owners_rewrite_and_a_plain_title_pass_silently(installed):
    command = f'gh issue create --title "Character creation fixes and cleanup" --body "{GOOD_BODY}"'
    assert advise(installed, command) == ""


def test_commands_that_post_nothing_are_ignored(installed):
    assert advise(installed, f'gh issue view 5 && echo "{BAD_BODY}"') == ""
    assert advise(installed, "gh issue create --title 'unterminated") == ""


def test_code_blocks_are_skipped_and_prose_under_a_heading_is_read(installed, tmp_path):
    body = tmp_path / "body.md"
    body.write_text(
        "## Summary\n"
        "Review's Age and Birthday rows open Appearance, where both are asked.\n"
        "\n"
        "```\n"
        "first = 1\n"
        "\n"
        "They opened Heritage, which has no field for either.\n"
        "```\n"
    )
    text = advise(installed, f"gh issue create --title T --body-file {body}")
    assert "where both are asked" in text
    assert "which has no field for either" not in text


def test_a_comma_and_preposition_phrase_is_pointed_out(installed):
    command = (
        "gh pr create --title T --body \"The skill has two new rules, with the owner's "
        "examples. The skill has two new rules that use the owner's examples.\""
    )
    text = advise(installed, command)
    assert "', with ...'" in text
    assert "rules that use" not in text
    text = advise(installed, 'gh issue comment 5 --body "It says it once, in the prompt."')
    assert "', in ...'" in text
    assert advise(installed, 'gh issue comment 5 --body "Some, for example, are fine."') == ""


def test_shell_punctuation_after_the_body_is_not_read_as_prose(installed):
    text = advise(installed, f'gh pr edit 9 --body "{BAD_BODY}"; echo "exit $?"')
    assert "either." in text
    assert "semicolon" not in text


def test_a_clause_hung_on_a_comma_by_a_participle_is_pointed_out(installed):
    """Regression for the title of #4458, which the owner called AI-written (2026-12-02)."""
    title = "Thread perks: one catalog, bought with points a thread earns"
    text = advise(installed, f'gh issue edit 4458 --title "{title}"')
    assert "', bought with ...'" in text
    plain = "Thread perks replace the three older perk systems"
    assert advise(installed, f'gh issue edit 4458 --title "{plain}"') == ""
    body = "The spec lists twelve calls, made by the implementer. The implementer made them."
    text = advise(installed, f'gh issue comment 4458 --body "{body}"')
    assert "', made by ...'" in text
    assert "The implementer made them" not in text
    series = "She renamed the perk, moved it to another thread and gave it up."
    assert advise(installed, f'gh issue comment 4458 --body "{series}"') == ""
    address = "Every thread earns three points and they are yours to spend."
    assert "'yours to spend'" in advise(installed, f'gh issue comment 4458 --body "{address}"')


def test_a_short_sentence_that_ends_on_a_bare_verb_is_pointed_out(installed):
    """The owner called verb-final slogans the most distinctive tell of Claude's writing.

    Their examples (2026-12-15) were "Yours to hold.", "Yours to write." and
    "Mistakes cost.".
    """
    for slogan in ("Ours to write.", "Mistakes cost.", "**Order matters.**"):
        body = f"The scene ends. {slogan} That is the point."
        assert "ends on a bare verb" in advise(installed, f'gh issue comment 1 --body "{body}"')
    plain = "It works. The build failed. Nobody noticed. The docs are up to date."
    assert advise(installed, f'gh issue comment 1 --body "{plain}"') == ""
