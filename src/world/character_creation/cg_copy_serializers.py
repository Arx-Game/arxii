"""Serializers for staff saves of character creation's headings and paragraphs (#5346)."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from world.character_creation.cg_copy import rename_conflict
from world.character_creation.models import CGExplanation, CGExplanationVersion


class CGCopySerializer(serializers.ModelSerializer):
    """One row of CG copy as staff read it."""

    class Meta:
        model = CGExplanation
        fields = ["key", "text"]
        read_only_fields = fields


class CGCopyWriteSerializer(serializers.Serializer):
    """The new words for one key.

    ``previous_text`` is what the page showed when no row exists yet (a stage's
    built-in heading), so the help entry that answered to it keeps its link.
    """

    text = serializers.CharField(allow_blank=True, trim_whitespace=False)
    previous_text = serializers.CharField(allow_blank=True, default="")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        conflict = rename_conflict(
            self.context["key"], attrs["text"], previous_text=attrs["previous_text"]
        )
        if conflict is not None:
            raise serializers.ValidationError({"text": conflict})
        return attrs


class CGExplanationVersionSerializer(serializers.ModelSerializer):
    """An earlier version of one row of CG copy."""

    saved_by = serializers.SerializerMethodField()

    class Meta:
        model = CGExplanationVersion
        fields = ["id", "text", "created_at", "saved_by"]
        read_only_fields = fields

    def get_saved_by(self, obj: CGExplanationVersion) -> str:
        return obj.saved_by.username if obj.saved_by is not None else ""


class RestoreCGCopySerializer(serializers.Serializer):
    """Names the earlier version to put back."""

    version = serializers.IntegerField(min_value=1)
