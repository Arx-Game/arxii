"""Showcase command (#2907) - what an entrance shows off, and show/conceal (#2985).

Thin telnet shells over ``ShowcaseAction``, ``RevealAction`` and ``CoverUpAction`` (the same
seam the web uses). Every entrance stakes cachet on what it shows; payouts settle at the
weekly cron. No business logic here.
"""

from __future__ import annotations

from actions.definitions.fashion import CoverUpAction, RevealAction, ShowcaseAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

# Lock string shared by every command in this module.
LOCK_ALL = "cmd:all()"


class CmdShowcase(ArxCommand):
    """See what you are showcasing to the fashionable world, or choose one piece.

    Making an entrance showcases the outfit you are wearing and stakes cachet on it. Name an
    item to showcase that instead. The week's showings are settled once a week. A good roll
    gives the stake back, and real attention from other players pays more.
    """

    key = "showcase"
    locks = LOCK_ALL
    action = ShowcaseAction()
    forms = (
        Form("", ShowcaseAction),
        Form("<item>", ShowcaseAction),
    )


class CmdReveal(ArxCommand):
    """Show a body part, worn piece, or marking.

    Name what you want to show, and whatever covers it is opened. Showing a body part bares it
    to the skin, so a coat parts and a doublet opens to show the runes under them. Showing a
    piece opens only the layers over it, so the doublet shows and the skin stays covered.
    Dressing that part of the body again closes everything back up, and so does ``conceal``.
    """

    key = "reveal"
    aliases = ["show"]
    locks = LOCK_ALL
    action = RevealAction()
    forms = (
        Form("<region>", RevealAction),
        Form("<item>", RevealAction),
        Form("<marking>", RevealAction),
    )


class CmdCover(ArxCommand):
    """Conceal a body part, worn piece, or marking.

    This is the opposite of ``show``: it closes the opened layers again. If nothing you wear
    covers it, you are told so.
    """

    key = "cover"
    aliases = ["conceal"]
    locks = LOCK_ALL
    action = CoverUpAction()
    forms = (
        Form("<region>", CoverUpAction),
        Form("<item>", CoverUpAction),
        Form("<marking>", CoverUpAction),
    )
