"""The player-copy review script keeps only the player strings a diff touches and
renders them as the owner's four-column table."""

from itertools import repeat
import subprocess
import time

from player_copy_review import _ensure_commit, added_lines, changed_strings, render
import pytest

DIFF = """\
diff --git a/src/actions/definitions/study.py b/src/actions/definitions/study.py
--- a/src/actions/definitions/study.py
+++ b/src/actions/definitions/study.py
@@ -1,0 +2,2 @@
+STUDY_WHOM_MESSAGE = "Study whom?"
+
@@ -9 +11 @@ def run(actor):
-    return ActionResult(success=False, message="Old line")
+    return ActionResult(success=False, message=f"{actor.name} looks, keeping to the shadows.")
diff --git a/src/world/gm/services.py b/src/world/gm/services.py
--- a/src/world/gm/services.py
+++ b/src/world/gm/services.py
@@ -1,0 +1 @@
+caller.msg("A staff line, ignored")
"""

STUDY = (
    "import x\n"
    'STUDY_WHOM_MESSAGE = "Study whom?"\n'
    "\n"
    "def run(actor):\n"
    '    actor.msg("Untouched line")\n'
    "    if actor:\n"
    "        return ActionResult(success=False, message=STUDY_WHOM_MESSAGE)\n"
    "\n"
    "\n"
    "\n"
    "    return ActionResult(success=False, message="
    'f"{actor.name} looks, keeping to the shadows.")\n'
)


def test_added_lines_follow_hunk_headers():
    assert added_lines(DIFF) == {
        "src/actions/definitions/study.py": {2, 3, 11},
        "src/world/gm/services.py": {1},
    }


def test_only_touched_player_strings_are_kept():
    strings = changed_strings(DIFF, {"src/actions/definitions/study.py": STUDY}.get)
    assert [(s.line, s.text) for s in strings] == [
        (2, "Study whom?"),
        (11, "{actor.name} looks, keeping to the shadows."),
    ]


def test_the_table_has_the_owners_columns_and_blank_answers():
    strings = changed_strings(DIFF, {"src/actions/definitions/study.py": STUDY}.get)
    table = render("PR #1", strings)
    assert "| # | Where and when | Today | Proposed | Your wording |" in table
    assert (
        "| 2 | `src/actions/definitions/study.py:11` `run`: the outcome the actor reads "
        "(ActionResult); fills `{actor.name}` | {actor.name} looks, keeping to the shadows. |  |  |"
    ) in table


CALM = (
    '"""Commands that ask another character."""\n'
    "\n"
    "\n"
    "class _Base(ArxCommand):\n"
    '    """Shared plumbing. A player never reads this."""\n'
    "\n"
    "\n"
    "class CmdCalm(ArxCommand):\n"
    '    """Calm another character, or calm yourself.\n'
    "\n"
    "    To calm yourself, type 'calm' by itself. You roll to lower the deepest\n"
    "    rage or feeling you have.\n"
    "\n"
    "      calm Marek\n"
    '    """\n'
    "\n"
    '    key = "calm"\n'
)
CALM_DIFF = """\
diff --git a/src/commands/consent.py b/src/commands/consent.py
--- a/src/commands/consent.py
+++ b/src/commands/consent.py
@@ -11 +11 @@ class CmdCalm(ArxCommand):
+    To calm yourself, type 'calm' by itself.
diff --git a/src/commands/gm_tools.py b/src/commands/gm_tools.py
--- a/src/commands/gm_tools.py
+++ b/src/commands/gm_tools.py
@@ -11 +11 @@ class CmdCalm(ArxCommand):
+    To calm yourself, type 'calm' by itself.
"""


def test_a_changed_line_of_command_help_lists_the_whole_help():
    """Regression for #5628. The help of a command is player text, and it was not listed."""
    sources = {"src/commands/consent.py": CALM, "src/commands/gm_tools.py": CALM}
    strings = changed_strings(CALM_DIFF, sources.get)
    assert [(s.path, s.line, s.end_line, s.kind, s.text) for s in strings] == [
        (
            "src/commands/consent.py",
            9,
            15,
            "help:calm",
            "Calm another character, or calm yourself.\n\n"
            "To calm yourself, type 'calm' by itself. You roll to lower the deepest "
            "rage or feeling you have.\n\n"
            "  calm Marek",
        )
    ]


def test_command_help_is_a_table_row_that_names_the_command():
    """Regression for #5628. A wrapped paragraph is one paragraph; an example keeps its line."""
    strings = changed_strings(CALM_DIFF, {"src/commands/consent.py": CALM}.get)
    assert (
        '| 1 | `src/commands/consent.py:9` `CmdCalm`: the help a player reads for "calm" '
        "| Calm another character, or calm yourself.<br><br>"
        "To calm yourself, type 'calm' by itself. You roll to lower the deepest "
        "rage or feeling you have.<br><br>  calm Marek |  |  |"
    ) in render("PR #1", strings)


def test_a_docstring_outside_the_commands_folder_is_not_help():
    """Regression for #5628. Only a command class has help a player reads."""
    diff = CALM_DIFF.replace("src/commands/consent.py", "src/world/magic/services/moods.py")
    assert changed_strings(diff, {"src/world/magic/services/moods.py": CALM}.get) == []


def test_no_player_strings_renders_nothing():
    assert render("PR #1", []) == ""


FETCH_ERROR = "fatal: unable to access 'https://github.com/Arx-Game/arxii.git/'"


def _stand_in_for_git(monkeypatch, fetch_results):
    """Replace ``subprocess.run``: the commit is absent, and each fetch takes the next result."""
    fetches = []
    results = iter(fetch_results)

    def run(argv, *, check=False, **_kwargs):
        if argv[:2] == ["git", "cat-file"]:
            return subprocess.CompletedProcess(argv, 1, "", "")
        fetches.append(argv)
        code = next(results)
        error = FETCH_ERROR if code else ""
        if check and code:
            raise subprocess.CalledProcessError(code, argv, "", error)
        return subprocess.CompletedProcess(argv, code, "", error)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    return fetches


def test_a_failed_fetch_is_tried_again(monkeypatch):
    """Regression for #5589. One failed fetch of a PR's head stopped the whole check."""
    fetches = _stand_in_for_git(monkeypatch, [128, 0])
    _ensure_commit("c3c661b5c", "5586")
    assert fetches == [["git", "fetch", "--no-tags", "--depth=1", "origin", "pull/5586/head"]] * 2


def test_a_fetch_that_keeps_failing_says_why(monkeypatch):
    """Regression for #5589. The job log held a traceback and none of git's own words."""
    _stand_in_for_git(monkeypatch, repeat(128))
    with pytest.raises(SystemExit) as stopped:
        _ensure_commit("c3c661b5c", "5586")
    assert FETCH_ERROR in str(stopped.value)
