"""A staff-only viewset over rows that keep the texts a save replaces (#5654).

The card editor on the web rewords authored rows in place. Owner ruling 2026-11-29: only
staff may save, nothing is deleted from the web, a save writes words only, and every text
a save replaces is kept with a restore. ``KeptTextViewSet`` holds the parts of that which
are the same for every such row: the staff gate on reads and writes alike, no create and
no destroy, and the ``versions/`` and ``restore/`` routes.
"""

from http import HTTPMethod
from typing import TYPE_CHECKING, ClassVar, cast

from django.db.models import QuerySet
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from core.kept_text import KeptTextVersion

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

_NO_SUCH_VERSION = "That earlier version does not belong to this text."


class KeptTextVersionSerializer(serializers.Serializer):
    """An earlier version of one of a row's texts."""

    id = serializers.IntegerField(read_only=True)
    field = serializers.CharField(read_only=True)
    text = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    saved_by = serializers.SerializerMethodField()

    def get_saved_by(self, obj: KeptTextVersion) -> str:
        return obj.saved_by.username if obj.saved_by is not None else ""


class RestoreKeptTextSerializer(serializers.Serializer):
    """Names the earlier version to put back."""

    version = serializers.IntegerField(min_value=1)


class KeptTextViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Staff read one row's words, save them, list what a save replaced and put one back.

    A subclass names the table of kept texts (``versions_model``), writes ``update`` for its
    own fields, and puts a version back (``restore_version``) through the service that keeps
    the text it replaces in turn. There is deliberately no create, list or destroy.
    """

    permission_classes: ClassVar = [IsAuthenticated, IsAdminUser]
    http_method_names: ClassVar = ["get", "put", "post", "head", "options"]
    versions_model: ClassVar[type[KeptTextVersion]]

    def account(self) -> "AccountDB":
        """The staff account making this request (the permission classes have checked it)."""
        return cast("AccountDB", self.request.user)

    def restore_version(self, version: KeptTextVersion) -> None:
        raise NotImplementedError

    def _versions_of(self, row_pk: int) -> "QuerySet[KeptTextVersion]":
        model = self.versions_model
        return model._default_manager.filter(**{f"{model.PARENT}_id": row_pk})  # noqa: SLF001

    @extend_schema(responses=KeptTextVersionSerializer(many=True))
    @action(detail=True, methods=[HTTPMethod.GET], pagination_class=None)
    def versions(self, request: Request, pk: str | None = None) -> Response:
        """The texts this row held before each save, newest first."""
        versions = self._versions_of(self.get_object().pk).select_related("saved_by")
        return Response(KeptTextVersionSerializer(versions, many=True).data)

    @extend_schema(request=RestoreKeptTextSerializer)
    @action(detail=True, methods=[HTTPMethod.POST])
    def restore(self, request: Request, pk: str | None = None) -> Response:
        """Put an earlier version back. The text it replaces is kept as a version too."""
        row = self.get_object()
        serializer = RestoreKeptTextSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = self._versions_of(row.pk).filter(pk=serializer.validated_data["version"]).first()
        if version is None:
            raise ValidationError({"version": _NO_SUCH_VERSION})
        self.restore_version(version)
        return Response(self.get_serializer(row).data)
