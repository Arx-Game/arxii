"""Telnet domain-management namespace command (#2239).

One ``domain`` command reads a leading sub-verb through its forms and reaches the in-play
domain actions (holding, improve, appoint, vacate, transfer) and the read-only listings
(list, offices, stature). No business logic lives here; authorization is checked in the
actions.
"""

from __future__ import annotations

from actions.definitions.domains import (
    AddDomainHoldingAction,
    AppointDomainOfficeAction,
    ListDomainsAction,
    ShowDomainOfficesAction,
    ShowDomainStatureAction,
    StartDomainImprovementAction,
    TransferFoodAction,
    VacateDomainOfficeAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_HOLDING = "[kind=<kind>] [name=<name>]"
_APPOINT = "to <holder> [title=<title>] [check=<check>]"


class CmdDomain(ArxCommand):
    """Run one of your house's domains.

    ``holding``, ``improve`` and ``transfer`` require house leadership OR the
    domain-steward office; ``appoint`` and ``vacate`` require leadership; ``offices`` and
    ``stature`` are read-only for anyone who runs the domain. Omit the domain when you run
    exactly one. ``holding`` takes the kind of holding with ``kind=`` and an optional
    ``name=``; ``improve`` takes the ``cost`` and, optionally, the ``gross`` and
    ``prosperity`` it adds and the ``holding`` it improves; ``transfer`` moves food ``to``
    another domain.
    """

    key = "domain"
    locks = "cmd:all()"
    forms = (
        Form("", ListDomainsAction),
        Form("", ListDomainsAction, sub_verb="list"),
        Form("<domain>", ShowDomainOfficesAction, sub_verb="offices"),
        Form("", ShowDomainOfficesAction, sub_verb="offices"),
        Form(f"<domain> {_HOLDING}", AddDomainHoldingAction, sub_verb="holding"),
        Form(_HOLDING, AddDomainHoldingAction, sub_verb="holding"),
        Form("<domain> [holding=<holding>]", StartDomainImprovementAction, sub_verb="improve"),
        Form("[holding=<holding>]", StartDomainImprovementAction, sub_verb="improve"),
        Form(f"<domain> {_APPOINT}", AppointDomainOfficeAction, sub_verb="appoint"),
        Form(_APPOINT, AppointDomainOfficeAction, sub_verb="appoint"),
        Form("<domain>", VacateDomainOfficeAction, sub_verb="vacate"),
        Form("", VacateDomainOfficeAction, sub_verb="vacate"),
        Form("<source> to <destination>", TransferFoodAction, sub_verb="transfer"),
        Form("to <destination>", TransferFoodAction, sub_verb="transfer"),
        Form("<domain>", ShowDomainStatureAction, sub_verb="stature"),
        Form("", ShowDomainStatureAction, sub_verb="stature"),
    )
