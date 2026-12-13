"""The player-copy review script keeps only the player strings a diff touches and
renders them as the owner's four-column table."""

from player_copy_review import added_lines, changed_strings, render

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


def test_no_player_strings_renders_nothing():
    assert render("PR #1", []) == ""
