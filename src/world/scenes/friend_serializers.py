"""Serializers for the OOC friends-list API (#1727)."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.roster.models import RosterEntry
from world.scenes.models import Friendship, Persona


@extend_schema_field(serializers.IntegerField)
class ListedEntryField(serializers.PrimaryKeyRelatedField):
    """An entry the roster lists for the caller; any other id does not exist (#5692)."""

    def get_queryset(self) -> QuerySet[RosterEntry]:
        return RosterEntry.objects.listed_for(self.context["request"].user)


class FriendshipCreateSerializer(serializers.Serializer):
    """Add a friend: either a face or a roster character. The friending character is the one
    the request acts as (``ActingPersonaMixin``), so the request does not name it.

    ``friend`` is a ``RosterEntry`` pk and names that character's own face. ``friend_persona``
    is a face the player was shown (#5403).
    """

    friend = ListedEntryField(required=False)
    friend_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(), required=False
    )
    all_characters = serializers.BooleanField(default=False)

    def validate(self, attrs: dict) -> dict:
        if attrs.get("friend") is None and attrs.get("friend_persona") is None:
            raise serializers.ValidationError({"friend": "This field is required."})
        return attrs


class FriendshipSerializer(serializers.ModelSerializer):
    """A friend row: the friended face's name, and which of your characters friended it."""

    friend_name = serializers.CharField(source="shown_name", read_only=True)

    class Meta:
        model = Friendship
        fields = [
            "id",
            "friender_tenure",
            "friend_tenure",
            "friend_persona",
            "friend_name",
            "created_at",
        ]
        read_only_fields = fields

    def to_representation(self, instance: Any) -> dict[str, Any]:  # type: ignore[invalid-method-override]
        """The tenure is sent only for a character's own face (#5403): any other face's
        tenure would say which character is behind it."""
        data = super().to_representation(instance)
        own = instance.friend_tenure.roster_entry.character_sheet.primary_persona
        if instance.friend_persona_id != own.pk:
            data["friend_tenure"] = None
        return data
