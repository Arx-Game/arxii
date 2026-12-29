"""Views for the actions API."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from evennia.objects.models import ObjectDB
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from actions.errors import ActionDispatchError
from actions.inputs.shapes import PersonSeen
from actions.persona_menu import build_persona_menu
from actions.player_interface import dispatch_player_action, get_player_actions
from actions.serializers import (
    DispatchActionSerializer,
    DispatchResultSerializer,
    PersonaMenuSerializer,
    PersonHereSerializer,
    PlayerActionSerializer,
)
from actions.target_resolution import named_by_face
from actions.types import PlayerAction
from web.api.permissions import IsCharacterOwner
from world.checks.display import attach_template_cards
from world.scenes.block_services import characters_hidden_from


def _character_or_404(character_id: int) -> ObjectDB:
    """The character the URL names, through the identity map: a loaded one costs no query
    (#5403). ``get_object_or_404`` builds a queryset and would always query."""
    try:
        return ObjectDB.objects.get(pk=character_id)
    except ObjectDB.DoesNotExist as exc:
        raise Http404 from exc


class ActionsPagination(PageNumberPagination):
    """Standard pagination for actions endpoints."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class AvailableActionsView(ListAPIView):
    """Available actions for a character — merged challenge + combat backends.

    Returns all PlayerAction descriptors available to the character right now.
    Recomputed on every request; no caching.
    """

    serializer_class = PlayerActionSerializer
    permission_classes = [IsAuthenticated, IsCharacterOwner]
    pagination_class = ActionsPagination

    def get_queryset(self) -> list[PlayerAction]:
        character = _character_or_404(self.kwargs["character_id"])
        actions = named_by_face(character, get_player_actions(character))
        attach_template_cards(character, actions)
        return actions


class PeopleHereView(APIView):
    """The people this character can see here, by the face each wears (#5350).

    The scene picker's list for a target. It is the list ``PersonSeen`` offers, the one rule a
    typed name and a sent id are read by, so a concealed character is absent and a face is
    never the real name of a character the viewer may not know. Neither player in a block is
    offered the other (ADR-6074). Bounded by the room.
    """

    permission_classes = [IsAuthenticated, IsCharacterOwner]

    @extend_schema(responses={200: PersonHereSerializer(many=True)})
    def get(self, request: Request, character_id: int) -> Response:
        character = _character_or_404(character_id)
        shape = PersonSeen()
        people = shape.offered(character, {}) or []
        blocked = characters_hidden_from(character.account, [person.character for person in people])
        rows = [
            {"persona_id": person.persona.pk, "name": shape.label(person)}
            for person in people
            if person.character.pk not in blocked
        ]
        return Response(PersonHereSerializer(rows, many=True).data)


class PersonaMenuView(APIView):
    """The persona menu (#4030): what this character can do to one persona, and why not.

    A single bounded read that wraps no model's CRUD, so it is an ``APIView``; the
    ViewSet filter/pagination rules have no queryset to apply to.
    """

    permission_classes = [IsAuthenticated, IsCharacterOwner]

    @extend_schema(responses={200: PersonaMenuSerializer})
    def get(self, request: Request, character_id: int, persona_id: int) -> Response:
        from world.scenes.models import Persona  # noqa: PLC0415

        character = _character_or_404(character_id)
        persona = get_object_or_404(
            Persona.objects.select_related("character_sheet__character"), pk=persona_id
        )
        return Response(PersonaMenuSerializer(build_persona_menu(character, persona)).data)


class DispatchActionView(APIView):
    """Dispatch a player action — the unified 'do the thing' surface.

    POST ``{ref: {...}, kwargs: {...}}`` to execute an action for the character.
    The ref is validated by ``DispatchActionSerializer`` (which constructs an
    ``ActionRef`` and enforces backend↔id constraints).  The validated ref is
    then passed to ``dispatch_player_action`` which validates it against the
    character's current availability (stale/forged-ref safety) and routes to
    the appropriate backend.

    ``ActionDispatchError`` from ``dispatch_player_action`` is caught here and
    surfaced as a 400 with ``exc.user_message`` — mirroring the ``resolve_round``
    view pattern (the only sanctioned typed-error→user_message boundary handler).
    Input-shape validation lives entirely in ``DispatchActionSerializer``; this
    view never inspects ``request.data`` directly.
    """

    permission_classes = [IsAuthenticated, IsCharacterOwner]

    def post(self, request: Request, character_id: int) -> Response:
        """Dispatch the given action ref for character_id."""
        character = _character_or_404(character_id)

        serializer = DispatchActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        ref = serializer.validated_data["ref"]
        kwargs = serializer.validated_data["kwargs"]

        try:
            result = dispatch_player_action(character, ref, kwargs)
        except ActionDispatchError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)

        return Response(DispatchResultSerializer(result).data, status=status.HTTP_200_OK)
