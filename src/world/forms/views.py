from http import HTTPMethod
from typing import Any

from django.db.models import Prefetch
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from world.forms.filters import BuildFilterSet
from world.forms.models import (
    AlternateSelf,
    Build,
    CharacterForm,
    CharacterFormValue,
    FormTrait,
)
from world.forms.serializers import (
    ActiveAlternateSelfResultSerializer,
    AlternateSelfSerializer,
    ApparentFormSerializer,
    BuildSerializer,
    CharacterFormSerializer,
    FormTraitSerializer,
    HeightBandSerializer,
    ShiftFormRequestSerializer,
)
from world.forms.services import get_apparent_form, get_cg_height_bands
from world.roster.services.selection import selected_character
from world.scenes.serializers import FacePortraitBodySerializer


class FormTraitViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for browsing form trait definitions."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = FormTrait.objects.all()
    serializer_class = FormTraitSerializer
    permission_classes = [IsAuthenticated]


class CharacterFormViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for viewing a character's forms."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CharacterFormSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """Filter to forms belonging to the user's selected character."""
        if not self.request.user.is_authenticated:
            return CharacterForm.objects.none()
        # The selected character's forms (#5288: db_account is empty for a character
        # nobody is logged in as)
        character = selected_character(self.request.user)
        if character is None:
            return CharacterForm.objects.none()
        return (
            CharacterForm.objects.filter(character_id=character.pk)
            .select_related("character")
            .prefetch_related(
                Prefetch(
                    "values",
                    queryset=CharacterFormValue.objects.select_related("trait", "option"),
                    to_attr="cached_values",
                ),
            )
        )

    @action(detail=False, methods=["get"])
    def apparent(self, request):
        """Get the apparent form for the user's active character."""
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        character = character_for_request(request, entry_id=None)
        if not character:
            return Response({"detail": "No active character"}, status=400)

        apparent = get_apparent_form(character)
        serializer = ApparentFormSerializer(apparent)
        return Response(serializer.data)


class HeightBandViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for browsing height bands in character creation."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = HeightBandSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """Return the CG-selectable bands, for staff too.

        The draft only accepts a selectable band (``height_band_id``'s queryset), so
        listing the rest to staff offered choices that failed when picked.
        """
        return get_cg_height_bands()


class BuildViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for browsing builds in character creation."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = BuildSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = BuildFilterSet
    queryset = Build.objects.all()  # BuildFilterSet keeps only selectable rows by default


class AlternateSelfPagination(PageNumberPagination):
    """Pagination for alternate-selves list."""

    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


class AlternateSelfViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Read + actions over a character's alternate selves (#1111 slice 4).

    Mirrors ``PersonaViewSet``: list the caller's own alt-self grants, then expose
    player-facing mutators that dispatch through ``dispatch_player_action`` so the web
    and telnet share one ``action.run()`` seam.
    """

    serializer_class = AlternateSelfSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = {"character": ["exact"]}
    pagination_class = AlternateSelfPagination
    permission_classes = [IsAuthenticated]

    def get_serializer_context(self) -> dict[str, Any]:
        """Add the caller's active alternate-self id, resolved once for the page.

        ``AlternateSelfSerializer.is_active`` compares every row against it. It is
        one fact about this request, so the view resolves it and passes it in
        (ADR-0260) instead of the serializer resolving it on the first row and
        keeping it on itself.
        """
        context = super().get_serializer_context()
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        character = character_for_request(self.request, entry_id=None)
        sheet = character.character_sheet if character is not None else None
        active = sheet.active_alternate_self_or_none if sheet is not None else None
        context["active_alternate_self_id"] = (
            active.alternate_self_id if active is not None else None
        )
        # What changing back costs under a compulsion (#4802), also one fact per request.
        # Only a worn self carries it, so nothing is looked up when none is worn.
        if active is not None:
            from world.conditions.constants import CompulsionForbidden  # noqa: PLC0415
            from world.conditions.control_loss import compulsion_summary_for  # noqa: PLC0415
            from world.conditions.serializers import serialize_compulsion_summary  # noqa: PLC0415
            from world.conditions.types import CompulsionOption  # noqa: PLC0415

            option = CompulsionOption(
                str(CompulsionForbidden.REVERT_FORM),
                str(CompulsionForbidden.REVERT_FORM.label),
                str(CompulsionForbidden.REVERT_FORM),
            )
            context["compulsion"] = serialize_compulsion_summary(
                compulsion_summary_for(character, [option])
            )
        return context

    def get_queryset(self):
        """Filter to alternate selves belonging to the played character's sheet."""
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        character = character_for_request(self.request, entry_id=None)
        sheet = character.character_sheet if character is not None else None
        queryset = AlternateSelf.objects.select_related(
            "persona", "persona__thumbnail", "thumbnail", "form", "combat_profile"
        ).prefetch_related("techniques")  # noqa: PREFETCH_STRING
        if sheet is not None:
            return queryset.filter(character=sheet).order_by("display_name")
        return queryset.none()

    @extend_schema(
        request={
            "multipart/form-data": FacePortraitBodySerializer,
            "application/json": FacePortraitBodySerializer,
        },
        responses={200: AlternateSelfSerializer},
        tags=["alternate-selves"],
    )
    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        url_path="set-portrait",
        permission_classes=[permissions.IsAuthenticated],
        parser_classes=[JSONParser, MultiPartParser, FormParser],
    )
    def set_portrait(self, request: Request, pk: str | None = None) -> Response:
        """#4889 - pick, upload or remove one of the played character's alternate self's portrait.

        The queryset is limited to the played sheet, so another player's alternate self is a 404.
        """
        from world.scenes.face_services import FaceError, set_face_portrait  # noqa: PLC0415

        alt_self = self.get_object()
        body = FacePortraitBodySerializer(data=request.data, context={"request": request})
        body.is_valid(raise_exception=True)
        data = body.validated_data
        try:
            set_face_portrait(
                alt_self,
                player_data=request.user.player_data,
                media=data.get("media"),
                image_file=data.get("image_file"),
                clear=data["clear"],
            )
        except FaceError as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc
        serializer = self.get_serializer(alt_self)
        return Response(serializer.data)

    @extend_schema(
        request=ShiftFormRequestSerializer,
        responses={200: ActiveAlternateSelfResultSerializer},
        tags=["alternate-selves"],
    )
    @action(
        detail=False,
        methods=[HTTPMethod.POST],
        url_path="shift",
        permission_classes=[permissions.IsAuthenticated],
    )
    def shift(self, request: Request) -> Response:
        """#1111 — assume an alternate self owned by the selected character."""
        body = ShiftFormRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        puppet = character_for_request(request, entry_id=None)
        sheet = puppet.character_sheet if puppet is not None else None
        if puppet is None or sheet is None:
            msg = "You must be playing a character to shift forms."
            raise serializers.ValidationError(msg)

        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key="shift_form")
        result = dispatch_player_action(
            puppet, ref, {"alternate_self_id": body.validated_data["alternate_self_id"]}
        )
        detail = result.detail
        if not detail.success:
            raise serializers.ValidationError(detail.message)
        return Response(
            ActiveAlternateSelfResultSerializer(
                {"active_alternate_self_id": detail.data.get("active_alternate_self_id")}
            ).data
        )

    @extend_schema(
        responses={200: ActiveAlternateSelfResultSerializer},
        tags=["alternate-selves"],
    )
    @action(
        detail=False,
        methods=[HTTPMethod.POST],
        url_path="revert",
        permission_classes=[permissions.IsAuthenticated],
    )
    def revert(self, request: Request) -> Response:
        """#1111 — revert the active alternate self (rolls against a compulsion)."""
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        puppet = character_for_request(request, entry_id=None)
        sheet = puppet.character_sheet if puppet is not None else None
        if puppet is None or sheet is None:
            msg = "You must be playing a character to revert forms."
            raise serializers.ValidationError(msg)

        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key="revert_form")
        result = dispatch_player_action(puppet, ref, {})
        detail = result.detail
        if not detail.success:
            raise serializers.ValidationError(detail.message)
        return Response(
            ActiveAlternateSelfResultSerializer(
                {"active_alternate_self_id": detail.data.get("active_alternate_self_id")}
            ).data
        )
