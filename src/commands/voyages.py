"""Telnet `voyage` command (#1855) — reads each line through its form and reaches the voyage
actions (``actions/definitions/voyages.py``)."""

from __future__ import annotations

from actions.definitions.voyages import (
    AbandonVoyageAction,
    AcceptVoyageInviteAction,
    AdvanceLegAction,
    CompleteVoyageAction,
    DeclineVoyageInviteAction,
    DepartVoyageAction,
    InviteToVoyageAction,
    SetVoyageMethodAction,
    StartVoyageAction,
    VoyageStatusAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdVoyage(ArxCommand):
    """Overworld travel / voyages.

    ``voyage <destination>`` starts a voyage to a named hub, by the travel method you chose with
    ``voyage method`` or else the default one. An invitation is named by the number the status
    listing prints. ``advance`` moves to the next hub, ``arrive`` fast-forwards to the
    destination and ``stop`` abandons the voyage at the hub you are at.
    """

    key = "voyage"
    aliases = ["voyages"]
    help_category = "Travel"
    forms = (
        Form("<method>", SetVoyageMethodAction, sub_verb="method"),
        Form("<target>", InviteToVoyageAction, sub_verb="invite"),
        Form("<invite>", AcceptVoyageInviteAction, sub_verb="accept"),
        Form("<invite>", DeclineVoyageInviteAction, sub_verb="decline"),
        Form("", DepartVoyageAction, sub_verb="depart"),
        Form("", AdvanceLegAction, sub_verb="advance"),
        Form("", CompleteVoyageAction, sub_verb="arrive"),
        Form("", AbandonVoyageAction, sub_verb="stop"),
        Form("", VoyageStatusAction, sub_verb="status"),
        Form("<destination>", StartVoyageAction),
    )
