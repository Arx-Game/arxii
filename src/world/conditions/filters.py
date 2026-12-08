"""
Filters for conditions API ViewSets.
"""

import django_filters

from world.conditions.models import ConditionInstance


class ObservedConditionFilter(django_filters.FilterSet):
    """
    Filter for observed conditions endpoint.

    Supports filtering by:
    - target_id: ID of the character being observed
    - target_persona_id: the face being observed, for a character showing one (#5403)
    """

    target_id = django_filters.NumberFilter(field_name="target_id")
    target_persona_id = django_filters.NumberFilter()

    class Meta:
        model = ConditionInstance
        fields = ["target_id"]


class OwnConditionFilter(django_filters.FilterSet):
    """Filter for a character's own conditions list.

    ``awaiting_consent=true`` lists the nudges held for the bearer's answer (#5347).
    """

    awaiting_consent = django_filters.BooleanFilter(field_name="awaiting_consent")

    class Meta:
        model = ConditionInstance
        fields = ["awaiting_consent"]
