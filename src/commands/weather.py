"""Telnet ``time`` command (#1522, celestial #2845) — the IC clock + local weather readout.

A glance at what time it is in the world (IC and server-clock), the moon at night, and what
the weather is doing where the character is standing. The weather half resolves the region's
current weather (most-specific-wins) and shows one season/phase-appropriate line — the same
atmospheric flavour the periodic echo pushes, but on demand. The frontend renders the same
`current_conditions` data as a widget.
"""

from __future__ import annotations

from actions.definitions.weather import SquelchWeatherAction, TimeAction, UnsquelchWeatherAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTime(ArxCommand):
    """Check the IC time and the weather where you are.

    ``time`` and ``weather`` read the same thing. ``squelch`` stops the periodic weather echo,
    which stays readable in its tab, and ``unsquelch`` resumes it.
    """

    key = "time"
    aliases = ["weather"]
    locks = "cmd:all()"
    help_category = "General"
    action = TimeAction()
    forms = (
        Form("", TimeAction),
        Form("", SquelchWeatherAction, sub_verb="squelch"),
        Form("", UnsquelchWeatherAction, sub_verb="unsquelch"),
    )
