"""Telnet ``where`` command (#1463, #6062): who is out in public rooms, and where.

A thin read over ``world.areas.services.where_listing``. Private rooms and private RP stay off
``where`` (the #1287 privacy invariant). The web frontend offers the same rows as a tree.
"""

from __future__ import annotations

from actions.definitions.presence_listings import WhereAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdWhere(ArxCommand):
    """See who is out and about in the public spaces of the world, and where.

    Each public room with people in it is listed with its place in the world. ``where friends``
    keeps the rooms a friend is in; ``where <name>`` finds one person. Private rooms and
    private scenes never appear here.
    """

    key = "where"
    locks = "cmd:all()"
    help_category = "General"
    action = WhereAction()
    forms = (
        Form("", WhereAction),
        Form("", WhereAction, sub_verb="friends", sets=(("friends", "yes"),)),
        Form("<name>", WhereAction),
    )
