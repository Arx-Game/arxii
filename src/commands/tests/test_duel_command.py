"""Unit tests for CmdDuel: the unknown-subverb line (#1492).

Each subverb's player path (challenge, accept, decline, withdraw, risk, with and without a
challenge number) and the bare ``duel`` status listing are typed in
``test_duel_command_journey.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import TestCase

from commands.duels import CmdDuel

_DISPATCH = "commands.command.dispatch_player_action"


def _make_cmd(args: str) -> CmdDuel:
    cmd = CmdDuel()
    cmd.caller = MagicMock()
    cmd.args = args
    cmd.raw_string = f"duel {args}"
    cmd.cmdname = "duel"
    return cmd


class CmdDuelHubTests(TestCase):
    def test_unknown_subverb_dispatches_nothing(self) -> None:
        cmd = _make_cmd("frobnicate")
        with patch(_DISPATCH) as dispatch:
            cmd.func()
        dispatch.assert_not_called()
        cmd.caller.msg.assert_called()
