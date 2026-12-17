"""The command-forms linter flags a command with a ``key`` and no ``forms``, and honours its
suppression only when the reason is given."""

from lint_command_forms import check_source


def names(source: str) -> list[str]:
    return [name for _, _, name in check_source(source)]


def test_a_command_with_a_key_and_no_forms_is_flagged():
    source = "class CmdShout(ArxCommand):\n    key = 'shout'\n"
    assert [(line, name) for line, _, name in check_source(source)] == [(1, "CmdShout")]


def test_a_command_with_forms_passes():
    source = (
        "class CmdShout(ArxCommand):\n    key = 'shout'\n    forms = (Form('<text>', Shout),)\n"
    )
    assert check_source(source) == []


def test_an_annotated_key_and_forms_are_read():
    source = (
        "class CmdShout(ArxCommand):\n"
        "    key: str = 'shout'\n"
        "    forms: tuple = (Form('<text>', Shout),)\n"
    )
    assert check_source(source) == []


def test_forms_in_a_base_class_in_the_same_file_pass():
    source = (
        "class _Base(ArxCommand):\n"
        "    forms = (Form('<text>', Shout),)\n"
        "class CmdShout(_Base):\n"
        "    key = 'shout'\n"
    )
    assert check_source(source) == []


def test_forms_in_a_base_class_further_up_the_file_pass():
    source = (
        "class _Root(ArxCommand):\n"
        "    forms = (Form('<text>', Shout),)\n"
        "class _Middle(_Root):\n"
        "    pass\n"
        "class CmdShout(_Middle):\n"
        "    key = 'shout'\n"
    )
    assert check_source(source) == []


def test_a_base_class_from_another_file_does_not_count():
    source = "class CmdShout(SomeoneElsesBase):\n    key = 'shout'\n"
    assert names(source) == ["CmdShout"]


def test_empty_forms_are_flagged():
    source = "class CmdShout(ArxCommand):\n    key = 'shout'\n    forms = ()\n"
    assert names(source) == ["CmdShout"]


def test_a_class_with_no_key_is_not_a_command():
    assert check_source("class _Base(ArxCommand):\n    locks = 'cmd:all()'\n") == []


def test_a_command_set_is_not_a_command():
    source = (
        "class CharacterCmdSet(CmdSet):\n"
        "    key = 'DefaultCharacter'\n"
        "    def at_cmdset_creation(self):\n"
        "        pass\n"
    )
    assert check_source(source) == []


def test_a_suppression_with_a_reason_passes():
    source = (
        "class CmdPrompt(Command):  # noqa: COMMAND_FORMS - an account command, no actor\n"
        "    key = 'prompt'\n"
    )
    assert check_source(source) == []


def test_a_suppression_with_no_reason_is_flagged():
    source = "class CmdPrompt(Command):  # noqa: COMMAND_FORMS\n    key = 'prompt'\n"
    assert names(source) == ["CmdPrompt"]


def test_a_suppression_with_only_a_dash_is_flagged():
    source = "class CmdPrompt(Command):  # noqa: COMMAND_FORMS -\n    key = 'prompt'\n"
    assert names(source) == ["CmdPrompt"]


def test_a_suppression_after_another_comment_passes():
    source = (
        "class CmdSheet(Command):  # ty: ignore[invalid-base] # noqa: COMMAND_FORMS - no actor\n"
        "    key = 'sheet'\n"
    )
    assert check_source(source) == []


def test_a_suppression_on_a_wrapped_class_line_passes():
    source = (
        "class CmdSheet(\n    Command,\n):  # noqa: COMMAND_FORMS - no actor\n    key = 'sheet'\n"
    )
    assert check_source(source) == []


def test_a_suppression_for_another_rule_does_not_count():
    source = "class CmdSheet(Command):  # noqa: PERSON_LOOKUP - reason\n    key = 'sheet'\n"
    assert names(source) == ["CmdSheet"]


def test_a_suppression_inside_the_body_does_not_count():
    source = "class CmdSheet(Command):\n    key = 'sheet'  # noqa: COMMAND_FORMS - reason\n"
    assert names(source) == ["CmdSheet"]
