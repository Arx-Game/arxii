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
    """List endorseable poses from a character in the current scene.

    Shows all poses from the character in the active scene that you are allowed to endorse,
    with their stable absolute position numbers. Use these numbers with
    ``endorse pose <char> pose=N resonance=<name>``.
    """

    key = "endorse poses"
    locks = "cmd:all()"
    action = ListEndorseablePosesAction()
    forms = (Form("<face>", ListEndorseablePosesAction),)


class CmdEndorse(ArxCommand):
    """Endorse a character's pose, scene entry, or style for resonance gain.

    On a pose whose author named no resonance, the resonance you pick waits for the author to
    accept it, and pays only if they do. Type the command again with another resonance to
    change your pick. Use ``endorse poses <char>`` to see the numbers, and type one as
    ``pose=N``; with none, the first pose is the one.
    A pose whose author reached for a resonance (``pose/reach``) is endorsed for that
    resonance, so you leave ``resonance=`` off: the first invocation shows a preview of the
    pose, and the ``/confirm`` switch commits (``endorse/confirm pose <char>``). Scene-entry and
    style endorsements are one-shot.
    When someone proposes a resonance on your pose, ``endorse accept <char> pose=N`` lets it pay
    at the weekly settlement and ``endorse decline <char> pose=N`` turns it down.
    ``endorse withdraw <char> pose=N`` takes back your own endorsement of <char>'s pose before
    the weekly settlement pays it.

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
