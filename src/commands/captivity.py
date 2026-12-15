"""Staff/GM telnet surface for the captivity system (#1500, #5350).

``gm ransom`` raises a crowdfundable ransom for a held captive: it creates a RANSOM Project
standing in the captive's cell that anyone may ``project/donate`` toward, freeing them the
instant it's funded. The line is read against ``DemandRansomAction``'s inputs. Staff-only for
now (``perm(Admin)``); opening it to a GM permission is a later one-lock change, mirroring
``gemit``.
"""

from __future__ import annotations

from actions.definitions.captivity import DemandRansomAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdDemandRansom(ArxCommand):
    """Demand a crowdfundable ransom for a held captive (staff).

    Creates a RANSOM project in the captive's cell; anyone may then
    ``project/donate`` toward it, and the captive is freed the instant it is
    fully funded. Name an amount after ``=`` to demand that many coppers instead of the
    default ransom.
    """

    key = "gm ransom"
    locks = "cmd:perm(Admin)"
    help_category = "Staff"
    forms = (Form("<target>[=<amount>]", DemandRansomAction),)
