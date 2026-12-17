"""Telnet face of SetSituationAction (#1895) and PlaceChallengeAction (#2865).

Thin command: a JUNIOR-tier-or-higher GM (or staff) caller instantiates a
SituationTemplate into their current room. Delegates to SetSituationAction
through its form -- the same action the web quick-action reaches. The
command lock is ``cmd:all()`` -- real authorization lives entirely in the
Action's ``MinimumGMLevelPrerequisite`` (#2117).

``stage situation find <term>`` (#2127) extends the same command with a
STARTING-tier-or-higher browse mode, mirroring ``gm check find``'s shape
(#2118): delegates to ``FindSituationAction`` instead of instantiating
anything.

``stage situation challenge <template>=<target name>`` (#2865) is the lightweight
sibling: place ONE authored challenge against a named thing in the room. A
subverb of the existing command rather than a new broad command key.
"""

from __future__ import annotations

from actions.definitions.gm_catalog import FindSituationAction
from actions.definitions.situations import PlaceChallengeAction, SetSituationAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSetSituation(ArxCommand):
    """Instantiate authored scenario content in your current room, or browse the catalog.

    Requires JUNIOR-tier GM trust or higher (or staff) to place anything. You must
    be standing in the room. Browsing (``find``) only requires STARTING-tier GM
    trust or higher -- it mutates nothing.

    The optional ``edge=``/``setback=`` shifts the placed challenge one difficulty
    band easier or harder. They are mutually exclusive and the reason is required --
    the band never moves without a stated why.
    """

    key = "stage situation"
    aliases: list[str] = []
    locks = "cmd:all()"
    help_category = "Building"
    action = SetSituationAction()
    forms = (
        Form("<query>", FindSituationAction, sub_verb="find"),
        Form(
            "<template>=<target> [edge=<edge_reason>] [setback=<setback_reason>]",
            PlaceChallengeAction,
            sub_verb="challenge",
        ),
        Form("<situation>", SetSituationAction),
    )
