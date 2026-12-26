"""Telnet command for playing missions (#1349).

The telnet face of the mission play services (``world.missions.services.play``, ``journal``,
``run``, ``report``, ``boards``, ``opportunities``). Each sub-verb reads its line through a form
and reaches an action in ``actions/definitions/mission_commands.py`` (#5350), which calls the
same services the web ``MissionJournalViewSet`` does.

Options are referenced by the small ordinal ``mission beat`` prints (``option=1``), not raw
option ids; the presented list already fans out one entry per challenge approach, so the
ordinal fully specifies the choice.
"""

from __future__ import annotations

from actions.definitions.mission_commands import (
    MissionAbandonAction,
    MissionAcceptAction,
    MissionBeatAction,
    MissionDeclineAction,
    MissionInviteAction,
    MissionJournalAction,
    MissionOpportunitiesAction,
    MissionPickAction,
    MissionReportAction,
    MissionResolveAction,
    MissionSupportAction,
    MissionTakeAction,
    MissionTaleAction,
    MissionVoteAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_INVOKE = "<mission> [invoke=<invoke>] [line=<line>]"


class CmdMission(ArxCommand):
    """Play a mission: inspect your journal, resolve beats, or run a group decision.

    A mission or an invite is typed by the number your journal prints, and an option by the
    number ``mission beat`` prints beside it (``option=2``).

    **Read:** bare ``mission`` or ``mission list`` is your journal, ``mission beat`` the current
    beat with its numbered options, and ``mission opportunities`` the work on offer.

    **Single-player:** ``mission resolve`` takes an option at the current beat. Add
    ``invoke=<being>`` and ``line=<words>`` to call on a being's favor before that option's
    check. ``mission abandon`` ends an active run for the contract holder, ``mission report``
    reports a resolved run humbly, accurately or embellished, and ``mission tale`` writes your
    epilogue for a completed one.

    **Group decision:** ``mission pick`` submits your stage-one pick (it also takes
    ``invoke=`` and ``line=``), ``mission vote`` casts your stage-two vote and ``mission
    support`` declares a support move in their place.

    **Join:** ``mission invite`` asks a character here to join a mission you run. ``mission
    accept`` and ``mission decline`` answer an invitation, and ``mission take`` accepts a
    posting of the notice board in the room.
    """

    key = "mission"
    locks = "cmd:all()"
    forms = (
        Form("", MissionJournalAction),
        Form("", MissionJournalAction, sub_verb="list"),
        Form("<mission>", MissionBeatAction, sub_verb="beat"),
        Form(_INVOKE, MissionResolveAction, sub_verb="resolve"),
        Form("<mission>", MissionAbandonAction, sub_verb="abandon"),
        Form(_INVOKE, MissionPickAction, sub_verb="pick"),
        Form("<mission>", MissionVoteAction, sub_verb="vote"),
        Form("<mission>", MissionSupportAction, sub_verb="support"),
        Form("<mission>", MissionReportAction, sub_verb="report"),
        Form("<mission>=<tale>", MissionTaleAction, sub_verb="tale"),
        Form("<target> to <mission>", MissionInviteAction, sub_verb="invite"),
        Form("<invite>", MissionAcceptAction, sub_verb="accept"),
        Form("<invite>", MissionDeclineAction, sub_verb="decline"),
        Form("<posting>", MissionTakeAction, sub_verb="take"),
        Form("", MissionOpportunitiesAction, sub_verb="opportunities"),
    )
