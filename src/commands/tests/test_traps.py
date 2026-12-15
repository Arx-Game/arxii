"""CmdDisarm's registration (#3011). Its lines are typed in
``integration_tests/test_disarming_a_trap_journeys.py``."""

from __future__ import annotations

from django.test import TestCase


class CmdDisarmCmdsetRegistrationTests(TestCase):
    def test_disarm_command_registered(self) -> None:
        from commands.default_cmdsets import CharacterCmdSet

        cmdset = CharacterCmdSet()
        cmdset.at_cmdset_creation()
        keys = {c.key for c in cmdset.commands}
        self.assertIn("trap disarm", keys)
