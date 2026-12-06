"""The persona and kit disguise details editor over REST (#5403).

A read and a write for one of the acting character's personas, the same for the persona its
worn kit disguise is worn as, and which persona that is. The acting character is the
``X-Character-ID`` header's character when the account plays it, else the account's selected
character. Every id is scoped to that character's sheet by
``world.forms.services.details_editor``; the write goes through the ``edit_details_box``
action.
"""

from __future__ import annotations

from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from actions.definitions.details_box import EditDetailsBoxAction
from core_management.permissions import is_staff_observer
from web.api.mixins import CharacterContextMixin
from world.forms.editor_serializers import (
    DetailsEditorSerializer,
    DetailsEditSerializer,
    KitWornSerializer,
)
from world.forms.services.details_editor import (
    DetailsEditError,
    NoKitDisguiseWorn,
    read_details_editor,
    worn_kit_persona,
)
from world.magic.views_actor import PuppetActorMixin

NO_ACTING_CHARACTER = "No active character."


class _DetailsBoxView(CharacterContextMixin, PuppetActorMixin, APIView):
    """GET and POST of one details editor; ``persona_id`` is None for the worn kit."""

    permission_classes = [IsAuthenticated]

    def _actor_and_sheet(self, request: Request):
        """The acting character and its sheet, or ``(None, None)``."""
        if request.headers.get("X-Character-ID"):
            actor = self._get_character(request)
        else:
            actor = self._resolve_actor(request)
        if actor is None:
            return None, None
        try:
            return actor, actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return None, None

    def _read(self, actor, sheet, persona_id: int | None) -> Response:
        try:
            state = read_details_editor(
                sheet, persona_id=persona_id, all_heights=is_staff_observer(actor)
            )
        except NoKitDisguiseWorn as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_404_NOT_FOUND)
        except DetailsEditError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(DetailsEditorSerializer(state).data)

    def _get(self, request: Request, persona_id: int | None) -> Response:
        actor, sheet = self._actor_and_sheet(request)
        if sheet is None:
            return Response({"detail": NO_ACTING_CHARACTER}, status=status.HTTP_400_BAD_REQUEST)
        return self._read(actor, sheet, persona_id)

    def _post(self, request: Request, persona_id: int | None) -> Response:
        body = DetailsEditSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        actor, sheet = self._actor_and_sheet(request)
        if sheet is None:
            return Response({"detail": NO_ACTING_CHARACTER}, status=status.HTTP_400_BAD_REQUEST)
        result = EditDetailsBoxAction().run(
            actor=actor, persona_id=persona_id, **body.validated_data
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return self._read(actor, sheet, persona_id)


class KitWornView(_DetailsBoxView):
    """Which persona the way back into the kit disguise editor opens, if any."""

    http_method_names = ["get", "options"]

    @extend_schema(responses=KitWornSerializer)
    def get(self, request: Request) -> Response:
        _actor, sheet = self._actor_and_sheet(request)
        if sheet is None:
            return Response({"detail": NO_ACTING_CHARACTER}, status=status.HTTP_400_BAD_REQUEST)
        persona = worn_kit_persona(sheet)
        return Response(
            KitWornSerializer(
                {
                    "persona_id": persona.pk if persona is not None else None,
                    "persona_name": persona.name if persona is not None else "",
                }
            ).data
        )


class PersonaDetailsBoxView(_DetailsBoxView):
    """One of the acting character's non-primary personas."""

    @extend_schema(responses=DetailsEditorSerializer)
    def get(self, request: Request, persona_id: int) -> Response:
        return self._get(request, persona_id)

    @extend_schema(request=DetailsEditSerializer, responses=DetailsEditorSerializer)
    def post(self, request: Request, persona_id: int) -> Response:
        return self._post(request, persona_id)


class KitDetailsBoxView(_DetailsBoxView):
    """The persona the acting character's worn kit is worn as; 404 when there is none."""

    @extend_schema(responses=DetailsEditorSerializer)
    def get(self, request: Request) -> Response:
        return self._get(request, None)

    @extend_schema(request=DetailsEditSerializer, responses=DetailsEditorSerializer)
    def post(self, request: Request) -> Response:
        return self._post(request, None)
