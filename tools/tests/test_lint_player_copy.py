"""The player-copy lint flags commas in short lines, service-desk phrases and
trailing participles in player text, flags "nobody <verb>" clauses in player
text, and leaves staff paths, slots and reasoned suppressions alone."""

from lint_player_copy import check_source


def rules(source: str, path: str) -> list[tuple[int, str]]:
    return [(hit.string.line, hit.rule) for hit in check_source(source, path)]


PY = "src/commands/example.py"
TSX = "frontend/src/example/Panel.tsx"


def test_a_comma_in_a_short_msg_line_is_flagged():
    source = 'def func(caller):\n    caller.msg("Your cast\'s own resonance, whole")\n'
    assert rules(source, PY) == [(2, "COMMA_IN_SHORT_LINE")]


def test_command_help_is_not_read_by_the_short_line_rules():
    """Regression for #5628. Help is prose, and the owner approved this opening line."""
    source = (
        "class CmdCalm(ArxCommand):\n"
        '    """Calm another character, or calm yourself."""\n'
        "\n"
        '    key = "calm"\n'
    )
    assert rules(source, PY) == []


def test_a_comma_in_a_long_line_is_not_flagged():
    source = (
        'caller.msg("The warding stone hums under your hand and the door stays shut, '
        'whatever you try next with it.")\n'
    )
    assert rules(source, PY) == []


def test_a_comma_inside_a_slot_or_number_is_not_flagged():
    source = (
        'caller.msg(f"Friends: {\', \'.join(names)}")\ncaller.msg("The vault holds 1,000 marks.")\n'
    )
    assert rules(source, PY) == []


def test_a_comma_in_a_jsx_label_is_flagged():
    source = '<Field label="Note, optional" />\n<p>Made for (optional, permanent)</p>\n'
    assert rules(source, TSX) == [(1, "COMMA_IN_SHORT_LINE"), (2, "COMMA_IN_SHORT_LINE")]


def test_service_desk_phrases_are_flagged():
    source = (
        "<p>The surge is past the safe margin. Confirm to call it up anyway.</p>\n"
        'toast.error("Are you sure you want to burn it all?");\n'
    )
    assert rules(source, TSX) == [(1, "SERVICE_DESK"), (2, "SERVICE_DESK")]


def test_a_trailing_participle_clause_is_flagged():
    source = 'caller.msg("You slip through the door and into the hall, keeping to the shadows.")\n'
    assert rules(source, PY) == [(1, "TRAILING_PARTICIPLE")]


def test_a_trailing_passive_by_clause_is_flagged():
    source = 'caller.msg("The well of power runs deep beneath the city, guarded by old vows.")\n'
    assert rules(source, PY) == [(1, "TRAILING_PARTICIPLE")]


def test_an_introductory_clause_before_a_gerund_subject_is_not_flagged():
    source = (
        "<p>When this is on, signing in on the web asks for a code from the app on "
        "your phone after the password.</p>\n"
        "<p>The hall is quiet tonight and the crowd has thinned, nothing to see here.</p>\n"
    )
    assert rules(source, TSX) == []


def test_staff_and_admin_paths_are_out_of_scope():
    source = 'caller.msg("Done, saved")\n'
    assert rules(source, "src/world/gm/services.py") == []
    assert rules(source, "src/commands/gm_ops.py") == []
    assert rules("<p>Done, saved</p>\n", "frontend/src/staff/Queue.tsx") == []
    assert rules("<p>Done, saved</p>\n", "frontend/src/stories/pages/GMQueuePage.tsx") == []


def test_code_values_and_comments_are_not_player_text():
    source = 'caller.msg("pose", type="say")\n# caller.msg(\'Yes, no\')\n'
    assert rules(source, PY) == []
    assert rules("// <p>Yes, no</p>\nconst x = 1;\n", TSX) == []


def test_a_suppression_with_a_reason_passes():
    source = (
        "# noqa: PLAYER_COPY - the owner wrote this line on the #5373 demo\n"
        'caller.msg("Steady, now")\n'
        "<p>\n"
        "  {/* noqa: PLAYER_COPY - his own wording */}\n"
        "  Steady, now\n"
        "</p>\n"
    )
    assert rules(source.split("<p>")[0], PY) == []
    assert rules("<p>" + source.split("<p>")[1], TSX) == []


