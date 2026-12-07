"""Filters for the vitals API."""

import django_filters

from world.vitals.models import Wound


class WoundFilter(django_filters.FilterSet):
    """The wounds of one character, named by the combat participant that character is.

    The participant id is required. The fight payload gives every other participant a null
    sheet id, so a healer names the patient by the participant row she can see (#5436).
    """

    participant = django_filters.NumberFilter(
        field_name="character_sheet__combat_participations", required=True
    )

    class Meta:
        model = Wound
        fields = ["participant"]
