"""
Tenure-related serializers for the roster system.
"""

from typing import ClassVar

from django.db.models import QuerySet
from rest_framework import serializers

from world.roster.models import RosterEntry, RosterTenure


class ListedTenureField(serializers.PrimaryKeyRelatedField):
    """A tenure of an entry the roster lists for the caller.

    Any other id gets the answer an id that does not exist gets (#5692).
    """

    def get_queryset(self) -> QuerySet[RosterTenure]:
        listed = RosterEntry.objects.listed_for(self.context["request"].user)
        return RosterTenure.objects.filter(roster_entry__in=listed)


class RosterTenureSerializer(serializers.ModelSerializer):
    """Serialize roster tenure information.

    This is served to anyone by the roster list. So it has no nested media (#4151): art is
    shown only to accounts, and a character's pictures come from its Gallery endpoint. And it
    has nothing that staff keep about a tenure (#5792); staff read that in the admin.
    """

    class Meta:
        model = RosterTenure
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "player_number",
            "start_date",
            "end_date",
            "applied_date",
            "approved_date",
        )
        read_only_fields: ClassVar[tuple[str, ...]] = fields


class RosterTenureLookupSerializer(serializers.ModelSerializer):
    """Lightweight serializer for searching tenures."""

    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = RosterTenure
        fields: ClassVar[list[str]] = ["id", "display_name"]
        read_only_fields: ClassVar[list[str]] = fields
