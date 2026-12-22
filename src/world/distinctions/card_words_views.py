"""Staff saves of a card's name and description (#5654).

Players read a card through the pages that show it. Everything here is staff-only, reads
included, and nothing here deletes or creates.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from web.api.kept_text_views import KeptTextViewSet
from world.distinctions.card_words import restore_card_text, save_card_words
from world.distinctions.card_words_serializers import (
    CardWordsSerializer,
    CardWordsWriteSerializer,
)
from world.distinctions.models import Distinction, DistinctionTextVersion
from world.help.services import staff_contributor

if TYPE_CHECKING:
    from rest_framework.request import Request

    from core.kept_text import KeptTextVersion


class CardWordsViewSet(KeptTextViewSet):
    """Staff read and save one card's name and description.

    The read also lists the targets of the card's effects with their words, which the
    editor saves through ``/api/mechanics/target-words/``. ``PUT`` saves the name and the
    description. There is deliberately no create, list or destroy action (owner ruling
    2026-11-29).
    """

    queryset = Distinction.objects.all()
    serializer_class = CardWordsSerializer
    versions_model = DistinctionTextVersion

    @extend_schema(request=CardWordsWriteSerializer, responses=CardWordsSerializer)
    def update(self, request: Request, pk: str | None = None) -> Response:
        distinction = self.get_object()
        serializer = CardWordsWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = self.account()
        save_card_words(
            distinction,
            account=account,
            contributor=staff_contributor(account),
            **serializer.validated_data,
        )
        return Response(CardWordsSerializer(distinction).data)

    def restore_version(self, version: KeptTextVersion) -> None:
        if not isinstance(version, DistinctionTextVersion):
            raise TypeError(version)
        account = self.account()
        restore_card_text(version, account=account, contributor=staff_contributor(account))
