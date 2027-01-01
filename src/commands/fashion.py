"""Telnet fashion commands: thin shells over fashion Actions (#1340, #6166).

CmdJudgePresentation: ``showcase judge <presentation>``
CmdFashionReview: ``fashion``, ``fashion nominate <outfit>``, ``fashion vote <outfit>``

No business logic here.
"""

from __future__ import annotations

from actions.definitions.fashion import JudgePresentationAction
from actions.definitions.fashion_review import (
    NominateOutfitAction,
    ShowFashionReviewAction,
    VoteFashionReviewAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdJudgePresentation(ArxCommand):
    """Endorse a fashion presentation at an event.

    Judges (endorses) the given fashion presentation. You must not be the
    presenter or share an account with the presenter. Each judge may
    endorse a given presentation only once.
    """

    key = "showcase judge"
    locks = "cmd:all()"
    action = JudgePresentationAction()
    forms = (Form("<presentation>", JudgePresentationAction),)


class CmdFashionReview(ArxCommand):
    """Read the yearly Fashion Review, nominate an outfit, or vote for one.

    The Review is held at the Whisper House in the last two months of the year. A nomination
    costs 100 gold, and so does a vote. You may give the Whisper House a donation with your
    vote: every 500 gold makes it more likely to count. On New Year's Day the most acclaimed
    outfits are announced.
    """

    key = "fashion"
    locks = "cmd:all()"
    action = ShowFashionReviewAction()
    forms = (
        Form("", ShowFashionReviewAction),
        Form("<outfit>", NominateOutfitAction, sub_verb="nominate"),
        Form("<nomination> [donation=<donation>]", VoteFashionReviewAction, sub_verb="vote"),
    )
