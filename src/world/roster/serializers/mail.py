"""Mail-related serializers for the roster system."""

from typing import ClassVar

from django.db.models import Q, QuerySet
from rest_framework import serializers

from world.roster.models import PlayerMail, RosterEntry, RosterTenure


class MailRecipientField(serializers.PrimaryKeyRelatedField):
    """A tenure the caller may write to: one the roster lists for them, or one that wrote to them.

    Any other id gets the answer an id that does not exist gets (#5692).
    """

    def get_queryset(self) -> QuerySet[RosterTenure]:
        user = self.context["request"].user
        wrote_to_them = PlayerMail.objects.filter(
            recipient_tenure__player_data__account=user
        ).values("sender_tenure_id")
        return RosterTenure.objects.filter(
            Q(roster_entry__in=RosterEntry.objects.listed_for(user)) | Q(pk__in=wrote_to_them)
        )


class PlayerMailSerializer(serializers.ModelSerializer):
    """Serialize player mail messages."""

    recipient_tenure = MailRecipientField()
    recipient_display = serializers.CharField(
        source="recipient_tenure.display_name",
        read_only=True,
    )
    sender_tenure = serializers.PrimaryKeyRelatedField(
        queryset=RosterTenure.objects.all(),
    )
    sender_display = serializers.CharField(
        source="sender_tenure.display_name",
        read_only=True,
    )
    in_reply_to = serializers.PrimaryKeyRelatedField(
        queryset=PlayerMail.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = PlayerMail
        fields: ClassVar[list[str]] = [
            "id",
            "recipient_tenure",
            "recipient_display",
            "subject",
            "message",
            "in_reply_to",
            "sent_date",
            "read_date",
            "sender_tenure",
            "sender_display",
        ]
        read_only_fields: ClassVar[list[str]] = [
            "sent_date",
            "read_date",
            "sender_display",
            "recipient_display",
        ]


class UnreadMailCountSerializer(serializers.Serializer):
    """Response shape for ``PlayerMailViewSet.unread_count`` -- schema only, never a model."""

    count = serializers.IntegerField(read_only=True)
