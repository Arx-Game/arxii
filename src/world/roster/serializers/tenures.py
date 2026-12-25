"""
Tenure-related serializers for the roster system.
"""

from typing import ClassVar

from rest_framework import serializers

from world.roster.models import RosterTenure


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
