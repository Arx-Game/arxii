"""Telnet ``gemit`` command (#1450) — the staff/GM push face of the public-reaction center.

A thin wrapper over ``GemitAction`` (``actions/definitions/gemit.py``), which calls
``world.narrative.services.broadcast_gemit``, the same service the web gemit endpoint calls.
Staff broadcast a hand-authored message — verbatim, colour codes and all — to a chosen *reach*:
game-wide, one-or-more societies, or one-or-more organizations. Bodies are never generated; the
sender writes every word. (Player/covenant-targeted story emits are a separate, non-public
tool — out of scope here.)

Staff-only for now (``perm(Admin)``); opening the society/org reaches to a GM permission is a later
refinement (kept as one lock change).
"""

from __future__ import annotations

from actions.definitions.gemit import (
    GemitAction,
    GemitToOrganizationsAction,
    GemitToSocietiesAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGemit(ArxCommand):
    """Broadcast a hand-authored gemit to a chosen reach (staff).

    The message is sent verbatim; write it exactly as players should see it, colour codes
    included. Game-wide reaches everyone online; the scoped forms reach only the members of the
    named societies / organizations (multiple, comma-separated).
    """

    key = "gemit"
    locks = "cmd:perm(Admin)"
    help_category = "Staff"
    action = GemitAction()
    forms = (
        Form("<societies>=<message>", GemitToSocietiesAction, sub_verb="society"),
        Form("<organizations>=<message>", GemitToOrganizationsAction, sub_verb="org"),
        Form("<organizations>=<message>", GemitToOrganizationsAction, sub_verb="organization"),
        Form("<message>", GemitAction),
    )
