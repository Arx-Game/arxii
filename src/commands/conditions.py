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

    The first form lists candidates. The second attempts the numbered candidate.
    """

    key = "treat"
    locks = "cmd:all()"
    forms = (Form("<target>[=<candidate>]", OfferTreatmentAction),)


class CmdWounds(ArxCommand):
    """List the wounds a heal can mend on a character (#5436).

    Each line is numbered, with the wound's round, its size and how much of it a heal can
    still mend. A number is what ``cast <technique> at <name> wound=<n>`` takes to mend that
    wound. A heal with no wound named mends the wound with the most left to heal. A minor
    wound still collecting damage this round says it heals next round. Open to the person
    herself, to anyone in the same fight, and to anyone in the same scene.
    """

    key = "wounds"
    locks = "cmd:all()"
    help_category = "Conditions"
    forms = (Form("<target>", ShowWoundsAction),)


class CmdBreakFree(ArxCommand):
    """Attempt to break free from a behavior-altering condition.

    If no condition name is given, fights the most severe one affecting you.
    """

    key = "breakfree"
    help_category = "Conditions"
    forms = (
        Form("", BreakFreeAction),
        Form("<condition_name>", BreakFreeAction),
    )


class CmdNudge(ArxCommand):
    """Answer a nudge another character's cast offered you.

    A cast that would change how you act, such as a charm, offers it as a nudge: the
    technique itself, the caster's thread perks or their vow perks can carry it. A bare
    nudge lists the ones waiting for your answer. Accepting lets it take hold; declining
    removes it and the rest of the cast stays, a heal included. Name the condition when more
    than one waits.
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
