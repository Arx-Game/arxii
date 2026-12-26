"""Telnet command for the aura: being unsettled and the rite of settling (#4733, #5123, #5124).

``aura`` shows the aura in words, whether the character is unsettled, the reflections waiting
for the rite, the deeds not yet reflected on and the open chance to atone; ``aura settle
<offering>`` performs the rite of settling with the named carried item as its offering. Thin:
every rule lives in ``ShowAuraAction``, ``PerformSettlingRiteAction`` and
``world.magic.services``.

The rite spends only the item the player names, so a worn faceted cloak or a keepsake never
goes without being chosen.
"""

from __future__ import annotations

from actions.definitions.drift_correction import PerformSettlingRiteAction, ShowAuraAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdAura(ArxCommand):
    """See your aura and your waiting reflections, or perform the rite of settling.

    'aura' by itself describes who you are and whether you are unsettled. It also lists the
    reflections waiting for the rite, the deeds you have not reflected on yet and your open
    chance to atone.

    'aura settle' performs the rite of settling. You offer a carried item that you name, roll
    once, and the roll decides how every waiting reflection turns out. You need at least one
    waiting reflection. To write one, use 'pose/reflect' or 'journal/reflect' (see 'reflect').
    If staff have not set up the rite yet, 'aura' and 'aura settle' tell you.
    """

    key = "aura"
    locks = "cmd:all()"
    action = ShowAuraAction()
    forms = (
        Form("", ShowAuraAction),
        Form("", PerformSettlingRiteAction, sub_verb="settle"),
        Form("<offering>", PerformSettlingRiteAction, sub_verb="settle"),
    )
