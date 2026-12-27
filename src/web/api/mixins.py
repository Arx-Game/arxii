"""
Shared mixins for API views.

These mixins provide common functionality needed across multiple API endpoints
without creating import dependencies on domain-specific modules like typeclasses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rest_framework.request import Request

from web.api.permissions import acting_entry

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona

#: The header a browser tab names its character in. ``apiFetch`` sets it on every request.
ACTING_CHARACTER_HEADER = "X-Character-ID"


class ActingPersonaMixin:
    """A view that acts as a character reads ``self.acting_persona`` (#5593).

    One account plays several characters at once, one per browser tab, so the account
    alone does not say who a request acts as. The tab names its character in the
    ``X-Character-ID`` header, and this property is the one place that reads it:

    - With the header, the character must be one the account can control now
      (``Account.get_available_roster_entries``, the list the character picker shows).
      Anything else is refused with one fixed message, the same for another player's
      character, an id that names nothing and a malformed id.
    - With no header, the request acts as the account's saved selection
      (``selected_character``), which is how a tab with no identity yet behaves (ADR-0302).
    - A signed-out request, and an account that plays no character, have none.

    The answer is the face the character presents now (``active_persona_for_sheet``); the
    sheet is ``acting_persona.character_sheet``. Every step reads rows already cached on
    the account or in the identity map, so the property keeps no memo of its own
    (ADR-0260). A permission class reads ``view.acting_persona``; a serializer reads it
    from the view in its context.
    """

    request: Request

    @property
    def acting_persona(self) -> Persona | None:
        from rest_framework.exceptions import PermissionDenied  # noqa: PLC0415

        from world.roster.services.selection import (  # noqa: PLC0415
            SelectionError,
            selected_character,
        )
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        user = self.request.user
        if not user.is_authenticated:
            return None
        raw_id = self.request.headers.get(ACTING_CHARACTER_HEADER, "")
        if raw_id:
            # ASCII digits only: "²" passes ``isdigit`` and ``int`` refuses it.
            character_id = int(raw_id) if raw_id.isascii() and raw_id.isdigit() else None
        else:
            character = selected_character(user)
            if character is None:
                return None
            character_id = character.pk
        entry = acting_entry(user, character_id)
        if entry is not None:
            return active_persona_for_sheet(entry.character_sheet)
        if raw_id:
            raise PermissionDenied(SelectionError.user_message)
        # A saved selection the account can no longer act as (a retired character).
        return None


#: What a view that needs an acting character answers when the request has none.
NO_ACTING_CHARACTER = "No active character sheet for this account."


def acting_sheet(view: ActingPersonaMixin) -> CharacterSheet:
    """The sheet of the character this request acts as; a 403 when it acts as none."""
    from rest_framework.exceptions import PermissionDenied  # noqa: PLC0415

    persona = view.acting_persona
    if persona is None:
        raise PermissionDenied(NO_ACTING_CHARACTER)
    return persona.character_sheet


def acting_sheet_ids(view: object) -> set[int]:
    """The sheet pk of the character this request acts as, as a set. Empty for none.

    For a permission or a filter: the account's other characters do not count (#5593), and
    a lent NPC is the borrower's while the loan runs.
    """
    persona = cast(ActingPersonaMixin, view).acting_persona
    return set() if persona is None else {persona.character_sheet_id}
