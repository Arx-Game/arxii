"""Tests for CmdDisarm — telnet face of DisarmTrapAction (#3011)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase

from actions.definitions.traps import DisarmTrapAction
from actions.types import ActionResult
from commands.tests.message_capture import message_text
from commands.traps import CmdDisarm
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.room_features.factories import TrapFactory


def _make_cmd(caller, args: str) -> CmdDisarm:
    cmd = CmdDisarm()
    cmd.caller = caller
    cmd.args = args
    cmd.raw_string = f"trap disarm {args}".strip()
    return cmd


class CmdDisarmTests(TestCase):
    def setUp(self) -> None:
        self.room = ObjectDBFactory(
            db_key="CmdDisarmRoom", db_typeclass_path="typeclasses.rooms.Room"
        )
        self.caller = CharacterFactory(db_key="CmdDisarmBob", location=self.room)
        self.sheet = CharacterSheetFactory(character=self.caller)

        self.messages: list[str] = []
        self.caller.msg = lambda *a, **kw: self.messages.append(  # noqa: ARG005
            message_text(a[0]) if a else ""
        )

    def _run(self, args: str) -> None:
        cmd = _make_cmd(self.caller, args)
        cmd.func()

    def test_disarm_hands_the_found_trap_to_the_action(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Obvious Snare", is_hidden=False)

        with patch.object(
            CmdDisarm.action.__class__,
            "run",
            return_value=ActionResult(success=True, message="You disarm Obvious Snare."),
        ) as mocked:
            self._run("Obvious Snare")

        mocked.assert_called_once()
        assert mocked.call_args.kwargs["trap"] == trap
        assert self.messages == ["You disarm Obvious Snare."]

    def test_disarm_with_no_name_is_refused_and_dispatches_nothing(self) -> None:
        with patch.object(CmdDisarm.action.__class__, "run") as mocked:
            self._run("")

        mocked.assert_not_called()
        assert self.messages


class DisarmTrapInputTests(TestCase):
    """The trap input finds a trap by name or number among those the actor can see."""

    def setUp(self) -> None:
        self.room = ObjectDBFactory(
            db_key="DisarmInputRoom", db_typeclass_path="typeclasses.rooms.Room"
        )
        self.caller = CharacterFactory(db_key="DisarmInputBob", location=self.room)
        self.sheet = CharacterSheetFactory(character=self.caller)

    def _bound(self, **kwargs) -> dict[str, object]:
        seen: dict[str, object] = {}

        def capture(_self, _actor, _context=None, **kw):
            seen.update(kw)
            return ActionResult(success=True, message="ok")

        with patch.object(DisarmTrapAction, "execute", capture):
            result = DisarmTrapAction().run(self.caller, **kwargs)
        seen["_result"] = result
        return seen

    def test_a_visible_trap_is_found_by_name_in_any_case(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Obvious Snare", is_hidden=False)
        assert self._bound(trap="obvious snare")["trap"] == trap

    def test_a_visible_trap_is_found_by_the_web_id(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Obvious Snare", is_hidden=False)
        assert self._bound(trap_id=trap.pk)["trap"] == trap

    def test_an_unknown_name_is_refused_in_the_shared_line(self) -> None:
        result = self._bound(trap="Nonexistent Trap")["_result"]
        assert result.success is False
        assert result.message == "'Nonexistent Trap' not found."

    def test_a_hidden_trap_this_caller_has_not_detected_cannot_be_named(self) -> None:
        """The visibility rule mirrors ``RoomTrapViewSet``'s leak table."""
        TrapFactory(room_profile__objectdb=self.room, name="Hidden Pit", is_hidden=True)
        result = self._bound(trap="Hidden Pit")["_result"]
        assert result.success is False
        assert result.message == "'Hidden Pit' not found."

    def test_a_hidden_trap_can_be_named_once_this_caller_detected_it(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Hidden Pit", is_hidden=True)
        trap.detected_by.add(self.sheet)
        assert self._bound(trap="Hidden Pit")["trap"] == trap


class CmdDisarmCmdsetRegistrationTests(TestCase):
    def test_disarm_command_registered(self) -> None:
        from commands.default_cmdsets import CharacterCmdSet

        cmdset = CharacterCmdSet()
        cmdset.at_cmdset_creation()
        keys = {c.key for c in cmdset.commands}
        self.assertIn("trap disarm", keys)
