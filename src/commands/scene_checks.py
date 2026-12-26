"""Telnet face of scene check invocation (#3295): self-checks, GM calls, proposals.

``check`` (player-facing) covers discovery, self-invocation, answering or declining a GM's call,
and proposing a new catalog entry. ``check call`` (GM-gated) covers the call itself. Each verb is
a form over one thin action in ``actions/definitions/scene_checks.py``; catalog-only resolution
lives in ``world.checks.catalog_invocation``, never here.
"""

from __future__ import annotations

from actions.definitions.scene_checks import (
    AnswerCallAction,
    CallCatalogCheckAction,
    DeclineCallAction,
    ListCatalogChecksAction,
    ProposeCatalogCheckAction,
    RollCatalogCheckAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCheck(ArxCommand):
    """Roll a catalog check on yourself, or manage the catalog and proposal pipeline.

    `check` or `check find <term>` lists the catalog. `check <name> [band=<band>]` rolls one on
    yourself, and `invoke=<being>` with `line=<words>` calls on a being's favor with it. Bands are
    trivial, easy, normal, hard, daunting and harrowing, and the band is normal when you leave it
    out. `check answer <call>` answers a GM's call for a check and takes the same `invoke=` and
    `line=`, `check decline <call>` declines one. Every check is an authored catalog entry, so
    there is no freeform stat, skill or difficulty roll. If the catalog lacks one, `check propose
    <name> intent=<what it is for>` sends it to staff.
    """

    key = "check"
    locks = "cmd:all()"
    help_category = "General"
    forms = (
        Form("", ListCatalogChecksAction),
        Form("<term>", ListCatalogChecksAction, sub_verb="find"),
        Form("<proposal> [intent=<intent>]", ProposeCatalogCheckAction, sub_verb="propose"),
        Form("<call> [invoke=<invoke>] [line=<line>]", AnswerCallAction, sub_verb="answer"),
        Form("<call>", DeclineCallAction, sub_verb="decline"),
        Form("<check> [invoke=<invoke>] [line=<line>]", RollCatalogCheckAction),
    )


class CmdCallCheck(ArxCommand):
    """Call for a catalog check from one or more characters who are here.

    `check call <name>=<person>,<person> [band=<band>]` needs Junior GM trust or higher. Each
    person named gets a prompt the room can see and answers or declines it themselves with
    `check answer` or `check decline`.
    """

    key = "check call"
    locks = "cmd:all()"
    help_category = "GM"
    forms = (Form("<check>=<targets>", CallCatalogCheckAction),)
