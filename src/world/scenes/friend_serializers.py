"""Serializers for the OOC friends-list API (#1727)."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from world.roster.models import RosterEntry
from world.scenes.models import Friendship, Persona

_NOT_YOUR_CHARACTER = "You can only friend as one of your own characters."


class FriendshipCreateSerializer(serializers.Serializer):
    """Add a friend: the friending character, and either a face or a roster character.

    ``viewer`` / ``friend`` are ``RosterEntry`` pks; ``friend`` names that character's own face.
    ``friend_persona`` is a face the player was shown (#5403).
    """

    viewer = serializers.PrimaryKeyRelatedField(queryset=RosterEntry.objects.all())
    friend = serializers.PrimaryKeyRelatedField(queryset=RosterEntry.objects.all(), required=False)
    friend_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(), required=False
    )
    all_characters = serializers.BooleanField(default=False)

    def validate_viewer(self, value: RosterEntry) -> RosterEntry:
        owned = RosterEntry.objects.for_account(self.context["request"].user).filter(pk=value.pk)
        if not owned.exists():
            raise serializers.ValidationError(_NOT_YOUR_CHARACTER)
        return value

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
