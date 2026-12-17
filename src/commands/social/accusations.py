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
    """Manufacture a false scandal against another character, or pick one apart.

    Only works against someone who has opened themselves to antagonism (their consent
    settings). Falsity is emergent; a leaked accusation mints heat and reputation like a
    true one until disproven.

    With ``/crime`` you name a specific crime kind: where the law where you stand
    criminalizes it, the accusation draws pursuit heat onto your target, not just gossip.
    This files a *wild* accusation, a claim with no real crime underneath, so it's the
    fragile, easily-refuted kind.

    With ``/refute`` you attack a manufactured scandal you've come into, at a social
    hub: anyone may defend the accused; no consent needed. Bare ``accuse/refute``
    lists the scandals you could dispute. One attempt each.

    With ``/denounce`` you wield a PROVEN fabrication against its unmasked author,
    at a social hub, and this one is consent-gated: only someone the framer has opened
    themselves to may turn it back on them. Their reputation takes the exposure and
    the law takes an interest, scaled by how grave the frame was.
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
    """Doctor held crime evidence into a frame job at a Workshop of Iniquity.

    The heavy tier of the manufactured scandal (#1825): you must hold gathered
    evidence of a real crime, stand in a Workshop of Iniquity, and name a crime
    the evidence really speaks to. Opens a project you advance with Forgery
    checks (project/check); on completion the anchored accusation files and the
    law starts looking your patsy's way. Consent-gated, and re-checked when the
    frame completes. Bare ``frame`` lists the evidence you hold.
    """

    key = "frame"
    locks = "cmd:all()"
    forms = (
        Form("", ListFrameEvidenceAction),
        Form("<target>=<crime>", StartFrameJobAction),
    )
