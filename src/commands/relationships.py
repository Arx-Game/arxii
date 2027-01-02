"""Tie telnet command: the ``relationship <subverb>`` namespace (#3957 / #1485 / #1537).

Each verb is a form over one thin action (``actions/definitions/relationships.py``), the same
seam the web tie panel uses, plus the telnet-only ``list`` / ``show`` read surfaces and the
ambient ``plus`` / ``neg`` bumps (#1699). The verbs live under the ``relationship`` namespace
rather than as bare top-level keys to avoid exit, channel and alias collisions.

No consent gate: these describe the caller's own side of a tie, they do not compel or provoke
the target's behavior (ADR-0024).

A tie is between faces (#5403). ``declare``, ``plus`` and ``neg`` act on the face of the person
in front of the caller. The other verbs name one of the caller's own ties by the face it is
about, worn now or not.
"""

from __future__ import annotations

from actions.definitions.relationships import (
    AdvanceTieAction,
    BumpTieMinusAction,
    BumpTiePlusAction,
    DeclareTieAction,
    EndTieAction,
    ListTiesAction,
    RevealTieAction,
    SetTieApAction,
    SetTieNoteAction,
    ShiftTieAction,
    ShowTieAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdRelationship(ArxCommand):
    """Record and review your side of a tie with other characters.

    `relationship` lists your ties and `relationship show <who>` details one, named by its name
    or its number. `plus` and `neg` raise or lower your regard for the person in front of you.
    `declare <who>=<type>` names a type on your side of a tie, Private unless you add
    `awareness=public` or `clandestine`. `shift <who>=<type> to=<type>` turns one label into
    another and takes `note=<text>`. `end <who>=<type>` ends a label, and `reveal <who>=<type>
    awareness=<public>` lets more people know of it. `ap <who>=<n>` sets this week's action
    points toward a tie, `advance <who>=<journal entry>` claims the next tier with a capstone
    entry of yours by its number and the XP that `relationship show` lists, and
    `summary <who>=<text>` writes your own paragraph on it.
    """

    key = "relationship"
    takes_switches = True
    aliases = ["relation", "rel"]
    locks = "cmd:all()"
    forms = (
        Form("", ListTiesAction),
        Form("", ListTiesAction, sub_verb="list"),
        Form("<who>", ShowTieAction, sub_verb="show"),
        Form("<who>", BumpTiePlusAction, sub_verb="plus"),
        Form("<who>", BumpTieMinusAction, sub_verb="neg"),
        Form("<who>=<type>", DeclareTieAction, sub_verb="declare"),
        Form("<who>=<type> [to=<to>] [note=<note>]", ShiftTieAction, sub_verb="shift"),
        Form("<who>=<type>", EndTieAction, sub_verb="end"),
        Form("<who>=<type>", RevealTieAction, sub_verb="reveal"),
        Form("<who>=<ap>", SetTieApAction, sub_verb="ap"),
        Form("<who>=<entry>", AdvanceTieAction, sub_verb="advance"),
        Form("<who>=<summary>", SetTieNoteAction, sub_verb="summary"),
    )