def test_a_suppression_without_a_reason_is_still_a_hit():
    source = 'caller.msg("Steady, now")  # noqa: PLAYER_COPY\n'
    hits = list(check_source(source, PY))
    assert [(h.rule, h.detail) for h in hits] == [
        ("COMMA_IN_SHORT_LINE", "(the noqa: PLAYER_COPY here gives no reason)")
    ]


def test_user_message_refusals_are_checked():
    source = (
        "class Refused(Exception):\n"
        '    user_message = "Not here, not now."\n'
        'raise VoyageError(user_message="No ship, no voyage.")\n'
    )
    assert rules(source, "src/world/travel/services.py") == [
        (2, "COMMA_IN_SHORT_LINE"),
        (3, "COMMA_IN_SHORT_LINE"),
    ]


def test_a_label_in_an_option_row_is_checked():
    source = "const ROWS = [\n  { purpose: 'mood', label: 'Mood, today' },\n];\n"
    assert rules(source, TSX) == [(2, "COMMA_IN_SHORT_LINE")]


def test_a_nobody_clause_with_a_verb_is_flagged():
    source = (
        "<p>Use this only for danger nobody wrote down ahead.</p>\n"
        "<p>This is a row no one reads.</p>\n"
        "<p>Nobody is told.</p>\n"
        "<p>Nobody can open it.</p>\n"
        "<p>Nobody else ever saw it.</p>\n"
        "<p>Nobody always wins.</p>\n"
        "<p>No one need know.</p>\n"
    )
    assert rules(source, TSX) == [(n, "NOBODY_CLAUSE") for n in range(1, 8)]


def test_a_nobody_clause_in_python_game_output_is_flagged():
    source = 'caller.msg("A tale nobody remembers.")\n'
    assert rules(source, PY) == [(1, "NOBODY_CLAUSE")]


def test_an_empty_state_about_the_world_is_not_a_nobody_clause():
    source = (
        "<p>No one has honored this deed yet.</p>\n"
        "<p>No one has presented a look yet.</p>\n"
        "<p>No one is out in public spaces.</p>\n"
        "<p>Nobody nominated yet this week.</p>\n"
    )
    assert rules(source, TSX) == []


def test_a_passive_or_an_action_after_is_stays_a_nobody_clause():
    source = (
        "<p>No one is told.</p>\n"
        "<p>No one has seen it.</p>\n"
        "<p>No one is hunting you.</p>\n"
        "<p>No one has honored this deed.</p>\n"
    )
    assert rules(source, TSX) == [(n, "NOBODY_CLAUSE") for n in range(1, 5)]


def test_a_presence_fact_is_not_a_nobody_clause():
    source = (
        "<p>Nobody else here.</p>\n"
        "<p>Nobody here.</p>\n"
        "<p>No one is home.</p>\n"
        "<p>Nobody is here yet.</p>\n"
        "<p>Nobody's turn.</p>\n"
        "<p>No one-time offers.</p>\n"
        "<p>Pick nobody.</p>\n"
    )
    assert rules(source, TSX) == []


def test_staff_gm_and_test_paths_are_not_read_for_nobody_clauses():
    source = "<p>Nobody reads this row.</p>\n"
    assert rules(source, "frontend/src/staff/Queue.tsx") == []
    assert rules(source, "frontend/src/gm/Queue.tsx") == []
    assert rules('caller.msg("Nobody knows")\n', "src/commands/gm_ops.py") == []
    assert rules(source, "frontend/src/stories/AdminPanel.tsx") == []
    assert rules('caller.msg("Nobody knows")\n', "src/world/staff_inbox/services.py") == []
    assert rules(source, "frontend/src/stories/__tests__/Panel.test.tsx") == []


def test_a_nobody_clause_can_be_suppressed_with_a_reason():
    source = '# noqa: PLAYER_COPY - the owner wrote this line\ncaller.msg("Nobody knows")\n'
    assert rules(source, PY) == []
