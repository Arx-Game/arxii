"""Threads namespace command, the thread management hub (#1993).

Replaces the standalone ``crossing`` command. The grammar is the forms below; each one is a
thread perk action (``actions.definitions.thread_perks``), which also prints the lists. The
choice a crossing used to offer is a thread perk now (``world.magic.services.perks``).
"""

from __future__ import annotations

from actions.definitions.thread_perks import (
    BuyThreadPerkAction,
    ListThreadsAction,
    RefundThreadPerkAction,
    RenameThreadPerkAction,
    ThreadPerkListingAction,
)
from actions.definitions.threads import MoveThreadAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdThreads(ArxCommand):
    """List your threads, buy or refund their perks, or move one to another facet.

    A thread is named by its own name, its anchor's name or its number. A perk is named by
    its name or its number, as the perk list prints them. A refund is never allowed during a
    scene. Moving a thread to another facet costs gold.
    """

    key = "threads"
    aliases = ["thread"]
    locks = "cmd:all()"
    help_category = "Magic"
    forms = (
        Form("", ListThreadsAction),
        Form("", ListThreadsAction, sub_verb="list"),
        Form("<thread>", ThreadPerkListingAction, sub_verb="perks"),
        Form("<thread> to <facet>", MoveThreadAction, sub_verb="move"),
        Form("buy <thread>=<perk> [name=<custom_name>]", BuyThreadPerkAction, sub_verb="perk"),
        Form("refund <thread>=<holding>", RefundThreadPerkAction, sub_verb="perk"),
        Form(
            "rename <thread>=<holding> name=<custom_name>",
            RenameThreadPerkAction,
            sub_verb="perk",
        ),
    )
