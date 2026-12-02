"""Shared actor-resolution mixin for magic-app puppet-gated viewsets.

Extracted from ``SanctumViewSet`` (#1497) so any web viewset that dispatches
through ``action.run()`` on behalf of the requesting user's active puppet can
reuse the same resolution logic (#1728).
"""

from __future__ import annotations

from django.core.exceptions import ObjectDoesNotExist


class PuppetActorMixin:
    """Resolve the caller's selected character, verifying sheet ownership."""

    def _resolve_actor(self, request):
        """Return the caller's selected character if they play its sheet now.

        Mirrors ``world.relationships.views.CharacterRelationshipViewSet._resolve_actor``.
        Returns the ObjectDB character (puppet) or ``None`` when resolution
        fails — caller should respond with HTTP 400.
        """
        from web.api.permissions import account_may_play  # noqa: PLC0415
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        actor = character_for_request(request, entry_id=None)
        if actor is None:
            return None
        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return None
        # Ownership is the current tenure, not a live login: ``db_account`` is cleared
        # when nobody is puppeting the character (#5288).
        if not account_may_play(request.user, sheet.pk):
            return None
        return actor
