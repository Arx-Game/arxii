"""Trade read API (#2990): the negotiation panel's feed.

Read-only — every mutation dispatches through the trade actions
(``actions/definitions/trade.py``), matching the market convention.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q, QuerySet
import django_filters
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from world.items.trade.models import TradeSession
from world.items.trade.serializers import TradeSessionSerializer

if TYPE_CHECKING:
    from rest_framework.request import Request

    from world.character_sheets.models import CharacterSheet


def _viewer_sheet(request: Request) -> CharacterSheet | None:
    """The viewer's active ``CharacterSheet``, or ``None`` (fail-closed).

    TradeSession is CharacterSheet-keyed (#684 — the body owns items, not
    the account or a persona), so the read feed scopes to the selected
    character's sheet directly — no persona resolution needed.
    """
    from world.roster.services.selection import character_for_request  # noqa: PLC0415

    puppet = character_for_request(request, entry_id=None)
    if puppet is None:
        return None
    return puppet.character_sheet


class TradeSessionFilterSet(django_filters.FilterSet):
    status = django_filters.ChoiceFilter(choices=TradeSession.Status.choices)

    class Meta:
        model = TradeSession
        fields = ["status"]


class TradeSessionViewSet(viewsets.ReadOnlyModelViewSet):
    """Your open and past trade sessions — never an account-wide or global browse."""

    pagination_class = None
    serializer_class = TradeSessionSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = TradeSessionFilterSet

    def get_serializer_context(self) -> dict[str, object]:
        context = super().get_serializer_context()
        sheet = _viewer_sheet(self.request)
        context["viewer_sheet_id"] = None if sheet is None else sheet.pk
        return context

    def get_queryset(self) -> QuerySet[TradeSession]:
        sheet = _viewer_sheet(self.request)
        if sheet is None:
            return TradeSession.objects.none()
        return (
            TradeSession.objects.filter(
                Q(initiator_sheet=sheet) | Q(counterparty_sheet=sheet),
            )
            .select_related("initiator_persona", "counterparty_persona")
            .prefetch_related(
                "item_stakes__item_instance",  # noqa: PREFETCH_STRING — no to_attr (leak)
            )
        )
