"""Filters for the help entries API (#5346)."""

from django.db.models import Q, QuerySet
from django_filters import rest_framework as filters
from evennia.help.models import HelpEntry


class HelpEntryFilter(filters.FilterSet):
    """Narrow the help list by the name or alias an entry answers to, or by category."""

    name = filters.CharFilter(method="filter_name")
    category = filters.CharFilter(field_name="db_help_category", lookup_expr="iexact")

    class Meta:
        model = HelpEntry
        fields = ["name", "category"]

    def filter_name(
        self, queryset: QuerySet[HelpEntry], name: str, value: str
    ) -> QuerySet[HelpEntry]:
        """Entries named ``value`` or carrying it as an alias, ignoring case."""
        del name
        wanted = " ".join(value.split())
        return queryset.filter(
            Q(db_key__iexact=wanted)
            | Q(db_tags__db_tagtype="alias", db_tags__db_key__iexact=wanted)
        ).distinct()
