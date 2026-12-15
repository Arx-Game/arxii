"""Telnet commands for the Soul Tether bond lifecycle (#1343).

Direct-service seam: CmdTether and CmdSineater call the same service functions as the
web APIViews, through thin actions (``actions.definitions.soul_tether``). All validation lives
in the service layer.

A tether is never formed from one side (#5479): ``tether burden`` and ``tether bear`` draft
the ``accept_soul_tether`` ritual session and invite the partner, who joins it.

Sineating itself is a pose (``pose/entreat``, ``pose/sineat``, #5177), handled by the pose
command and the Sineating actions, not here.

Convergence:
  Telnet  CmdTether/CmdSineater  →  world.magic.services.soul_tether.*
  Web     SoulTetherDissolveView / etc.  →  same services
  Forming  both  →  world.magic.services.sessions (draft, accept, fire)
"""

from __future__ import annotations

from actions.definitions.sineating import DeclineSineatingAction
from actions.definitions.soul_tether import (
    BearTetherAction,
    BraceStageAdvanceAction,
    BurdenTetherAction,
    DissolveTetherAction,
    ListPleasAction,
    RescueSinnerAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_FORM_RESONANCES = "<partner> [resonance=<resonance>] [channel=<channel>]"


class CmdTether(ArxCommand):
    """Soul Tether bond commands.

    ``burden`` - you are the Sinner; your partner becomes the Sineater.
    ``bear``    - you are the Sineater; your partner is the Sinner.

    ``tether burden`` and ``tether bear`` each start the tether ritual and invite your partner.
    Your partner finds the invitation with ``ritual sessions`` and accepts it with
    ``ritual join <id> role=sinner|sineater``. Then you type ``ritual fire <id>`` to form the bond.

    ``dissolve``- sever the bond (specify partner if you have more than one).

    To ask your Sineater to take on your sins, pose it: ``pose/entreat <sineater>:<units>=<text>``.
    """

    key = "tether"
    locks = "cmd:all()"
    forms = (
        Form(_FORM_RESONANCES, BurdenTetherAction, sub_verb="burden"),
        Form(_FORM_RESONANCES, BearTetherAction, sub_verb="bear"),
        Form("", DissolveTetherAction, sub_verb="dissolve"),
        Form("<partner>", DissolveTetherAction, sub_verb="dissolve"),
    )


class CmdSineater(ArxCommand):
    """Soul Tether Sineater commands.

    ``pleas``   - list the pleas awaiting your answer, and what you carry for each Sinner.
    ``decline`` - turn a Sinner's plea down.
    ``brace``   - pledge against a Sinner's stage-advance darkening (sins=0 to decline).
    ``rescue``  - perform the stage-3+ corruption rescue ritual.

    To answer a plea, pose it: ``pose/sineat <sinner>:<units>=<text>``.
    """

    key = "sineater"
    locks = "cmd:all()"
    forms = (
        Form("", ListPleasAction, sub_verb="pleas"),
        Form("<sinner>", DeclineSineatingAction, sub_verb="decline"),
        Form("<sinner>", BraceStageAdvanceAction, sub_verb="brace"),
        Form("<sinner>", RescueSinnerAction, sub_verb="rescue"),
    )
