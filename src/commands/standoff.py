"""Standoff telnet command: the ``standoff <subverb>`` namespace (#4145).

Each verb is a form of the command, read by the shared parser, and reaches its standoff
registry action through the shared ``dispatch_player_action`` seam, the same path the web uses.
A group, approach, terms, drive or angle typed by the player is found by the action's inputs
(``actions.definitions.standoff_inputs``), scoped to the caller's own standoff; nothing is
designated by name in code.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.definitions.standoff import (
    StandoffCauseAction,
    StandoffDriveAction,
    StandoffDropDriveAction,
    StandoffFightAction,
    StandoffOptInAction,
    StandoffOptOutAction,
    StandoffPressAction,
    StandoffProfileShowAction,
    StandoffReadAction,
    StandoffShareAngleAction,
    StandoffSummaryAction,
    StandoffTermsAction,
)
from actions.types import ActionResult
from commands.command import DispatchCommand
from commands.syntax.forms import Form

if TYPE_CHECKING:
    from actions.types import DispatchResult

_DISPLAY_WORD = "display"


class CmdStandoff(DispatchCommand):
    """Act in a standoff before a fight begins.

    Bare `standoff` shows the groups here, your angles and what you can do. A group, approach,
    terms, drive or angle is named by its name or its number. `display` casts a technique as a
    display of power; `/soulfray` accepts the Soulfray risk, as on `cast`. `profile` is your own
    drives, cause and consent; a drive is set with `strength=minor`, `major` or `defining`.
    """

    key = "standoff"
    locks = "cmd:all()"
    forms = (
        Form("", StandoffSummaryAction),
        Form("<group> [about <focus>]", StandoffReadAction, sub_verb="read"),
        Form("<approach> on <group>", StandoffPressAction, sub_verb="press"),
        Form("<technique> on <group>", StandoffPressAction, sub_verb=_DISPLAY_WORD),
        Form("<terms> to <group>", StandoffTermsAction, sub_verb="terms"),
        Form("", StandoffFightAction, sub_verb="fight"),
        Form("<angle> about <group>", StandoffShareAngleAction, sub_verb="share"),
        Form("", StandoffProfileShowAction, sub_verb="profile"),
        Form("optin", StandoffOptInAction, sub_verb="profile"),
        Form("optout", StandoffOptOutAction, sub_verb="profile"),
        Form("cause <cause>", StandoffCauseAction, sub_verb="profile"),
        Form("drive <drive>", StandoffDriveAction, sub_verb="profile"),
        Form("drop <drive>", StandoffDropDriveAction, sub_verb="profile"),
    )

    def _report_form_result(self, result: DispatchResult) -> None:
        """The action's message; a display stopped at Soulfray also says how to accept."""
        super()._report_form_result(result)
        detail = result.detail
        if isinstance(detail, ActionResult) and detail.data.get("soulfray_warning"):
            typed = (self.args or "").strip()
            if typed.split(maxsplit=1)[0:1] != [_DISPLAY_WORD]:
                typed = f"{_DISPLAY_WORD} {typed}"
            self.msg(f"Type |wstandoff/soulfray {typed}|n to accept the risk.")
