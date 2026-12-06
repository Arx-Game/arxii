"""Serializers for the vitals API (response-shape only; no model writes)."""

from rest_framework import serializers

from world.fatigue.constants import FatigueZone
from world.vitals.constants import (
    DERIVED_STATUS_ALIVE,
    DERIVED_STATUS_DEAD,
    DERIVED_STATUS_DYING,
    DERIVED_STATUS_INCAPACITATED,
)


class FatiguePoolStatusSerializer(serializers.Serializer):
    """One fatigue pool's status (shape produced by fatigue.services.get_full_status)."""

    current = serializers.IntegerField()
    capacity = serializers.IntegerField()
    percentage = serializers.FloatField()
    zone = serializers.ChoiceField(choices=FatigueZone.choices)


class VitalsFatigueSerializer(serializers.Serializer):
    """All three fatigue pools."""

    physical = FatiguePoolStatusSerializer()
    social = FatiguePoolStatusSerializer()
    mental = FatiguePoolStatusSerializer()


class HeldBreathSerializer(serializers.Serializer):
    """One condition the character keeps only while holding her breath (#4741)."""

    name = serializers.CharField()
    rounds_remaining = serializers.IntegerField(allow_null=True)


class CharacterVitalsSerializer(serializers.Serializer):
    """Read-only vitals payload for the character sheet panel (#521)."""

    health = serializers.IntegerField()
    max_health = serializers.IntegerField()
    health_percentage = serializers.FloatField()
    wound_description = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(
        choices=[
            DERIVED_STATUS_ALIVE,
            DERIVED_STATUS_DYING,
            DERIVED_STATUS_INCAPACITATED,
            DERIVED_STATUS_DEAD,
        ]
    )
    fatigue = VitalsFatigueSerializer()
    rest_ap_cost = serializers.IntegerField(
        help_text="Action points one Rest costs (FatigueConfig.rest_ap_cost)."
    )
    held_breath = HeldBreathSerializer(many=True)
