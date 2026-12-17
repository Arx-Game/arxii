"""Tests for the staff ``@reboot`` command (#4001)."""

from django.test import SimpleTestCase

from commands.account.reboot import CmdReboot
from commands.default_cmdsets import AccountCmdSet


class CmdRebootTests(SimpleTestCase):
    """The reboot line itself is typed in
    ``integration_tests/test_account_commands_journeys.py`` (``AStafferRebootsTheGame``)."""

    def test_is_developer_locked_and_distinct_from_shutdown(self) -> None:
        """`@shutdown` stays a real shutdown; this is its own verb, and never
        Evennia's `@restart`, which is an alias of `@reload` (Server only)."""
        self.assertEqual(CmdReboot.key, "@reboot")
        self.assertNotIn("@restart", CmdReboot.aliases)
        self.assertNotIn("@shutdown", CmdReboot.aliases)
        self.assertIn("perm(Developer)", CmdReboot.locks)

    def test_is_in_the_account_cmdset(self) -> None:
        cmdset = AccountCmdSet()
        cmdset.at_cmdset_creation()
        keys = {cmd.key for cmd in cmdset.commands}
        self.assertIn("@reboot", keys)
        self.assertIn("@shutdown", keys)
