"""Sanctum telnet command: the ``sanctum <subverb>`` namespace (#1497).

Each verb is a form over one thin action in ``actions/definitions/sanctum.py``, which finds the
Sanctum of the room the caller stands in and hands the web's sanctum action what it reads. No
game logic lives here. The verbs live under the ``sanctum`` namespace because several (weave,
absorb) would collide with existing bare keys.
"""

from __future__ import annotations

from actions.definitions.sanctum import (
    ListSanctumsAction,
    SanctumAbsorbHereAction,
    SanctumDissolveHereAction,
    SanctumHomecomingHereAction,
    SanctumInstallHereAction,
    SanctumPurgingHereAction,
    SanctumSeverHereAction,
    SanctumWeaveHereAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSanctum(ArxCommand):
    """Interact with a Sanctum, the consecrated anchor point of a mage's power.

    `sanctum` lists the Sanctums you hold or have woven into and notes one that stands here.
    `sanctum install <resonance> owner=personal` (or `covenant`) consecrates the room you stand
    in, using the touchstone and reagents you carry. `sanctum homecoming amount=<n>` sacrifices
    resonance into the Homecoming pool and takes `narrative=<text>`. `sanctum purging
    <resonance> amount=<n>` changes the resonance the Sanctum is consecrated to. `sanctum weave
    slot=personal` (or `covenant`, `helper`) weaves a thread into it, `sanctum sever <thread>`
    retires one of yours by its number or name, `sanctum absorb` drains its weaving pool and
    `sanctum dissolve` dissolves it.
    """

    key = "sanctum"
    locks = "cmd:all()"
    forms = (
        Form("", ListSanctumsAction),
        Form("", ListSanctumsAction, sub_verb="status"),
        Form("<resonance>", SanctumInstallHereAction, sub_verb="install"),
        Form("[narrative=<narrative>]", SanctumHomecomingHereAction, sub_verb="homecoming"),
        Form("<resonance>", SanctumPurgingHereAction, sub_verb="purging"),
        Form("", SanctumWeaveHereAction, sub_verb="weave"),
        Form("", SanctumDissolveHereAction, sub_verb="dissolve"),
        Form("", SanctumAbsorbHereAction, sub_verb="absorb"),
        Form("<thread>", SanctumSeverHereAction, sub_verb="sever"),
    )
