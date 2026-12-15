"""Telnet progression-reward commands (#1348).

Thin namespaced commands that dispatch to the reward actions
(``action.run()``) — the same seam the web views use. Business logic lives in
the actions/services, never here.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.progression_rewards import (
    ClaimKudosAction,
    ClaimRandomSceneAction,
    KudosBalanceAction,
    ListNominationsAction,
    ListRandomSceneTargetsAction,
    NominateAction,
    RerollRandomSceneAction,
    WithdrawNominationAction,
)
from actions.definitions.vitals import GiveDeathKudosAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

# Shared command lock (kept single-sourced for consistency).
_LOCK_ALL = "cmd:all()"


class CmdKudos(ArxCommand):
    """Claim kudos for XP, or honor a death."""

    key = "kudos"
    aliases: ClassVar[list[str]] = []
    locks = _LOCK_ALL
    help_category = "Progression"
    action = KudosBalanceAction()
    forms = (
        Form("", KudosBalanceAction),
        Form("", KudosBalanceAction, sub_verb="balance"),
        Form("<claim_category>", ClaimKudosAction, sub_verb="claim"),
        Form("<target>", GiveDeathKudosAction, sub_verb="death"),
    )


class CmdNominate(ArxCommand):
    """Nominate another player's character for good RP (#3738).

    One nomination per character per week however many pieces you cite; only
    this week's prose that you could see. The nominee never learns who.
    """

    key = "nominate"
    aliases: ClassVar[list[str]] = []
    locks = _LOCK_ALL
    help_category = "Progression"
    action = ListNominationsAction()
    forms = (
        Form("", ListNominationsAction),
        Form("", ListNominationsAction, sub_verb="list"),
        Form("<target_type>=<target_id>", WithdrawNominationAction, sub_verb="remove"),
        Form("<target_type>=<target_id>", NominateAction),
    )


class CmdRandomScene(ArxCommand):
    """View, claim, and reroll your weekly random-scene targets."""

    key = "rscene"
    aliases: ClassVar[list[str]] = ["randomscene"]
    locks = _LOCK_ALL
    help_category = "Progression"
    action = ListRandomSceneTargetsAction()
    forms = (
        Form("", ListRandomSceneTargetsAction),
        Form("", ListRandomSceneTargetsAction, sub_verb="list"),
        Form("<target>", ClaimRandomSceneAction, sub_verb="claim"),
        Form("<target>", RerollRandomSceneAction, sub_verb="reroll"),
    )
