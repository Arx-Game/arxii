"""FilterSet classes for the quirks API (#5381)."""

import django_filters

from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.models import Quirk


class QuirkFilterSet(django_filters.FilterSet):
    """Narrow a character's own quirks to one kind or one status."""

    kind = django_filters.ChoiceFilter(choices=QuirkKind.choices)
    status = django_filters.ChoiceFilter(choices=QuirkStatus.choices)

    class Meta:
        model = Quirk
        fields = ["kind", "status"]
