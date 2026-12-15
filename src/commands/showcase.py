"""Showcase command (#2907) - the persistent fashion-modeling toggle, and show/conceal (#2985).

Thin telnet shells over ``ShowcaseAction``, ``RevealAction`` and ``CoverUpAction`` (the same
seam the web uses). While showcasing, every entrance the character makes auto-stakes cachet on
the statement; payouts settle at the weekly cron. No business logic here.
"""

from __future__ import annotations

from actions.definitions.fashion import CoverUpAction, RevealAction, ShowcaseAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

# Lock string shared by every command in this module.
LOCK_ALL = "cmd:all()"


class CmdShowcase(ArxCommand):
    """Choose what you are showcasing to the fashionable world.

    While showcasing, making an entrance stakes cachet on your statement;
    the week's showings settle at the weekly cron; a good roll refunds the
    stake, and real engagement from other players pays more. With nothing after it,
    ``showcase`` says what you are showcasing now.
    """

    key = "showcase"
    locks = LOCK_ALL
    action = ShowcaseAction()
    forms = (
        Form("", ShowcaseAction),
        Form("<outfit>", ShowcaseAction, sub_verb="outfit"),
        Form("<item>", ShowcaseAction),
    )


class CmdReveal(ArxCommand):
    """Show a body part, worn piece, or marking (#2985).

    Declarative: name the goal and the layer walk parts whatever covers it.
    Showing a body part bares it down to skin — coat parts, doublet opens,
    the runes show. Showing a piece opens only the layers above it: the hot
    doublet shows, the skin stays covered. Dressing at the region closes
    everything back up; so does conceal.
    """

    key = "reveal"
    aliases = ["show"]
    locks = LOCK_ALL
    action = RevealAction()
    forms = (
        Form("<body_region>", RevealAction),
        Form("<item>", RevealAction),
        Form("<marking>", RevealAction),
    )


class CmdCover(ArxCommand):
    """Conceal a body part, worn piece, or marking (#2985).

    The inverse of show — close the worn-open layers back up. Honest when
    fabric cannot help: if nothing you wear covers it, it says so.
    """

    key = "cover"
    aliases = ["conceal"]
    locks = LOCK_ALL
    action = CoverUpAction()
    forms = (
        Form("<body_region>", CoverUpAction),
        Form("<item>", CoverUpAction),
        Form("<marking>", CoverUpAction),
    )
