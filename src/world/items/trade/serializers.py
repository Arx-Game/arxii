"""Trade read serializers (#2990): the negotiation panel's payload.

Read-only — every mutation goes through the trade actions, never REST writes
(same convention as ``world.items.market.serializers``).

No sheet id goes out: it would say who trades behind a mask (#5403). The viewer's own
side is a flag, read against ``context["viewer_sheet_id"]``.
"""

from rest_framework import serializers

from world.items.trade.models import TradeItemStake, TradeSession


class TradeItemStakeSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source="item_instance.display_name", read_only=True)
    offered_by_name = serializers.SerializerMethodField()
    offered_by_me = serializers.SerializerMethodField()

    class Meta:
        model = TradeItemStake
        fields = [
            "id",
            "item_instance",
            "item_name",
            "offered_by_me",
            "offered_by_name",
            "staked_at",
        ]
        read_only_fields = fields

    def get_offered_by_name(self, obj: TradeItemStake) -> str:
        """The face that side trades as (#5403)."""
        return obj.session.name_of(obj.offered_by_sheet_id)

    def get_offered_by_me(self, obj: TradeItemStake) -> bool:
        return obj.offered_by_sheet_id == self.context.get("viewer_sheet_id")


class TradeSessionSerializer(serializers.ModelSerializer):
    initiator_name = serializers.SerializerMethodField()
    counterparty_name = serializers.SerializerMethodField()
    viewer_is_initiator = serializers.SerializerMethodField()
    item_stakes = TradeItemStakeSerializer(many=True, read_only=True)

    class Meta:
        model = TradeSession
        fields = [
            "id",
            "viewer_is_initiator",
            "initiator_name",
            "counterparty_name",
            "status",
            "initiator_confirmed",
            "counterparty_confirmed",
            "initiator_coppers",
            "counterparty_coppers",
            "item_stakes",
            "created_at",
            "resolved_at",
        ]
        read_only_fields = fields

    def get_viewer_is_initiator(self, obj: TradeSession) -> bool:
        return obj.initiator_sheet_id == self.context.get("viewer_sheet_id")

    def get_initiator_name(self, obj: TradeSession) -> str:
        """The face the proposer trades as (#5403)."""
        return obj.name_of(obj.initiator_sheet_id)

    def get_counterparty_name(self, obj: TradeSession) -> str:
        """The face the invited party trades as (#5403)."""
        return obj.name_of(obj.counterparty_sheet_id)
