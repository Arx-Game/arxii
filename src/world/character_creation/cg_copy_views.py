"""Staff saves of character creation's headings and paragraphs (#5346).

Players read CG copy through ``CGExplanationsView``, which is open. Everything here is
staff-only, reads included, and nothing here deletes: a row is removed on the admin
page.
"""

from __future__ import annotations

from http import HTTPMethod
from typing import TYPE_CHECKING, cast

from django.core.exceptions import ValidationError as DjangoValidationError
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from world.character_creation.cg_copy import restore_cg_copy, save_cg_copy
from world.character_creation.cg_copy_serializers import (
    CGCopySerializer,
    CGCopyWriteSerializer,
    CGExplanationVersionSerializer,
    RestoreCGCopySerializer,
)
from world.character_creation.filters import CGCopyFilter
from world.character_creation.models import CGExplanation, CGExplanationVersion
from world.help.services import staff_contributor

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from rest_framework.request import Request

_NO_SUCH_VERSION = "That earlier version does not belong to this text."


class CGCopyViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Staff read and save one row of character creation copy, by its key.

    ``PUT`` saves the words for a key and creates the row when the key has none yet.
    There is deliberately no destroy action (owner ruling 2026-11-29).
    """

    queryset = CGExplanation.objects.order_by("key")
    serializer_class = CGCopySerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CGCopyFilter
    lookup_field = "key"
    lookup_value_regex = r"[\w-]+"
    http_method_names = ["get", "put", "post", "head", "options"]

    @extend_schema(request=CGCopyWriteSerializer, responses=CGCopySerializer)
    def update(self, request: Request, key: str = "") -> Response:
        serializer = CGCopyWriteSerializer(data=request.data, context={"key": key})
        serializer.is_valid(raise_exception=True)
        account = cast("AccountDB", request.user)
        try:
            row = save_cg_copy(
                key,
                serializer.validated_data["text"],
                account=account,
                contributor=staff_contributor(account),
                previous_text=serializer.validated_data["previous_text"],
            )
        except DjangoValidationError as exc:
            raise ValidationError({"text": exc.messages}) from exc
        return Response(CGCopySerializer(row).data)

    @extend_schema(responses=CGExplanationVersionSerializer(many=True))
    @action(detail=True, methods=[HTTPMethod.GET], pagination_class=None)
    def versions(self, request: Request, key: str = "") -> Response:
        """The texts this row held before each save, newest first."""
        versions = CGExplanationVersion.objects.filter(explanation__key=key).select_related(
            "saved_by"
        )
        return Response(CGExplanationVersionSerializer(versions, many=True).data)

    @extend_schema(request=RestoreCGCopySerializer, responses=CGCopySerializer)
    @action(detail=True, methods=[HTTPMethod.POST])
    def restore(self, request: Request, key: str = "") -> Response:
        """Put an earlier version back."""
        serializer = RestoreCGCopySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = (
            CGExplanationVersion.objects.filter(
                pk=serializer.validated_data["version"], explanation__key=key
            )
            .select_related("explanation")
            .first()
        )
        if version is None:
            raise ValidationError({"version": _NO_SUCH_VERSION})
        account = cast("AccountDB", request.user)
        row = restore_cg_copy(version, account=account, contributor=staff_contributor(account))
        return Response(CGCopySerializer(row).data)
