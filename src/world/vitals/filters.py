"""Filters for the vitals API."""

import django_filters

from world.vitals.models import Wound


class WoundFilter(django_filters.FilterSet):
    """The wounds of one character: the patient's sheet id is required."""

    character_sheet = django_filters.NumberFilter(field_name="character_sheet_id", required=True)

    class Meta:
        model = Wound
        fields = ["character_sheet"]
