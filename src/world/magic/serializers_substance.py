"""Serializers for a gift's substance (#5018, #5125): cast-card lines and conjuring offers."""

from __future__ import annotations

from rest_framework import serializers

from world.magic.constants import PlaceStage


class SurroundingsLineSerializer(serializers.Serializer):
    """One line the cast card shows under its cost about where she stands (#5018)."""

    kind = serializers.CharField(
        read_only=True,
        help_text="heading | source | power | conjure | blocked | needs (an unmet restriction).",
    )
    text = serializers.CharField(read_only=True)
    amount = serializers.IntegerField(
        read_only=True,
        help_text="Signed points for a source line, signed power for a power line, or the penalty.",
    )
    anima = serializers.IntegerField(read_only=True)
    detail = serializers.CharField(
        read_only=True, help_text="A conjuring line's right-hand cost; blank otherwise."
    )
    stage = serializers.ChoiceField(
        choices=PlaceStage.choices,
        allow_null=True,
        read_only=True,
        help_text="A hint line about a place that tests casts: the stage it speaks about.",
    )


class ConjureOfferSerializer(serializers.Serializer):
    """One gift whose substance she can conjure with no technique, priced now (#5018).

    Never a gate: shown and pressable whatever her anima.
    """

    gift_id = serializers.IntegerField(read_only=True)
    label = serializers.CharField(read_only=True, source="plan.label")
    effective_cost = serializers.IntegerField(read_only=True)
    already_present = serializers.BooleanField(read_only=True, source="plan.already_present")
    can_conjure = serializers.BooleanField(read_only=True, source="plan.conjures")
    cost_line = serializers.CharField(read_only=True)
    balance_line = serializers.CharField(read_only=True)
