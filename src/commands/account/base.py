"""The base of the account-level commands: forms for parsing and help, no acting character (#5350).

An account command (``@ic``, ``@characters``, ``account``, ``petition``, ``prompt reply``,
``@reboot``, ``@sheet``) runs before any character acts, or for the account as a whole. It
declares ``forms`` like every command, so its line is read by the same rules and its help is
generated from them; the action each form names runs account-authorized, ``run(actor=None,
account=...)`` (``actions/definitions/account_commands.py``), and is never in the registry.
"""

from __future__ import annotations

from typing import Any

from actions.errors import InputRefused
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.syntax.forms import parse_line


class AccountFormCommand(ArxCommand):
    """An ``ArxCommand`` whose forms name account-authorized actions."""

    def _account(self) -> Any:
        """The account behind the line: Evennia hands a puppeting player's commands the
        character as ``caller`` and the account as ``self.account``; out of character the
        caller is the account itself."""
        return self.account if self.account is not None else self.caller

    def _run_forms(self) -> None:
        """Read the line by the forms and run the action they name for the account."""
        try:
            parsed = parse_line(self.caller, self, self.args or "", self.switches)
        except InputRefused as refused:
            raise CommandError(refused.user_message, plain=True) from refused
        # A form names a concrete action, whose dataclass fields all carry defaults; ty reads
        # ``type[Action]`` and sees the base's required fields.
        action = parsed.action()  # ty: ignore[missing-argument]
        result = action.run(
            actor=None,
            account=self._account(),
            viewer=self.caller,
            session=self.session,
            **parsed.kwargs,
        )
        if result.message:
            self.send_result(result.message, failed=not result.success)
