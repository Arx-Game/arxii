"""FilterSets for the forms API."""

from django.db.models import QuerySet
import django_filters

from world.forms.models import Build
from world.forms.services import get_cg_builds


class BuildFilterSet(django_filters.FilterSet):
    """Character creation's build list, or every build for staff asking with ``all``.

    The staff sheet editor fills its build picker with ``?all=true``: a sheet may hold
    any build (Hulking included), while a draft takes only a selectable one.
    """

    all = django_filters.BooleanFilter(method="filter_all")

    class Meta:
        model = Build
        fields: list[str] = []

    def filter_all(self, queryset: QuerySet[Build], name: str, value: bool) -> QuerySet[Build]:
        """Applied in ``filter_queryset``; the narrowing must run when ``all`` is absent."""
        return queryset

    def filter_queryset(self, queryset: QuerySet[Build]) -> QuerySet[Build]:
        """Keep only selectable builds unless a staff caller asked for every one."""
        queryset = super().filter_queryset(queryset)
        staff = self.request is not None and self.request.user.is_staff
        if staff and self.form.cleaned_data.get("all"):
            return queryset
        return queryset & get_cg_builds()
