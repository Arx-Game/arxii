"""Telnet face of the underworld crown (#4061 slice 2).

The web is the primary face; this is the compatibility surface over the same
actions (``show_crown``, ``call_crown_vote``, ``cast_crown_vote``): bare ``crown`` shows who
wears the crown, the open bid and your vote, ``crown bid <family>`` calls the vote in your
family's name (leaders only), and ``crown vote for|against`` casts your vote on the open bid.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.crown import CallCrownVoteAction, CastCrownVoteAction, ShowCrownAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCrown(ArxCommand):
    """See who wears the city's crown, bid for it, or vote on an open bid."""

    key = "crown"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    forms = (
        Form("", ShowCrownAction),
        Form("<organization>", CallCrownVoteAction, sub_verb="bid"),
        Form("<side>", CastCrownVoteAction, sub_verb="vote"),
    )
