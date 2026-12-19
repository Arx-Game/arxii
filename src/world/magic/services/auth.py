"""Which character sheet a magic API request acts as, or is about.

A request names a character in one of two ways (#5593):

* **The acting character**, the one this browser tab plays. The request names no
  parameter for it; the view reads ``view.acting_persona`` (``ActingPersonaMixin``)
  and ``acting_sheet`` turns that into the sheet.
* **A character the page is about**, such as the character sheet page showing
  another of the player's own characters. The request carries
  ``?character_sheet=<id>``, the view lists ``MayPlayCatalogSheet`` in its permission
  classes (which refuses a character the requester may not play), and ``named_sheet``
  reads the row.

Kept out of ``views.py`` so serializers can import them without a circular
dependency (serializers -> views -> serializers).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from web.api.permissions import query_character_sheet_id
from world.character_sheets.models import CharacterSheet

if TYPE_CHECKING:
    from web.api.mixins import ActingPersonaMixin

# Error message: a module constant keeps tests stable and satisfies STRING_LITERAL.
_ERR_NO_ACTIVE_SHEET = "No active character sheet for this account."


def acting_sheet(view: ActingPersonaMixin) -> CharacterSheet:
    """The sheet of the character this request acts as.

    Raises ``PermissionDenied`` when the request acts as no character (a signed-out
    request, or an account that plays none).
    """
    persona = view.acting_persona
    if persona is None:
        raise PermissionDenied(_ERR_NO_ACTIVE_SHEET)
    return persona.character_sheet


def named_sheet(request: Request) -> CharacterSheet:
    """The sheet the request is about: the row ``?character_sheet=<id>`` names.

    The view must list ``MayPlayCatalogSheet``, which has already refused a malformed
    id (400) and a character the requester may not play (404) by the time this runs.
    """
    return get_object_or_404(CharacterSheet, pk=query_character_sheet_id(request))
