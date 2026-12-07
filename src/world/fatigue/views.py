"""Fatigue system API views."""

from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from actions.definitions.fatigue import RestAction
from world.roster.services.selection import selected_character


class RestView(APIView):
    """Rest command: spend action points to wipe fatigue (#5381)."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        current_character = selected_character(request.user)
        if not current_character:
            return Response(
                {"detail": "No active character."},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = RestAction().run(actor=current_character)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": result.message})
