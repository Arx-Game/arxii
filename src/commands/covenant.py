"""Telnet covenant lifecycle namespace command (#1346, #5350).

One ``covenant`` command reads a leading sub-verb through forms and reaches the covenant
lifecycle actions: engage, disengage, leave, kick, rank, transfer, standdown, deposit,
withdraw (the covenant treasury, #2992), request-gm and withdraw-gm-request (#2119). Bare
``covenant`` or ``covenant list`` renders the caller's memberships. No business logic lives
here.
"""

from __future__ import annotations

from actions.definitions.covenants import (
    AssignCovenantRankAction,
    DepositCovenantFundsAction,
    DisengageCovenantMembershipAction,
    EngageCovenantMembershipAction,
    KickCovenantMemberAction,
    LeaveCovenantAction,
    ListCovenantMembershipsAction,
    StandDownBattleCovenantAction,
    TransferTopRankAction,
    WithdrawCovenantFundsAction,
)
from actions.definitions.gm_stories import (
    RequestGMForCovenantAction,
    WithdrawGroupStoryRequestAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCovenant(ArxCommand):
    """Manage your covenant membership.

    Bare ``covenant`` shows your current memberships. Name the covenant when you belong to
    more than one: ``engage``, ``disengage``, ``leave`` and ``standdown`` take its name, and
    ``kick``, ``rank``, ``transfer``, ``deposit`` and ``withdraw`` end with ``in <covenant>``.
    ``request-gm`` takes the covenant before an equals sign.
    """

    key = "covenant"
    locks = "cmd:all()"
    action = ListCovenantMembershipsAction()
    forms = (
        Form("", ListCovenantMembershipsAction),
        Form("", ListCovenantMembershipsAction, sub_verb="list"),
        Form("", EngageCovenantMembershipAction, sub_verb="engage"),
        Form("<covenant>", EngageCovenantMembershipAction, sub_verb="engage"),
        Form("", DisengageCovenantMembershipAction, sub_verb="disengage"),
        Form("<covenant>", DisengageCovenantMembershipAction, sub_verb="disengage"),
        Form("", LeaveCovenantAction, sub_verb="leave"),
        Form("<covenant>", LeaveCovenantAction, sub_verb="leave"),
        Form("", StandDownBattleCovenantAction, sub_verb="standdown"),
        Form("<covenant>", StandDownBattleCovenantAction, sub_verb="standdown"),
        Form("<target> [in <covenant>]", KickCovenantMemberAction, sub_verb="kick"),
        Form("<target> [in <covenant>]", TransferTopRankAction, sub_verb="transfer"),
        Form("<target>=<rank> [in <covenant>]", AssignCovenantRankAction, sub_verb="rank"),
        Form("<amount> [in <covenant>]", DepositCovenantFundsAction, sub_verb="deposit"),
        Form("<amount> [in <covenant>]", WithdrawCovenantFundsAction, sub_verb="withdraw"),
        Form("<covenant>=<message>", RequestGMForCovenantAction, sub_verb="request-gm"),
        Form("<message>", RequestGMForCovenantAction, sub_verb="request-gm"),
        Form("[in <covenant>]", WithdrawGroupStoryRequestAction, sub_verb="withdraw-gm-request"),
    )
