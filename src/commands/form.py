"""Form (alternate self) telnet namespace command (#1111 slice 4).

A single ``form`` command lists the caller's alternate selves (bare ``form`` or
``form list``), shifts into one (``form shift <name>``), or reverts to the true self
(``form revert``). Each reads its line through its forms and reaches the REGISTRY
``list_alternate_selves``, ``shift_form`` and ``revert_form`` actions, the same ones the web
form dispatcher uses.
"""

from __future__ import annotations

from actions.definitions.forms import ListAlternateSelvesAction, RevertFormAction, ShiftFormAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdForm(ArxCommand):
    """List, shift into, or revert your alternate selves.

    ``form`` and ``form list`` list your alternate selves and mark the active one;
    ``form shift`` assumes the one you name, and ``form revert`` reverts to your true self.
    """

    key = "form"
    aliases = []
    locks = "cmd:all()"
    action = ListAlternateSelvesAction()
    forms = (
        Form("", ListAlternateSelvesAction),
        Form("", ListAlternateSelvesAction, sub_verb="list"),
        Form("<alternate_self>", ShiftFormAction, sub_verb="shift"),
        Form("", RevertFormAction, sub_verb="revert"),
    )
