"""Telnet face of the frame-job mint surface (#1825, #5350).

``CmdAccuse`` (``accuse <character> = <claim>``) reads its line against the inputs of
``MintAccusationAction`` (key ``mint_accusation``) and its siblings, the same seam the web
dispatches through. The accused is the face named; the Action owns the consent gate and the
mint. No business logic in the command.
"""

from __future__ import annotations

from actions.definitions.accusations import (
    DenounceFramerAction,
    FileCriminalAccusationAction,
    ListDenounceableFramesAction,
    ListRefutableAccusationsAction,
    MintAccusationAction,
    RefuteAccusationAction,
)
from actions.definitions.evidence import ListFrameEvidenceAction, StartFrameJobAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

# The switch that routes a bare accusation into the criminal (heat-bearing) path.
CRIME_SWITCH = "crime"
# The switch that attacks an existing accusation's credibility (the defense, #1825).
REFUTE_SWITCH = "refute"
# The switch that turns an unmasked frame back on its author (consent-gated, #1825).
DENOUNCE_SWITCH = "denounce"


class CmdAccuse(ArxCommand):
    """Make up a false scandal about another character, or disprove one.

    It only works against someone whose consent settings allow antagonism. Until somebody
    disproves it, a leaked false accusation affects heat and reputation like a true one.

    With ``/crime`` you name a kind of crime. If the law where you stand forbids it, your target
    is also hunted for it. This is a *wild* accusation, with no real crime behind it, so it is
    easy to refute.

    With ``/refute`` you dispute a false scandal you have come across, at a social hub. Anyone
    may defend the accused, and no consent is needed. Bare ``accuse/refute`` lists the scandals
    you could dispute. One attempt each.

    With ``/denounce`` you use a PROVEN false accusation against the person who made it, at a
    social hub. Their consent settings must allow you to do this. They lose reputation and the
    law takes an interest. How much depends on how grave the frame was.
    """

    key = "accuse"
    locks = "cmd:all()"
    forms = (
        Form("", ListRefutableAccusationsAction, sub_verb=REFUTE_SWITCH),
        Form("<secret>", RefuteAccusationAction, sub_verb=REFUTE_SWITCH),
        Form("", ListDenounceableFramesAction, sub_verb=DENOUNCE_SWITCH),
        Form("<secret>", DenounceFramerAction, sub_verb=DENOUNCE_SWITCH),
        Form("<target>=<crime>", FileCriminalAccusationAction, sub_verb=CRIME_SWITCH),
        Form("<target>=<content>", MintAccusationAction),
    )


class CmdFrame(ArxCommand):
    """Frame someone with crime evidence you hold, at a Workshop of Iniquity.

    You must hold evidence you gathered from a real crime, stand in a Workshop of Iniquity, and
    name a crime that the evidence points to. This opens a project that you advance with Forgery
    checks (project/check). When it is finished, the accusation is filed and the law starts to
    look at your target. Your target's consent settings must allow this, both when you start and
    when the project finishes. Bare ``frame`` lists the evidence you hold.
    """

    key = "frame"
    locks = "cmd:all()"
    forms = (
        Form("", ListFrameEvidenceAction),
        Form("<target>=<crime>", StartFrameJobAction),
    )
