"""Telnet commands for conditions: treatment, wounds, breaking free, nudges, rally, breath.

Each command reads its line through its forms and reaches the action that owns the rule
(``actions/definitions/conditions.py``); no business logic lives here.
"""

from __future__ import annotations

from actions.definitions.conditions import (
    AcceptNudgeAction,
    BreakFreeAction,
    DeclineNudgeAction,
    ListNudgesAction,
    OfferTreatmentAction,
    RallyAction,
    ShowWoundsAction,
    TakeBreathAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTreatCondition(ArxCommand):
    """Offer to treat another character's condition or pending alteration.

    To see what you can treat, type 'treat <name>'. To try one of them, type 'treat
    <name>=<number>'.
    """

    key = "treat"
    locks = "cmd:all()"
    forms = (Form("<target>[=<candidate>]", OfferTreatmentAction),)


class CmdWounds(ArxCommand):
    """List a character's wounds that a heal can mend.

    Each wound has a number, the round it was dealt, its size and how much of it can still be
    healed. To mend one, type 'cast <technique> at <name> wound=<n>'. A heal with no number
    mends the wound with the most left to heal. A minor wound that is still taking damage this
    round says that it heals next round.

    You can see your own wounds, and the wounds of anyone in the same fight or scene as you.
    """

    key = "wounds"
    locks = "cmd:all()"
    help_category = "Conditions"
    forms = (Form("<target>", ShowWoundsAction),)


class CmdBreakFree(ArxCommand):
    """Attempt to break free from a behavior-altering condition.

    If you name no condition, you fight the most severe one affecting you.
    """

    key = "breakfree"
    help_category = "Conditions"
    forms = (
        Form("", BreakFreeAction),
        Form("<condition>", BreakFreeAction),
    )


class CmdNudge(ArxCommand):
    """Accept or decline a nudge that another character's cast offered you.

    A cast that would change how you act, such as a charm, does not take hold until you agree.
    That offer is called a nudge. It can come from the technique or from the caster's thread
    perks or vow perks.

    To see the nudges waiting for you, type 'nudge' by itself. If you accept one, it takes hold.
    If you decline it, it is removed, but the rest of the cast stays, including any healing. If
    more than one is waiting, name the condition.
    """

    key = "nudge"
    locks = "cmd:all()"
    help_category = "Conditions"
    forms = (
        Form("", ListNudgesAction),
        Form("<condition_instance>", AcceptNudgeAction, sub_verb="accept"),
        Form("", AcceptNudgeAction, sub_verb="accept"),
        Form("<condition_instance>", DeclineNudgeAction, sub_verb="decline"),
        Form("", DeclineNudgeAction, sub_verb="decline"),
    )


class CmdRally(ArxCommand):
    """Rally someone to fight off a behavior-altering condition.

    The classic 'fight it, I know you're in there' moment.
    """

    key = "rally"
    help_category = "Conditions"
    forms = (Form("<person>", RallyAction),)


class CmdBreathe(ArxCommand):
    """Take a breath, ending anything that lasts only while you hold it."""

    key = "breathe"
    help_category = "Conditions"
    forms = (Form("", TakeBreathAction),)
