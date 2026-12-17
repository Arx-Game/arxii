"""Telnet commands for the #1909 physical-currency interplay: deposit/steal/secure.

``withdraw coins <amount>`` rides the existing ``CmdWithdraw`` in
``commands/evennia_overrides/items.py`` and ``give <amount> to <recipient>`` rides ``CmdGive``
in ``commands/evennia_overrides/movement.py``, each as one of that command's forms. This
module holds the remaining new commands: ``deposit``, ``steal``, ``secure``.
"""

from __future__ import annotations

from actions.definitions.currency import DepositCoinsAction
from actions.definitions.items import SetContainerPolicyAction, StealAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

_DEFAULT_LOCKS = "cmd:all()"


class CmdDeposit(ArxCommand):
    """Deposit a physical coin (loose cache or grand coin) into your purse."""

    key = "deposit"
    locks = _DEFAULT_LOCKS
    action = DepositCoinsAction()
    feed_kind = "item"
    forms = (Form("<target>", DepositCoinsAction),)


class CmdSteal(ArxCommand):
    """Take an item that plain ``get``/``withdraw`` refuses - with consequences (#1909).

    Unlike ``get``, this always runs ``StealAction``: there is no plain-take fallback.
    """

    key = "steal"
    locks = _DEFAULT_LOCKS
    action = StealAction()
    forms = (
        Form("<target>", StealAction),
        Form("<target> from <container>", StealAction),
    )


class CmdSecure(ArxCommand):
    """Set who may take items out of a container you own (#1909)."""

    key = "secure"
    locks = _DEFAULT_LOCKS
    action = SetContainerPolicyAction()
    forms = (Form("<target>=<policy>", SetContainerPolicyAction),)
