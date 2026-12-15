"""Telnet face of keepsakes (#4530): parsing only, every rule lives in the actions."""

from __future__ import annotations

from actions.definitions.keepsakes import (
    DeclareKeepsakeAction,
    ListKeepsakesAction,
    ReleaseKeepsakeAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdKeepsake(ArxCommand):
    """Keep an item you hold as a keepsake: it stands for something in your life.

    `keepsake` lists your keepsakes. `keepsake release <item>` stops keeping one.

    `kind=` is one of: tie, deed, being, organization, person, place. `subject=` is the
    other character a tie is with, the deed's title, the being, organization or person, or
    the place's name. `text=` is one to three sentences, in your own voice; the game
    never scores them, only what the keepsake stands for. /show lets examine show your
    words; /treasured also marks the item treasured, so staff ask you before it is put at
    stake. A keepsake counts after a short wait from the day you keep it, and you can keep
    only a few at a time.
    """

    key = "keepsake"
    takes_switches = True
    locks = "cmd:all()"
    help_category = "Items"
    action = ListKeepsakesAction()
    forms = (
        Form("", ListKeepsakesAction),
        Form("<item>", ReleaseKeepsakeAction, sub_verb="release"),
        Form("<item> [subject=<subject>] [text=<text>]", DeclareKeepsakeAction),
    )
