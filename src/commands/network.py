"""Telnet command for org tasking + spy networks (#2820).

Thin over the REGISTRY actions in ``actions/definitions/tasking.py``, the same seam the web
tasking board uses. The command declares where each action's inputs sit in the typed line and
the shared parser reads it; all gating (leadership, membership, consent, presence, checks)
lives in the actions and services.
"""

from __future__ import annotations

from actions.definitions.tasking import (
    AcceptOrgTaskAction,
    AssignTaskAgentAction,
    ClearRoomListenersAction,
    CollectHarvestAction,
    DetectListenersAction,
    FlipListenerAction,
    IssueOrgTaskAction,
    ListOrgTasksAction,
    PlantRedHerringAction,
    PostListenerAction,
    SuppressListenerAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdNetwork(ArxCommand):
    """Run your spy network: tasks, listeners, and counter-intelligence.

    Bare `network` shows your board. When you send an agent, you roll your handling check at
    once. The agent rolls when the deadline comes. To collect the result, you go to your agent
    in person. Some tasks have requirements for who may issue them and who may take them.
    """

    key = "network"
    aliases = ("spynet",)
    locks = "cmd:all()"
    help_category = "Social"
    forms = (
        Form("", ListOrgTasksAction),
        Form("", ListOrgTasksAction, sub_verb="board"),
        Form("<template> [org=<organization>]", IssueOrgTaskAction, sub_verb="issue"),
        Form("<task>=<agent>", AssignTaskAgentAction, sub_verb="assign"),
        Form("<task>", AcceptOrgTaskAction, sub_verb="accept"),
        Form("<agent>", PostListenerAction, sub_verb="post"),
        Form("", CollectHarvestAction, sub_verb="collect"),
        Form("", DetectListenersAction, sub_verb="sweep"),
        Form("", ClearRoomListenersAction, sub_verb="clear"),
        Form("", SuppressListenerAction, sub_verb="suppress"),
        Form("", FlipListenerAction, sub_verb="flip"),
        Form("<post> about <subject>=<content>", PlantRedHerringAction, sub_verb="plant"),
    )
