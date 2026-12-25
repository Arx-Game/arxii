"""Codex filters for API endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Case, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from django_filters import rest_framework as filters

from world.codex.models import CodexEntry, CodexEntryFiling
from world.codex.services import readable_entries, readable_texts

if TYPE_CHECKING:
    from rest_framework.request import Request

    from world.roster.models import RosterEntry

MIN_SEARCH_LENGTH = 2


def selected_roster_entries(request: Request) -> list[RosterEntry]:
    """The account's playable roster entries, narrowed by ``?character=``."""
    if not request.user.is_authenticated:
        return []
    entries = request.user.get_available_roster_entries()
    raw = request.query_params.get("character")  # noqa: USE_FILTERSET - knowledge scope, not a queryset filter
    if raw is None:
        return entries
    try:
        wanted = int(raw)
    except (TypeError, ValueError):
        return []
    return [entry for entry in entries if entry.pk == wanted]


def _searchable(entry: CodexEntry, *, whole: bool) -> list[str]:
    """The summary, with the lore and mechanics when the reader may read the whole entry."""
    texts = (
        [entry.summary, entry.lore_content, entry.mechanics_content] if whole else [entry.summary]
    )
    return [text for text in texts if text]


class CodexEntryFilter(filters.FilterSet):
    """Filter codex entries by subject, category, search, and featured flag."""

    subject = filters.NumberFilter(method="filter_subject")
    category = filters.NumberFilter(field_name="subject__category_id")
    search = filters.CharFilter(method="filter_search")
    featured = filters.BooleanFilter(method="filter_featured")

    class Meta:
        model = CodexEntry
        fields = ["subject", "category", "search", "featured"]

    def filter_subject(self, queryset, name, value):
        """Return entries whose home is ``value``, plus entries filed under it.

        A canonical entry cannot also be filed under its own subject (the
        service layer rejects that filing), so the OR below never matches the
        same row twice through both halves; ``distinct()`` is kept anyway
        since the second half is a join. Canonical entries sort first, and
        filed entries follow ordered by their filing's ``sort_order``.
        """
        filing_sort_order = CodexEntryFiling.objects.filter(
            entry=OuterRef("pk"), subject_id=value
        ).values("sort_order")[:1]
        return (
            queryset.filter(Q(subject_id=value) | Q(filings__subject_id=value))
            .distinct()
            .annotate(
                is_canonical_here=Case(
                    When(subject_id=value, then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                ),
                filing_sort_order=Coalesce(Subquery(filing_sort_order), Value(0)),
            )
            .order_by("is_canonical_here", "filing_sort_order", "display_order", "name")
        )

    def filter_search(self, queryset, name, value):
        """Search every name and summary, and the lore and mechanics this reader may read.

        The text is searched as the reader is sent it (#5700): not at all for an entry still
        being learned, and without the name in a link to an entry they cannot open.
        """
        if not value or len(value.strip()) < MIN_SEARCH_LENGTH:
            return queryset.none() if value else queryset
        value = value.strip()
        reader = selected_roster_entries(self.request)
        is_staff = self.request.user.is_staff
        matches = list(
            queryset.filter(
                Q(name__icontains=value)
                | Q(summary__icontains=value)
                | Q(lore_content__icontains=value)
                | Q(mechanics_content__icontains=value)
            )
        )
        readable = set(
            readable_entries(reader, is_staff=is_staff)
            .filter(pk__in=[entry.pk for entry in matches])
            .values_list("pk", flat=True)
        )
        searchable = [
            (entry, text)
            for entry in matches
            for text in _searchable(entry, whole=entry.pk in readable)
        ]
        sent = readable_texts(
            [(text, entry.subject) for entry, text in searchable], reader, is_staff=is_staff
        )
        wanted = value.casefold()
        found = {entry.pk for entry in matches if wanted in entry.name.casefold()}
        found |= {
            entry.pk
            for (entry, _written), text in zip(searchable, sent, strict=True)
            if text and wanted in text.casefold()
        }
        return queryset.filter(pk__in=found)

    def filter_featured(self, queryset, name, value):
        """Filter to featured entries, ordered by featured_order."""
        if value:
            return queryset.filter(is_featured=True).order_by("featured_order")
        return queryset
