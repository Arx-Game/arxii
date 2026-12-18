"""
Shared mixins for API views.

These mixins provide common functionality needed across multiple API endpoints
without creating import dependencies on domain-specific modules like typeclasses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia.objects.models import ObjectDB
from rest_framework.request import Request

if TYPE_CHECKING:
    from typeclasses.characters import Character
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
        if not raw_id:
            character = selected_character(user)
            if character is None:
                return None
            return active_persona_for_sheet(character.sheet_data)
        # ASCII digits only: "²" passes ``isdigit`` and ``int`` refuses it.
        character_id = int(raw_id) if raw_id.isascii() and raw_id.isdigit() else None
        entry = next(
            (
                owned
                for owned in user.get_available_roster_entries()
                if owned.character_sheet_id == character_id
            ),
            None,
        )
        if entry is None:
            raise PermissionDenied(SelectionError.user_message)
        return active_persona_for_sheet(entry.character_sheet)


class CharacterContextMixin:
    """
    Mixin providing header-based character context for web-first API views.

    Web clients send X-Character-ID header to specify which character they're
    playing. This mixin validates ownership via the roster system.

    Usage in frontend:
        - On login/character selection, store active character ID
        - Include header with each API request: X-Character-ID: 123
        - Different tabs can use different character IDs

    Why this is centralized:
        - Avoids duplicating this logic across goals, conditions, and future views
        - Keeps domain type imports (Character) behind TYPE_CHECKING guard
        - Views get character context without importing typeclasses
    """

    def _get_character(self, request: Request) -> Character | None:
        """
        Get the character specified in the request header.

        Validates that the authenticated user has access to the character
        through the roster system's tenure mechanism.

        Returns:
            Character if valid and owned, None otherwise.

        Note:
            Return type is annotated as Character for type checking, but at
            runtime this works with any ObjectDB instance. The type hint is
            only evaluated during static analysis (TYPE_CHECKING guard).
        """
        character_id = request.headers.get("X-Character-ID")
        if not character_id:
            return None

        try:
            character_id = int(character_id)
        except (ValueError, TypeError):
            return None

        # Validate character ownership via roster system
        # request.user.get_available_characters() returns Character instances
        available = request.user.get_available_characters()
        for character in available:
            if character.id == character_id:
                return character

        return None

    def _get_character_by_id(self, character_id: int) -> ObjectDB | None:
        """
        Get a character by ID without ownership validation.

        Use this for viewing other characters' public data (e.g., roster viewing).

        Args:
            character_id: The character's database ID.

        Returns:
            ObjectDB instance if found, None otherwise.
        """
        try:
            return ObjectDB.objects.get(id=character_id)
        except ObjectDB.DoesNotExist:
            return None
