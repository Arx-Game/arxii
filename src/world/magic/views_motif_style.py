"""Motif style-binding API views (#2030).

Web DRF surface over the Motif style-binding Actions (Task 2). Both telnet
(``commands/motif.py``) and the web converge on ``action.run()``, as the
other Actor-mixin viewsets do.
"""

from __future__ import annotations

from typing import Any

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from actions.definitions.motif_facet import BindMotifFacetAction, UnbindMotifFacetAction
from actions.definitions.motif_style import (
    BindMotifStyleAction,
    ListMotifStylesAction,
    UnbindMotifStyleAction,
)
from web.api.mixins import ActingPersonaMixin
from world.items.models import Style
from world.magic.models import Facet, Resonance
from world.magic.serializers_motif_style import (
    MotifFacetBindSerializer,
    MotifStyleBindSerializer,
    MotifStyleUnbindSerializer,
)

#: Error detail returned when the request has no active character to act as.
NO_ACTIVE_CHARACTER_DETAIL = "No active character."
#: Error detail when the given style_id doesn't resolve to a catalog row.
STYLE_NOT_FOUND_DETAIL = "No such style."
#: Error detail when the given resonance_id doesn't resolve to a catalog row.
RESONANCE_NOT_FOUND_DETAIL = "No such resonance."
#: Error detail when the given facet_id doesn't resolve to a vocabulary row.
FACET_NOT_FOUND_DETAIL = "No such facet."


class MotifStyleViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """List, bind, and unbind the acting character's Motif style bindings and facets.

    ``list`` runs :class:`ListMotifStylesAction` (styles and facets, #5021).
    ``bind-facet``/``unbind-facet`` resolve the ``Facet`` and ``Resonance`` rows and
    dispatch :class:`BindMotifFacetAction` / :class:`UnbindMotifFacetAction`.
    ``bind``/``unbind`` resolve
    the ``Style`` (and, for ``bind``, the ``Resonance``) catalog rows, then
    dispatch :class:`BindMotifStyleAction` / :class:`UnbindMotifStyleAction`.

    Character scoping (#2030 review fix, #5593): the acting character is the
    ``X-Character-ID`` header's character, validated as one the account can
    control by ``ActingPersonaMixin``, so viewing a non-puppeted alt's sheet
    reads/writes that alt's bindings. A header naming a character the account
    doesn't control is refused (403) rather than falling back to another
    character. No header at all acts as the account's saved selection.
    """

    permission_classes = [IsAuthenticated]

    def _resolve_scoped_actor(self, request: Any) -> tuple[Any, Response | None]:
        """Resolve the acting character for this request.

        Returns ``(actor, None)`` on success or ``(None, error_response)`` when the
        request acts as no character (400).
        """
        persona = self.acting_persona
        if persona is None:
            return None, Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        return persona.character_sheet.character, None

    def list(self, request: Any) -> Response:
        actor, error = self._resolve_scoped_actor(request)
        if error is not None:
            return error
        result = ListMotifStylesAction().run(actor=actor)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=False, methods=["post"], url_path="bind")
    def bind(self, request: Any) -> Response:
        serializer = MotifStyleBindSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor, error = self._resolve_scoped_actor(request)
        if error is not None:
            return error
        try:
            style = Style.objects.get(pk=serializer.validated_data["style_id"])
        except Style.DoesNotExist:
            return Response({"detail": STYLE_NOT_FOUND_DETAIL}, status=status.HTTP_400_BAD_REQUEST)
        try:
            resonance = Resonance.objects.get(pk=serializer.validated_data["resonance_id"])
        except Resonance.DoesNotExist:
            return Response(
                {"detail": RESONANCE_NOT_FOUND_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        result = BindMotifStyleAction().run(actor=actor, style=style, resonance=resonance)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=False, methods=["post"], url_path="unbind")
    def unbind(self, request: Any) -> Response:
        serializer = MotifStyleUnbindSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor, error = self._resolve_scoped_actor(request)
        if error is not None:
            return error
        try:
            style = Style.objects.get(pk=serializer.validated_data["style_id"])
        except Style.DoesNotExist:
            return Response({"detail": STYLE_NOT_FOUND_DETAIL}, status=status.HTTP_400_BAD_REQUEST)
        result = UnbindMotifStyleAction().run(actor=actor, style=style)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    def _facet_and_resonance(self, request: Any) -> tuple[Any, Any, Response | None]:
        serializer = MotifFacetBindSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        facet = Facet.objects.filter(pk=serializer.validated_data["facet_id"]).first()
        if facet is None:
            return (
                None,
                None,
                Response({"detail": FACET_NOT_FOUND_DETAIL}, status=status.HTTP_400_BAD_REQUEST),
            )
        resonance = Resonance.objects.filter(pk=serializer.validated_data["resonance_id"]).first()
        if resonance is None:
            return (
                None,
                None,
                Response(
                    {"detail": RESONANCE_NOT_FOUND_DETAIL}, status=status.HTTP_400_BAD_REQUEST
                ),
            )
        return facet, resonance, None

    def _run_facet_action(self, request: Any, action_cls: type) -> Response:
        facet, resonance, error = self._facet_and_resonance(request)
        if error is not None:
            return error
        actor, error = self._resolve_scoped_actor(request)
        if error is not None:
            return error
        result = action_cls().run(actor=actor, facet=facet, resonance=resonance)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=False, methods=["post"], url_path="bind-facet")
    def bind_facet(self, request: Any) -> Response:
        """Tie a facet to one of the acting character's claimed resonances (#5021)."""
        return self._run_facet_action(request, BindMotifFacetAction)

    @action(detail=False, methods=["post"], url_path="unbind-facet")
    def unbind_facet(self, request: Any) -> Response:
        """Untie a facet from one of the acting character's resonances (#5021)."""
        return self._run_facet_action(request, UnbindMotifFacetAction)
