"""
Character Creation filters for ViewSets.
"""

from django.db import models
from django.db.models import QuerySet
import django_filters

from world.character_creation.models import (
    CGExplanation,
    DraftColoring,
    DraftMarking,
    DraftStrikingFeature,
)
from world.character_sheets.models import Gender, Pronouns
from world.classes.models import Path
from world.covenants.models import CombatStyle
from world.magic.models import Gift, GlimpseTag, Technique, Tradition
from world.species.models import Species


class SpeciesFilter(django_filters.FilterSet):
    """Filter species by parent or playability."""

    parent = django_filters.NumberFilter(field_name="parent_id")
    has_parent = django_filters.BooleanFilter(method="filter_has_parent")
    is_playable = django_filters.BooleanFilter(method="filter_is_playable")

    class Meta:
        model = Species
        fields = ["parent", "has_parent", "is_playable"]

    def filter_has_parent(
        self, queryset: QuerySet[Species], name: str, value: bool
    ) -> QuerySet[Species]:
        """Filter species that have (or don't have) a parent."""
        if value is True:
            return queryset.filter(parent__isnull=False)
        if value is False:
            return queryset.filter(parent__isnull=True)
        return queryset

    def filter_is_playable(
        self, queryset: QuerySet[Species], name: str, value: bool
    ) -> QuerySet[Species]:
        """
        Filter species that are playable (selectable in character creation).

        A species is playable if it has no children - i.e., it's a leaf node
        in the species tree. This includes both:
        - Top-level playable species (e.g., Human with parent=null, no children)
        - Subspecies (e.g., Rex'alfar with parent=Elven, no children)
        """
        if value is True:
            return queryset.annotate(child_count=models.Count("children")).filter(child_count=0)
        if value is False:
            return queryset.annotate(child_count=models.Count("children")).filter(child_count__gt=0)
        return queryset


class GenderFilter(django_filters.FilterSet):
    """Filter for genders (currently no specific filters needed)."""

    class Meta:
        model = Gender
        fields = []


class PronounsFilter(django_filters.FilterSet):
    """Filter for pronouns (currently no specific filters needed)."""

    class Meta:
        model = Pronouns
        fields = []


class PathFilter(django_filters.FilterSet):
    """Declares ``beginning_id`` for the CG path list's schema (#5197).

    The list is never narrowed by it. ``PathViewSet.get_serializer_context`` reads it to
    say which Paths have no gift under that Beginning's Traditions.
    """

    beginning_id = django_filters.NumberFilter(method="filter_noop")

    class Meta:
        model = Path
        fields = ["beginning_id"]

    def filter_noop(self, queryset: QuerySet[Path], name: str, value: int) -> QuerySet[Path]:
        """No-op: the param marks rows in the serializer, it does not filter them."""
        return queryset


class TraditionFilter(django_filters.FilterSet):
    """Filter traditions by beginning."""

    beginning_id = django_filters.NumberFilter(field_name="beginning_traditions__beginning_id")
    # Declared for the schema (#5197): ``TraditionViewSet.get_serializer_context`` reads it
    # to say which Traditions have no gift on that Path. It never narrows the list.
    path_id = django_filters.NumberFilter(method="filter_noop")

    class Meta:
        model = Tradition
        fields = ["beginning_id", "path_id"]

    def filter_noop(
        self, queryset: QuerySet[Tradition], name: str, value: int
    ) -> QuerySet[Tradition]:
        """No-op: the param marks rows in the serializer, it does not filter them."""
        return queryset


class CGGiftOptionFilter(django_filters.FilterSet):
    """Declares ``draft_id`` for CG gift-options list schema/discoverability (#2426).

    Resolution (draft lookup, account scoping, tradition/path derivation) happens in
    ``CGGiftOptionViewSet.get_queryset`` — mirrors ``TraditionViewSet``'s split between
    ``_get_beginning`` (SharedMemoryModel-cache-aware resolution) and its filterset.
    """

    draft_id = django_filters.NumberFilter(method="filter_noop")

    class Meta:
        model = Gift
        fields = ["draft_id"]

    def filter_noop(self, queryset: QuerySet[Gift], name: str, value: int) -> QuerySet[Gift]:
        """No-op — the view's ``get_queryset`` already narrowed by draft_id."""
        return queryset


class CGCombatStyleOptionFilter(django_filters.FilterSet):
    """Declares ``draft_id`` for the CG combat style list's schema (#4921).

    Resolution happens in ``CGCombatStyleOptionViewSet.get_queryset``; see
    ``CGGiftOptionFilter`` above for why.
    """

    draft_id = django_filters.NumberFilter(method="filter_noop")

    class Meta:
        model = CombatStyle
        fields = ["draft_id"]

    def filter_noop(
        self, queryset: QuerySet[CombatStyle], name: str, value: int
    ) -> QuerySet[CombatStyle]:
        """No-op: the view's ``get_queryset`` already narrowed by draft_id."""
        return queryset


class CGTechniqueOptionFilter(django_filters.FilterSet):
    """Declares ``draft_id``/``gift_id`` for CG technique-options schema/discoverability.

    Resolution happens in ``CGTechniqueOptionViewSet.get_queryset`` — see
    ``CGGiftOptionFilter`` above for why.
    """

    draft_id = django_filters.NumberFilter(method="filter_noop")
    gift_id = django_filters.NumberFilter(method="filter_noop")

    class Meta:
        model = Technique
        fields = ["draft_id", "gift_id"]

    def filter_noop(
        self, queryset: QuerySet[Technique], name: str, value: int
    ) -> QuerySet[Technique]:
        """No-op — the view's ``get_queryset`` already narrowed by draft_id/gift_id."""
        return queryset


class GlimpseTagFilter(django_filters.FilterSet):
    """Filter glimpse tags by path restriction (#2611).

    ``path_id`` filters out tags whose ``paths`` M2M is non-empty and does not
    contain the given path. Tags with empty ``paths`` (the default) are always
    included. Omitting ``path_id`` returns all tags (post-CG editor mode).
    """

    path_id = django_filters.NumberFilter(method="filter_path_id")

    class Meta:
        model = GlimpseTag
        fields = ["axis", "path_id"]

    def filter_path_id(
        self, queryset: QuerySet[GlimpseTag], name: str, value: int
    ) -> QuerySet[GlimpseTag]:
        """Include tags with no path restriction OR tags restricted to this path."""
        return queryset.filter(models.Q(paths__isnull=True) | models.Q(paths=value)).distinct()


class DraftMarkingFilter(django_filters.FilterSet):
    """Filters for the CG draft-markings endpoint (#2985)."""

    class Meta:
        model = DraftMarking
        fields = ["kind", "body_region"]


class DraftStrikingFeatureFilter(django_filters.FilterSet):
    """Filters for the CG draft striking-features endpoint (#5283)."""

    class Meta:
        model = DraftStrikingFeature
        # No filter by draft: the list is already the requester's own draft's rows, and
        # a draft id would only tell a caller whether that draft exists.
        fields = ["quality"]


class DraftColoringFilter(django_filters.FilterSet):
    """Filters for the CG draft colorings endpoint (#5611)."""

    class Meta:
        model = DraftColoring
        # No filter by draft, as with the striking features: the list is already the
        # requester's own draft's rows.
        fields = ["trait"]


class CGCopyFilter(django_filters.FilterSet):
    """Narrow the staff list of CG copy rows by a fragment of the key."""

    key = django_filters.CharFilter(field_name="key", lookup_expr="icontains")

    class Meta:
        model = CGExplanation
        fields = ["key"]
