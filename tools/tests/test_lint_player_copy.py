"""The player-copy lint flags commas in short lines, service-desk phrases and
trailing participles in player text, and leaves staff paths, slots and
reasoned suppressions alone."""

from lint_player_copy import check_source


def rules(source: str, path: str) -> list[tuple[int, str]]:
    return [(hit.string.line, hit.rule) for hit in check_source(source, path)]


PY = "src/commands/example.py"
TSX = "frontend/src/example/Panel.tsx"


def test_a_comma_in_a_short_msg_line_is_flagged():
    source = 'def func(caller):\n    caller.msg("Your cast\'s own resonance, whole")\n'
    assert rules(source, PY) == [(2, "COMMA_IN_SHORT_LINE")]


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
