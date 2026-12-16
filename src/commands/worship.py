"""Telnet faces of prayer and the GM-sent vision (#3779).

Thin: forms only, every rule lives in the actions.
"""

from __future__ import annotations

from actions.definitions.worship import (
    ClosePledgeAction,
    PrayAction,
    SacrificeAction,
    SendVisionAction,
    TakePledgeAction,
)
from actions.definitions.worship_listings import (
    InvocationOptionsAction,
    OwnPledgeAction,
    PledgeOffersAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPray(ArxCommand):
    """Pray to a being in your own words.

    A prayer is a message: staff read them, and a god may answer one with a
    vision. At a shrine or temple of the being, ap= spends action points
    praying and earns favor, up to a weekly limit. Praying in dire straits
    calls on the being to save you, one roll at your own odds. Praying for
    a character here who is in dire straits: you roll and pay, and the
    help lands on them.
    """

    key = "pray"
    locks = "cmd:all()"
    help_category = "Social"
    action = PrayAction()
    forms = (
        Form("for <on_behalf_of> to <being>=<text>", PrayAction),
        Form("<being>=<text>", PrayAction),
    )


class CmdVision(ArxCommand):
    """Send a character a vision from a being (staff).

    /reveal tells the recipient which being sent it. prayer=<id> marks the
    prayer this answers. A Codex clue or an episode is attached from the web
    dialog; the telnet face carries only the prose.
    """

    key = "vision"
    locks = "cmd:perm(Admin)"
    help_category = "GM"
    action = SendVisionAction()
    forms = (Form("<recipient> from <being>=<body>", SendVisionAction),)


class CmdInvoke(ArxCommand):
    """See which beings you can call on for a check, and how hard it is.

    Calling on a being's favor rolls an invocation check first; its result adds
    a bonus to the check you declared it on. Favor is not spent, but each call
    uses one of the week's invocations for that being, even a failed one.

    To call on a being, add 'invoke=<being> [line=<words>]' to the check:
        check <name> invoke=<being> [line=<words>] [band=<band>]
        check answer <call-id> invoke=<being> [line=<words>]
        mission resolve <mission> invoke=<being> [line=<words>] option=<n>
        mission pick <mission> invoke=<being> [line=<words>] option=<n>
        persuade <character> invoke=<being> [line=<words>]   (and the other social actions)

    The line is optional and describes how it shows; the room sees it, except
    for a secret faith, where the room hears only that you call on something.
    """

    key = "invoke"
    locks = "cmd:all()"
    help_category = "Social"
    action = InvocationOptionsAction()
    forms = (
        Form("", InvocationOptionsAction),
        Form("<being>", InvocationOptionsAction),
    )


class CmdPledge(ArxCommand):
    """Pledge yourself to a being, follow your pledge, and close it.

    With no words it shows your pledge and what it has earned. Naming a being shows the
    pledges it offers you. /close closes your pledge with its closing rite, giving up
    items to ease the rite, and /close/accept also accepts the pact the pledge offers.

    A pledge has a favor target and a span. Every favor you earn with the being
    after pledging counts toward it: deeds that grant a resonance it values,
    sacrifices at its shrine, its rites, holy-site prayer and ceremony offerings.
    Reaching the target does not close it; its closing rite does, in a live
    scene. A first failed close leaves one more try within the span. A pledge may
    offer a pact with its being: accepted at the close, it is signed if the rite
    resolves the pledge at Success or better.
    """

    key = "pledge"
    locks = "cmd:all()"
    help_category = "Social"
    action = TakePledgeAction()
    forms = (
        Form("", OwnPledgeAction),
        Form("[=<items>]", ClosePledgeAction, sub_verb="close"),
        Form("<pledge> to <being>=<prayer>", TakePledgeAction),
        Form("<pledge> to <being>", TakePledgeAction),
        Form("<being>", PledgeOffersAction),
    )


class CmdSacrifice(ArxCommand):
    """Sacrifice items you carry at a being's shrine or temple.

    The items are given up and feed the being's worship pool. Each one that means
    something to you rolls a check eased by what it means, and the roll sets the favor you
    earn: more for an item carrying a facet the being favors. An item the being asked for
    on your pledge eases its own roll and cannot make it a critical failure. Name the
    being when the place is holy to two. A being your GM table stewards takes a sacrifice
    anywhere: name it. With line= you may add one line of your own, heard in the room after
    the system line.
    """

    key = "sacrifice"
    locks = "cmd:all()"
    help_category = "Social"
    action = SacrificeAction()
    forms = (
        Form("<items>=<being> [line=<line>]", SacrificeAction),
        Form("<items> [line=<line>]", SacrificeAction),
    )
