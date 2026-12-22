"""Serializers for staff saves of a card's words (#5654)."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.distinctions.card_words import card_effect_targets
from world.distinctions.models import Distinction
from world.mechanics.target_words_serializers import (
    TARGET_WORDS_RELATIONS,
    TargetWordsSerializer,
)


class CardWordsSerializer(serializers.ModelSerializer):
    """One card's words as the card editor reads them.

    ``effects`` are the targets of the card's effects, each with its own words; the editor
    saves those through the target words routes.
    """

    effects = serializers.SerializerMethodField()

    class Meta:
        model = Distinction
        fields = ["id", "name", "description", "effects"]
        read_only_fields = fields

    @extend_schema_field(TargetWordsSerializer(many=True))
    def get_effects(self, obj: Distinction) -> list[dict[str, object]]:
        targets = card_effect_targets(obj, TARGET_WORDS_RELATIONS)
        return TargetWordsSerializer(targets, many=True).data


class CardWordsWriteSerializer(serializers.Serializer):
    """The new name and description of one card. Never a slug, a cost or another setting."""

    name = serializers.CharField(max_length=100)
    description = serializers.CharField(allow_blank=True, trim_whitespace=False)
