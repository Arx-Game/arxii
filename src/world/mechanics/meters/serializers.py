"""The public shape of a meter after its owner has checked visibility."""

from rest_framework import serializers


class ChallengeMeterSerializer(serializers.Serializer):
    label = serializers.CharField()
    low = serializers.FloatField()
    high = serializers.FloatField()
    value = serializers.FloatField()
    lower_label = serializers.CharField(allow_blank=True)
    upper_label = serializers.CharField(allow_blank=True)
    two_way = serializers.BooleanField()
    stage = serializers.CharField(required=False, allow_blank=True)
