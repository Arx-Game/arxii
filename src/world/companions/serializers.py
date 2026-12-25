"""Read serializers for the companions API surface (#672)."""

from __future__ import annotations

from rest_framework import serializers

from world.companions.models import Companion, CompanionArchetype
from world.scenes.interaction_serializers import ReplyTargetSerializer


class CompanionArchetypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanionArchetype
        fields = ["id", "domain", "name", "description", "bind_difficulty_level", "capacity_cost"]
        read_only_fields = fields


class CompanionSerializer(serializers.ModelSerializer):
    archetype = CompanionArchetypeSerializer(read_only=True)
    is_present = serializers.SerializerMethodField()
    # ObjectDB pk links this persistent companion to its deployed combat row.
    objectdb_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Companion
        fields = [
            "id",
            "name",
            "archetype",
            "bonded_at",
            "released_at",
            "is_present",
            "objectdb_id",
        ]
        read_only_fields = fields

    def get_is_present(self, obj: Companion) -> bool:
        """True when the companion's live object shares the actor's current room (#3294).

        Gates the web composer's "as <companion>" emote toggle. ``actor_location_id``
        is seeded onto the serializer context by ``CompanionViewSet.get_serializer_context``;
        with no resolvable actor location, every companion reads as absent.
        """
        location_id = self.context.get("actor_location_id")
        if location_id is None or obj.objectdb_id is None:
            return False
        return obj.objectdb.db_location_id == location_id


class BindActionSerializer(serializers.Serializer):
    """Body serializer for the ``POST /api/companions/companions/bind/`` endpoint.

    Mirrors ``HomecomingActionSerializer`` (sanctum) — the view resolves the
    actor from its ``acting_persona`` and calls ``BindCompanionAction().run()``;
    ownership/validity of the gift and archetype is validated inside the Action.
    """

    archetype_id = serializers.IntegerField()
    gift_id = serializers.IntegerField()
    name = serializers.CharField(max_length=100)


class OrderActionSerializer(serializers.Serializer):
    """Body serializer for ``POST /api/companions/companions/{id}/order/`` (#1921)."""

    order_kind = serializers.CharField(max_length=20)
    target_id = serializers.IntegerField(required=False)
    ability_id = serializers.IntegerField(required=False)
    ally_id = serializers.IntegerField(required=False)


class EmoteActionSerializer(serializers.Serializer):
    """Body serializer for ``POST /api/companions/companions/{id}/emote/`` (#3294)."""

    text = serializers.CharField()
    client_request_id = serializers.UUIDField(
        required=False,
        help_text=(
            "Client-minted id for this send attempt (#3760/#3782). Reused verbatim on "
            "retry of the same content; a content change gets a new id. Optional for "
            "backward compatibility with callers that predate the idempotency contract."
        ),
    )
    reply_to = ReplyTargetSerializer(
        required=False,
        allow_null=True,
        help_text="The line this pose answers (#5778), as submit-pose takes it.",
    )
