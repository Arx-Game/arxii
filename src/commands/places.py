"""Places telnet command — the ``places`` namespace (#1866).

Bare ``places`` lists active Places in the caller's current room. ``places
join <name>`` finds a Place by name scoped to the caller's room (telnet
has no pk to reference, and joining a Place elsewhere makes no spatial
sense). ``places leave`` leaves whichever Place the caller's active persona
currently occupies.
"""

from __future__ import annotations

from actions.definitions.places import JoinPlaceAction, LeavePlaceAction, ListPlacesAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPlaces(ArxCommand):
    """Join or leave a Place, a named sub-location within your current room."""

    key = "places"
    locks = "cmd:all()"
    forms = (
        Form("", ListPlacesAction),
        Form("<place>", JoinPlaceAction, sub_verb="join"),
        Form("", LeavePlaceAction, sub_verb="leave"),
    )
