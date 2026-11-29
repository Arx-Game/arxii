"""The help entries API (#5346).

Any signed-in account reads the entries its account may read. Only staff write, and a
write changes words only. Nothing here deletes: an entry is removed on the admin page.
"""

from __future__ import annotations

from http import HTTPMethod
from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from evennia.help.models import HelpEntry
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from world.help.filters import HelpEntryFilter
from world.help.models import HelpHoverText, HelpTextVersion
from world.help.serializers import (
    HelpEntryDetailSerializer,
    HelpEntryListSerializer,
    HelpEntryWriteSerializer,
    HelpTextVersionSerializer,
    RestoreVersionSerializer,
)
from world.help.services import (
    aliases_by_entry,
    readable_help_entries,
    restore_help_text,
    save_help_entry,
    staff_contributor,
)
from world.magic.permissions import IsStaffOrReadOnly

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from rest_framework.request import Request
    from rest_framework.serializers import BaseSerializer

_NO_SUCH_VERSION = "That earlier version does not belong to this entry."
_STAFF_ONLY = [IsAuthenticated, IsAdminUser]


class HelpEntryViewSet(
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.ReadOnlyModelViewSet,
):
    """Read help entries; staff create and change them.

    There is deliberately no destroy action (owner ruling 2026-11-29: nothing is
    deleted from the web). Reads are limited to entries whose Evennia read lock passes
    for the requesting account, the test telnet ``help`` applies.
    """

    serializer_class = HelpEntryListSerializer
    permission_classes = [IsStaffOrReadOnly]
    filter_backends = [DjangoFilterBackend]
    filterset_class = HelpEntryFilter
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self) -> QuerySet[HelpEntry]:
        readable = [entry.pk for entry in readable_help_entries(self.request.user)]
        return HelpEntry.objects.filter(pk__in=readable).order_by("db_help_category", "db_key")

    def get_serializer_class(self) -> type[BaseSerializer]:
        if self.action == "list":
            return HelpEntryListSerializer
        return HelpEntryDetailSerializer

    def _read_context(self, entries: list[HelpEntry]) -> dict[str, Any]:
        ids = [entry.pk for entry in entries]
        hover = dict(HelpHoverText.objects.filter(entry_id__in=ids).values_list("entry_id", "text"))
        return {
            **self.get_serializer_context(),
            "aliases": aliases_by_entry(ids),
            "hover_texts": hover,
        }

    def _detail(self, entry: HelpEntry, *, http_status: int = status.HTTP_200_OK) -> Response:
        data = HelpEntryDetailSerializer(entry, context=self._read_context([entry])).data
        return Response(data, status=http_status)

    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        rows = list(page) if page is not None else list(queryset)
        data = HelpEntryListSerializer(rows, many=True, context=self._read_context(rows)).data
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    def retrieve(self, request: Request, *args: object, **kwargs: object) -> Response:
        return self._detail(self.get_object())

    def _save(self, request: Request, entry: HelpEntry | None) -> HelpEntry:
        serializer = HelpEntryWriteSerializer(data=request.data, context={"entry": entry})
        serializer.is_valid(raise_exception=True)
        account = cast("AccountDB", request.user)
        try:
            return save_help_entry(
                entry=entry,
                account=account,
                contributor=staff_contributor(account),
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            raise ValidationError({"name": exc.messages}) from exc

    @extend_schema(request=HelpEntryWriteSerializer, responses={201: HelpEntryDetailSerializer})
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return self._detail(self._save(request, None), http_status=status.HTTP_201_CREATED)

    @extend_schema(request=HelpEntryWriteSerializer, responses=HelpEntryDetailSerializer)
    def update(self, request: Request, *args: object, **kwargs: object) -> Response:
        return self._detail(self._save(request, self.get_object()))

    @extend_schema(request=HelpEntryWriteSerializer, responses=HelpEntryDetailSerializer)
    def partial_update(self, request: Request, *args: object, **kwargs: object) -> Response:
        # The editor always sends every word; a partial save has nothing to merge with.
        return self._detail(self._save(request, self.get_object()))

    @extend_schema(responses=HelpTextVersionSerializer(many=True))
    @action(
        detail=True, methods=[HTTPMethod.GET], permission_classes=_STAFF_ONLY, pagination_class=None
    )
    def versions(self, request: Request, pk: str | None = None) -> Response:
        """The texts this entry held before each save, newest first. Staff only."""
        versions = HelpTextVersion.objects.filter(entry=self.get_object()).select_related(
            "saved_by"
        )
        return Response(HelpTextVersionSerializer(versions, many=True).data)

    @extend_schema(request=RestoreVersionSerializer, responses=HelpEntryDetailSerializer)
    @action(detail=True, methods=[HTTPMethod.POST], permission_classes=_STAFF_ONLY)
    def restore(self, request: Request, pk: str | None = None) -> Response:
        """Put an earlier version back. Staff only."""
        entry = self.get_object()
        serializer = RestoreVersionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = HelpTextVersion.objects.filter(
            pk=serializer.validated_data["version"], entry=entry
        ).first()
        if version is None:
            raise ValidationError({"version": _NO_SUCH_VERSION})
        account = cast("AccountDB", request.user)
        restore_help_text(version, account=account, contributor=staff_contributor(account))
        return self._detail(entry)
