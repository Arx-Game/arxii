"""Telnet surface for GM-table administration (#1505).

The web/React tables module (`frontend/src/tables/`) is the primary, design-target
admin surface; this is the basic telnet parity layer Apostate asked for. Thin over
the table actions (``actions/definitions/gm_tables.py``) and ``world.gm.services`` — no
business logic here.

Authorization mirrors the web exactly so telnet can't escalate past it:
create / list / members / invite / kick are **table-owner (GM)** operations; archive
and transfer are **staff-only** (the web gates both behind ``IsAdminUser``).
"""

from __future__ import annotations

from actions.definitions.gm_tables import (
    ArchiveGMTableAction,
    CreateGMTableAction,
    InviteToGMTableAction,
    ListGMTableMembersAction,
    ListGMTablesAction,
    RemoveFromGMTableAction,
    TransferGMTableAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGMTable(ArxCommand):
    """Manage your GM tables from telnet (#1505).

    The web tables panel is the primary surface; this is basic parity. Archive
    and transfer are staff-only, matching the web.
    """

    key = "gm table"
    locks = "cmd:all()"
    help_category = "GM"
    forms = (
        Form("", ListGMTablesAction),
        Form("", ListGMTablesAction, sub_verb="list"),
        Form("<name> [description=<description>]", CreateGMTableAction, sub_verb="create"),
        Form("<table>", ListGMTableMembersAction, sub_verb="members"),
        Form("<table>=<persona>", InviteToGMTableAction, sub_verb="invite"),
        Form("<membership>", RemoveFromGMTableAction, sub_verb="kick"),
        Form("<table>", ArchiveGMTableAction, sub_verb="archive"),
        Form("<table>=<gm>", TransferGMTableAction, sub_verb="transfer"),
    )
