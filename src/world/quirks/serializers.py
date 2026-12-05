"""Serializers for the quirks API (#5381)."""

from rest_framework import serializers

from world.quirks.constants import QUIRK_NAME_MAX_LENGTH, QuirkKind, QuirkStatus
from world.quirks.models import Quirk
from world.secrets.entry_visibility_serializers import (
    VISIBILITY_FIELDS,
    EntryVisibilityInputMixin,
    EntryVisibilityOutputMixin,
)


class QuirkSerializer(EntryVisibilityOutputMixin, serializers.ModelSerializer):
    """One like or hang-up, as its own player reads it."""

    class Meta:
        model = Quirk
        fields = [
            "id",
            "kind",
            "name",
            "description",
            "status",
            *VISIBILITY_FIELDS,
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class QuirkListSerializer(serializers.Serializer):
    """The response of the list endpoint: the character's likes and hang-ups."""

    quirks = QuirkSerializer(many=True)


class QuirkCreateSerializer(EntryVisibilityInputMixin):
    """A new like or hang-up."""

    kind = serializers.ChoiceField(choices=QuirkKind.choices)
    name = serializers.CharField(max_length=QUIRK_NAME_MAX_LENGTH)
    description = serializers.CharField(required=False, allow_blank=True, default="")


class QuirkUpdateSerializer(EntryVisibilityInputMixin):
    """A change to one quirk: any of its words, its status and who can see it.

    A field left out keeps what the quirk has. The kind is not changed: a like does not
    become a hang-up.
    """

    name = serializers.CharField(max_length=QUIRK_NAME_MAX_LENGTH, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=QuirkStatus.choices, required=False)


class ReveriesSerializer(serializers.Serializer):
    """How many reveries the active character holds and the most they may hold."""

    held = serializers.IntegerField()
    limit = serializers.IntegerField()
