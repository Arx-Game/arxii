"""Telnet endorsement commands: thin shells over the endorsement Actions (#1340).

``endorse poses <char>`` lists a face's poses; ``endorse pose|entry|style|accept|decline|
withdraw`` act on them. Each action finds the scene running in the caller's room, the way
``intimidate`` and ``accept`` do, and holds every eligibility and creation rule.
"""

from __future__ import annotations

from actions.definitions.endorsements import (
    AnswerPoseProposalAction,
    DeclinePoseProposalAction,
    ListEndorseablePosesAction,
    PoseEndorseAction,
    SceneEntryEndorseAction,
    StylePresentationEndorseAction,
    WithdrawPoseEndorsementAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPoses(ArxCommand):
    """List the poses by a character in this scene that you can endorse.

    Each pose has a number that does not change. Use it in 'endorse pose <char> pose=N
    resonance=<name>'.
    """

    key = "endorse poses"
    locks = "cmd:all()"
    action = ListEndorseablePosesAction()
    forms = (Form("<face>", ListEndorseablePosesAction),)


class CmdEndorse(ArxCommand):
    """Endorse a character's pose, scene entry or style, so that they gain resonance.

    To see the pose numbers, type 'endorse poses <char>'. Add 'pose=N' to choose a pose. Without
    it, the first pose is chosen.

    If the author named no resonance for the pose, the one you pick waits for the author to
    accept it, and pays only if they do. To change your pick, type the command again with
    another resonance.

    If the author named a resonance with 'pose/reach', you endorse the pose for that one, so
    leave 'resonance=' out. The first time, you see a preview of the pose. To confirm, type
    'endorse/confirm pose <char>'. A scene-entry or style endorsement is final.

    When someone suggests a resonance on your pose, 'endorse accept <char> pose=N' lets it pay
    at the weekly settlement, and 'endorse decline <char> pose=N' turns it down. 'endorse
    withdraw <char> pose=N' takes back your own endorsement of a pose before the weekly
    settlement pays it.

    Examples:
        endorse pose Alice resonance=Embers
        endorse pose Alice pose=2 resonance=Grief
        endorse accept Ilsa pose=1
        endorse withdraw Brannoc pose=1
        endorse entry Alice resonance=Embers
        endorse style Alice resonance=Embers
    """

    key = "endorse"
    locks = "cmd:all()"
    action = PoseEndorseAction()
    forms = (
        Form("<face> [resonance=<resonance>]", PoseEndorseAction, sub_verb="pose"),
        Form("<face> [resonance=<resonance>]", SceneEntryEndorseAction, sub_verb="entry"),
        Form("<face> [resonance=<resonance>]", StylePresentationEndorseAction, sub_verb="style"),
        Form("<face>", AnswerPoseProposalAction, sub_verb="accept"),
        Form("<face>", DeclinePoseProposalAction, sub_verb="decline"),
        Form("<face>", WithdrawPoseEndorsementAction, sub_verb="withdraw"),
    )
