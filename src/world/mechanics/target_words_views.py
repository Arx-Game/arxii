"""Staff saves of a modifier target's words (#5654).

Players read a target's words through the pages that show them (a card, a sheet).
Everything here is staff-only, reads included, and nothing here deletes or creates.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from web.api.kept_text_views import KeptTextViewSet
from world.help.services import staff_contributor
from world.mechanics.models import ModifierTarget, ModifierTargetTextVersion
from world.mechanics.target_words import restore_target_text, save_target_words
from world.mechanics.target_words_serializers import (
    TARGET_WORDS_RELATIONS,
    TargetWordsSerializer,
    TargetWordsWriteSerializer,
)

if TYPE_CHECKING:
    from rest_framework.request import Request

    from core.kept_text import KeptTextVersion


class TargetWordsViewSet(KeptTextViewSet):
    """Staff read and save one modifier target's player words and description.

    ``PUT`` saves both texts. There is deliberately no create, list or destroy action
    (owner ruling 2026-11-29).
    """

    queryset = ModifierTarget.objects.select_related(*TARGET_WORDS_RELATIONS)
    serializer_class = TargetWordsSerializer
    versions_model = ModifierTargetTextVersion

    @extend_schema(request=TargetWordsWriteSerializer, responses=TargetWordsSerializer)
    def update(self, request: Request, pk: str | None = None) -> Response:
        target = self.get_object()
        serializer = TargetWordsWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = self.account()
        save_target_words(
            target,
            account=account,
            contributor=staff_contributor(account),
            **serializer.validated_data,
        )
        return Response(TargetWordsSerializer(target).data)

    def restore_version(self, version: KeptTextVersion) -> None:
        if not isinstance(version, ModifierTargetTextVersion):
            raise TypeError(version)
        account = self.account()
        restore_target_text(version, account=account, contributor=staff_contributor(account))
