"""A line from a client reaches its command with its id and nothing else (#5699)."""

from __future__ import annotations

from types import SimpleNamespace

from django.test import TestCase, tag
from evennia.commands.cmdset import CmdSet
from evennia.commands.command import Command
from evennia.server.sessionhandler import _INPUT_FUNCS

from evennia_extensions.factories import AccountFactory
from server.conf.serversession import ServerSession


class _FieldProbe(Command):
    """Keeps the fields the handler put on the command that ran."""

    key = "fieldprobe"
    locks = "cmd:all()"
    ran: list[dict[str, object]] = []

    def func(self) -> None:
        self.ran.append(dict(self.__dict__))


class _FieldProbeCmdSet(CmdSet):
    key = "field_probe"

    def at_cmdset_creation(self) -> None:
        self.add(_FieldProbe())


@tag("regression")
class FieldsOnATypedLineTests(TestCase):
    def setUp(self) -> None:
        _FieldProbe.ran.clear()
        self.session = ServerSession()
        handler = SimpleNamespace(data_out=lambda *_args, **_kwargs: None)
        self.session.init_session("websocket", "127.0.0.1", handler)
        self.session.account = AccountFactory()
        self.session.logged_in = True
        self.session.cmdset.add(_FieldProbeCmdSet)

    def test_a_command_gets_the_line_and_its_id(self) -> None:
        """Regression for #5699."""
        _INPUT_FUNCS["text"](self.session, "fieldprobe here", cmdid=7, staff_note="x", args="y")
        self.assertEqual(len(_FieldProbe.ran), 1)
        self.assertEqual(_FieldProbe.ran[0]["cmdid"], 7)
        self.assertEqual(_FieldProbe.ran[0]["args"], " here")
        self.assertNotIn("staff_note", _FieldProbe.ran[0])

    def test_the_input_for_chat_bots_runs_nothing_for_a_player(self) -> None:
        """Regression for #5699. Evennia keeps a second way in for its chat bots."""
        _INPUT_FUNCS["bot_data_in"](self.session, "x", raw_string="fieldprobe", staff_note="x")
        self.assertEqual(_FieldProbe.ran, [])
