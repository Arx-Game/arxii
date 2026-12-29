"""Telnet ``where`` command (#1463, #6062): who is out in public rooms, and where.

A thin read over ``world.areas.services.where_listing``. Private rooms and private RP stay off
``where`` (the #1287 privacy invariant). The web frontend offers the same rows as a tree.
"""

from __future__ import annotations

from actions.definitions.presence_listings import WhereAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdWhere(ArxCommand):
    """List the public rooms that have people in them, and who is there.

    To see only the rooms with your friends in them, type 'where friends'. To find one person,
    type 'where' and their name. Private rooms and private scenes are never listed.
    """

    key = "where"
    locks = "cmd:all()"
    help_category = "General"
    action = WhereAction()
    forms = (
        Form("", WhereAction),
        Form("friends", WhereAction, sets=(("friends", "yes"),)),
        Form("<name>", WhereAction),
    )
