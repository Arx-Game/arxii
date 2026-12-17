"""The technique picker on telnet (#4341): ``manifest``.

Bare ``manifest`` lists each manifesting technique the character knows with its options (the
chosen one marked, the ones whose bond does not hold with the reason). ``manifest
<technique>=<option>`` chooses what a technique brings, through the same player-action seam the
web uses. No game logic lives here.
"""

from __future__ import annotations

from actions.definitions.manifest import ListManifestChoicesAction, ManifestSetAction
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdManifest(DispatchCommand):
    """Choose which bound being or companion a technique brings into a fight.

    Bare `manifest` lists your techniques that bring someone, with their options.
    `manifest <technique>=<option>` chooses what that technique brings.

    An option is a being you hold a patronage with, or one of your own companions of
    the kind the technique can bring. Options whose bond does not hold are listed
    with the reason and cannot be chosen.
    """

    key = "manifest"
    locks = "cmd:all()"
    help_category = "Magic"
    action = ListManifestChoicesAction()
    forms = (
        Form("", ListManifestChoicesAction),
        Form("<technique>=<option>", ManifestSetAction),
    )
