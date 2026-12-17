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
    """See your aura and the reflections waiting, or perform the rite of settling.

    Bare `aura` shows who you are in words, whether you are unsettled, the reflections you
    have written that wait for the rite, the deeds you have not reflected on yet, and your
    open chance to atone. `settle` performs the rite of settling: it takes the carried item
    you name as its offering, rolls once, and carries out every waiting reflection by what
    the roll earns. It needs at least one waiting reflection. Write a reflection with
    `pose/reflect` or `journal/reflect` (see `reflect`). While staff have not set the rite
    up, `aura` and `aura settle` say so.
    """

    key = "aura"
    locks = "cmd:all()"
    action = ShowAuraAction()
    forms = (
        Form("", ShowAuraAction),
        Form("", PerformSettlingRiteAction, sub_verb="settle"),
        Form("<offering>", PerformSettlingRiteAction, sub_verb="settle"),
    )
