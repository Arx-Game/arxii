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
    """Keep an item you hold as a keepsake of something in your life.

    'keepsake' by itself lists your keepsakes. 'keepsake release <item>' stops keeping one.

    'kind=' is tie, deed, being, organization, person or place. 'subject=' names who or what it
    is about: the character you have a tie with, the deed's title, the being, organization or
    person, or the place. 'text=' is one to three sentences in your own words. The game never
    scores the words, only what the keepsake stands for.

    The '/show' switch lets 'examine' show your words. The '/treasured' switch also marks the
    item as treasured, so staff ask you before it is put at stake. A keepsake starts to count a
    short while after you keep it, and you can keep only a few at a time.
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
