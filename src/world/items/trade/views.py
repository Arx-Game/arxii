"""Trade read API (#2990): the negotiation panel's feed.

Read-only — every mutation dispatches through the trade actions
(``actions/definitions/trade.py``), matching the market convention.
"""

from __future__ import annotations

from django.db.models import Prefetch, Q, QuerySet
import django_filters
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from web.api.mixins import ActingPersonaMixin
from world.items.trade.models import TradeItemStake, TradeSession
from world.items.trade.serializers import TradeSessionSerializer
from world.scenes.block_services import closed_waiting_ids
from world.scenes.services import active_persona_for_sheet


class TradeSessionFilterSet(django_filters.FilterSet):
    # Several may be named (``?status=proposed&status=active``: the open trades, #5758).
    status = django_filters.MultipleChoiceFilter(choices=TradeSession.Status.choices)

    class Meta:
        model = TradeSession
        fields = ["status"]


class TradeSessionViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """Your open and past trade sessions — never an account-wide or global browse."""

    pagination_class = None
    serializer_class = TradeSessionSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = TradeSessionFilterSet

    def get_serializer_context(self) -> dict[str, object]:
        context = super().get_serializer_context()
        persona = self.acting_persona
        sheet = persona.character_sheet if persona is not None else None
        context["viewer_sheet_id"] = None if sheet is None else sheet.pk
        return context

    def get_queryset(self) -> QuerySet[TradeSession]:
        persona = self.acting_persona
        sheet = persona.character_sheet if persona is not None else None
        if sheet is None:
            return TradeSession.objects.none()
        hidden: set[int] = set()
        if self.action == "list":
            # A proposal waiting on a viewer who has since blocked or muted its sender (#5846).
            hidden = closed_waiting_ids(
                (
                    row.pk,
                    # A face since removed: the face worn now stands in.
                    row.initiator_persona or active_persona_for_sheet(row.initiator_sheet),
                    row.counterparty_persona or active_persona_for_sheet(sheet),
                )
                for row in TradeSession.objects.filter(
                    counterparty_sheet=sheet, status=TradeSession.Status.PROPOSED
                ).select_related("initiator_persona", "counterparty_persona", "initiator_sheet")
            )
        return (
            TradeSession.objects.filter(
                Q(initiator_sheet=sheet) | Q(counterparty_sheet=sheet),
            )
            .exclude(pk__in=hidden)
            .select_related("initiator_persona", "counterparty_persona")
            .prefetch_related(
                Prefetch(
                    "item_stakes",
                    queryset=TradeItemStake.objects.select_related("item_instance"),
                    to_attr="cached_item_stakes",
                ),
            )
        )
