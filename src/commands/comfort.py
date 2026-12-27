"""Telnet ``comfort`` command (#1514/#1522) — how comfortable *you* are, and why.

Leads with the player's **personal** comfort: the room's exposure (climate + weather + style)
after their worn clothing mitigates it — a named band (Comfortable → Extremely uncomfortable)
with the biting reasons (cold, heat, wet, injured…). Clothing — especially resonance-imbued
clothing — is what counteracts it, so a well-dressed character is comfortable where a scantily
clad one isn't. The room's own comfort level follows as context.

This is deliberately separate from the room's *description*: the desc is the player's trusted
flavour, the comfort readout is the mechanical arbiter (you can't write away the cold).
"""

from __future__ import annotations

from actions.definitions.comfort import ComfortAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdComfort(ArxCommand):
    """Check how comfortable you are where you are standing.

    It shows how comfortable you are in your clothing and what is bothering you, then how
    comfortable the room itself is.
    """

    key = "comfort"
    locks = "cmd:all()"
    help_category = "General"
    forms = (Form("", ComfortAction),)
