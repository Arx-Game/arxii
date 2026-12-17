"""GM trust-ladder telnet namespace (#2000, Task 7).

Thin over the trust actions (``actions/definitions/gm_trust.py``), which call the same
``world.gm.services`` functions the web ``GMProfileViewSet.promote`` / ``evidence`` actions do.
No business logic lives here.
"""

from __future__ import annotations

from actions.definitions.gm_trust import PromoteGMAction, ShowGMEvidenceAction, ShowGMTrustAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGMTrust(ArxCommand):
    """View or change a GM's trust-ladder level (#2000).

    ``show`` is self-service (or staff viewing another account); ``evidence``
    and ``promote`` are staff-only. ``promote`` needs a reason, which may not be blank.
    """

    key = "gm trust"
    aliases = ()
    locks = "cmd:all()"
    forms = (
        Form("<gm>", ShowGMTrustAction, sub_verb="show"),
        Form("", ShowGMTrustAction, sub_verb="show"),
        Form("<gm>", ShowGMEvidenceAction, sub_verb="evidence"),
        Form("<gm>=<level> [reason=<reason>]", PromoteGMAction, sub_verb="promote"),
    )
