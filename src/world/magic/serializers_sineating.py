"""Serializer for the Sineating row's options (#5177)."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rest_framework import serializers

from world.magic.constants import SineatingPoseRole
from world.magic.services.auth import acting_sheet

if TYPE_CHECKING:
    from web.api.mixins import ActingPersonaMixin


class SineatingOptionSerializer(serializers.Serializer):
    """One plea the character can make or answer, as the composer's picker lists it."""

    role = serializers.ChoiceField(choices=SineatingPoseRole.choices)
    partner_sheet_id = serializers.IntegerField()
    partner_name = serializers.CharField()
    max_units = serializers.IntegerField()
    resonance_name = serializers.CharField()


class MireRowSerializer(serializers.Serializer):
    """One resonance a Sineater carries corruption in for a Sinner."""

    resonance_name = serializers.CharField()
    amount = serializers.IntegerField()
    label = serializers.CharField(
        help_text="The name shown for the Sineater's corruption in this resonance at its stage."
    )


class MireForSinnerSerializer(serializers.Serializer):
    """What the viewing Sineater carries for one Sinner (#5177). Never shown to the Sinner."""

    sinner_sheet_id = serializers.IntegerField()
    sinner_name = serializers.CharField()
    rows = MireRowSerializer(many=True)
    total = serializers.IntegerField()


class SineatingDeclineSerializer(serializers.Serializer):
    """A Sineater turns down the plea a Sinner has waiting for them (#5177).

    The Sineater is the character the request acts as (``context["view"]``), an NPC a GM
    runs included.
    """

    sinner_sheet_id = serializers.IntegerField()

    def decline(self) -> str:
        """Run ``DeclineSineatingAction``; its refusal is a 400 with the action's own words."""
        from actions.definitions.sineating import DeclineSineatingAction  # noqa: PLC0415

        sheet = acting_sheet(cast("ActingPersonaMixin", self.context["view"]))
        result = DeclineSineatingAction().run(
            actor=sheet.character, partner_sheet_id=self.validated_data["sinner_sheet_id"]
        )
        if not result.success:
            raise serializers.ValidationError({"detail": result.message})
        return result.message
