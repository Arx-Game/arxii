"""Public read-only patch notes endpoint (#6241)."""

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from web.api.serializers import PatchNoteSerializer
from web.patch_notes import patch_notes


class PatchNotesAPIView(APIView):
    """Return what each released version changed for players, newest first."""

    permission_classes = [AllowAny]

    @extend_schema(responses=PatchNoteSerializer(many=True))
    def get(self, request: Request) -> Response:
        notes = patch_notes()
        if notes is None:
            return Response(
                {"detail": "Patch notes are not available right now."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(PatchNoteSerializer(notes, many=True).data)
