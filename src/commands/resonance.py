"""Telnet ``resonance`` command (#2032): spendable resonance balances and grant history.

Telnet players could earn and spend resonance (thread pulls, imbuing, sanctum weaving,
entry flourishes, pose endorsements, ...) but had no surface at all showing
``CharacterResonance.balance``. This is the read-only telnet face of the same data the
sheet's ``sheet/magic`` section and the web audit ledger read. The line is read through forms
and the two listings are actions in ``actions/definitions/resonance.py``.

Namespaced subverb (``resonance history``) mirrors ``CmdDurance``/``CmdSanctum``: it avoids
a bare top-level ``history`` key that could collide with exits, channels or aliases.
"""

from __future__ import annotations

from actions.definitions.resonance import ListResonancesAction, ResonanceHistoryAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdResonance(ArxCommand):
    """Check your spendable resonance balances and grant history.

    `resonance` lists your claimed resonances with balance and lifetime earned.
    `resonance history` shows your last 10 resonance grants, newest first, and
    `resonance history <name>` narrows it to one resonance. `resonance kindled` shows which
    resonances are kindled, how strongly, and why.
    """

    key = "resonance"
    locks = "cmd:all()"
    action = ListResonancesAction()
    forms = (
        Form("", ListResonancesAction),
        Form("", ResonanceHistoryAction, sub_verb="history"),
        Form("<resonance>", ResonanceHistoryAction, sub_verb="history"),
    )
