"""Telnet ``acts`` (#5327): the acts a character can point a mark at, as numbered lines.

Lists the character's newest 20 unmarked acts, each behind its own id, with its age and what
situations suggested for it, the same read the web "Pointing at" list makes. The list is
``ListActsAction``'s. ``pose/reach <resonance>:<id>=<text>`` marks the act with that id; an id
never shifts when a newer act lands.
"""

from __future__ import annotations

from actions.definitions.acts import ListActsAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdActs(ArxCommand):
    """List the acts you can mark with a resonance.

    Shows what your character did that you have not marked, newest first, with the
    resonance a situation suggested for each. Mark one by the number printed before it with
    ``pose/reach <resonance>:<act number>=<text>``.
    """

    key = "acts"
    locks = "cmd:all()"
    help_category = "Magic"
    forms = (Form("", ListActsAction),)
