"""
Codex System Views

API viewsets for browsing codex entries with visibility control.

Visibility model: anonymous visitors see ``is_public`` entries only.
Authenticated players see public entries plus the union of what all their
characters know; ``?character=<roster_entry_id>`` narrows the knowledge
scope to one of the account's characters. Categories and subjects are pure
taxonomy with no visibility of their own, so any container whose subtree
holds no visible entry is hidden outright -- subject descriptions are prose,
and prose nobody can contextualize with entries must not become the public
face of a topic (nor leak the existence of an all-secret branch). Staff
accounts (``is_staff``) see every entry with full content; GMs are not staff.
"""

from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from world.codex.filters import CodexEntryFilter
from world.codex.models import (
    BeginningsCodexGrant,
    CodexCategory,
    CodexEntry,
    CodexEntryFiling,
    CodexSubject,
    TraditionCodexGrant,
)
from world.codex.serializers import (
    CodexCategorySerializer,
    CodexCategoryTreeSerializer,
    CodexEntryDetailSerializer,
    CodexEntryListSerializer,
    CodexSubjectSerializer,
    CodexSubjectTreeSerializer,
)
from world.codex.types import CharacterKnowledge, CompanionReader
from world.roster.models import RosterEntry


def _subjects_with_visible_entries(visible_entry_ids: set[int]) -> set[int]:
    """Return IDs of subjects with at least one visible entry in their subtree.

    A subject is visible when it, or any descendant subject, holds a visible
    entry - canonically or via a filing (#2896): a visible filing makes its
    subject visible everywhere, the same one-predicate rule as canonical
    entries, so ``also_filed_under`` never links to a subject that 404s.
    Computed in Python over the full (small, idmapper-cached) subject set:
    collect the subjects of the visible entries, then walk each parent chain
    upward so every ancestor stays visible too.
    """
    if not visible_entry_ids:
        return set()
    subjects_by_id = {subject.pk: subject for subject in CodexSubject.objects.all()}
    # One query: canonical homes UNION filed-under subjects of visible entries.
    # order_by() clears each model's Meta.ordering - SQLite rejects ORDER BY
    # inside the components of a compound SELECT.
    direct_ids = set(
        CodexEntry.objects.filter(id__in=visible_entry_ids)
        .order_by()
        .values_list("subject_id", flat=True)
        .union(
            CodexEntryFiling.objects.filter(entry_id__in=visible_entry_ids)
            .order_by()
            .values_list("subject_id", flat=True)
        )
    )
    visible: set[int] = set()
    for subject_id in direct_ids:
        current = subjects_by_id.get(subject_id)
        while current is not None and current.pk not in visible:
            visible.add(current.pk)
            current = subjects_by_id.get(current.parent_id) if current.parent_id else None
    return visible


class CodexVisibilityMixin:
    """Account-scoped visibility and knowledge resolution for codex viewsets.

    Knowledge is the union across every character the account can currently
    play, optionally narrowed by ``?character=<roster_entry_id>``. A ``character``
    id that is not one of the account's own yields public-only visibility; it can
    never widen into another player's knowledge.

    Nothing is memoized here (#3597, ADR-0260): roster entries and knowledge come
    from the Account typeclass's caches (``cached_roster_entries`` /
    ``cached_codex_knowledge``, zero queries after the first per process), so
    reading them more than once per request costs nothing extra. The public-entry
    set is not cached anywhere - it is a cheap query re-run by whichever code
    path needs it, possibly more than once per request.
    """

    def _selected_roster_entries(self) -> list[RosterEntry]:
        """The account's playable roster entries, narrowed by ``?character=``."""
        request = self.request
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

    def _knowledge_by_entry(self) -> dict[int, list[CharacterKnowledge]]:
        """Map entry id -> selected characters' knowledge rows, from the Account cache."""
        roster_entries = self._selected_roster_entries()
        if not roster_entries:
            return {}
        by_roster_entry = self.request.user.cached_codex_knowledge
        knowledge: dict[int, list[CharacterKnowledge]] = {}
        for roster_entry in roster_entries:
            for entry_id, item in by_roster_entry.get(roster_entry.pk, {}).items():
                knowledge.setdefault(entry_id, []).append(item)
        for rows_for_entry in knowledge.values():
            rows_for_entry.sort(key=lambda item: item.character_name)
        return knowledge

    def _visible_entry_ids(self) -> set[int]:
        """Public entries plus every entry a selected character has a row for.

        Staff (``is_staff``) see every entry: the Codex is the system that decides
        who has knowledge, and staff need to read the corpus as written (#3775).
        A GM is a story role, not staff, and reads as a player.

        One cheap query (the public-id set), deliberately uncached (ADR-0260):
        callers that need the set fetch it and may repeat the query within a
        request (e.g. ``CodexEntryViewSet`` calls this in both ``get_queryset``
        and ``get_serializer_context``).
        """
        user = self.request.user
        if user.is_authenticated and user.is_staff:
            return set(CodexEntry.objects.values_list("id", flat=True))
        public_ids = set(CodexEntry.objects.filter(is_public=True).values_list("id", flat=True))
        return public_ids | set(self._knowledge_by_entry())


class CodexLinksMixin(CodexVisibilityMixin):
    """A view whose rows link to codex entries, such as a character creation list (#5689).

    Puts the ids this reader may open in the serializer context, where
    ``VisibleEntryIdField`` and ``visible_grant_entry_ids`` read them, so a row names an
    entry only when the link to it would open.
    """

    def _selected_roster_entries(self) -> list[RosterEntry]:
        """Every character on the account: the link opens for the player if any of them knows
        the entry. ``?character=`` is the view's own filter here and may name a sheet."""
        if not self.request.user.is_authenticated:
            return []
        return self.request.user.get_available_roster_entries()

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["visible_entry_ids"] = self._visible_entry_ids()
        return context


class CodexCategoryViewSet(CodexVisibilityMixin, viewsets.ReadOnlyModelViewSet):
    """List and retrieve codex categories with a visible subtree."""

    serializer_class = CodexCategorySerializer
    permission_classes = [AllowAny]
    pagination_class = None

    def get_queryset(self):
        """Only categories with at least one visible subject."""
        visible_subject_ids = _subjects_with_visible_entries(self._visible_entry_ids())
        visible_category_ids = set(
            CodexSubject.objects.filter(parent=None, id__in=visible_subject_ids).values_list(
                "category_id", flat=True
            )
        )
        return CodexCategory.objects.filter(id__in=visible_category_ids).order_by(
            "display_order", "name"
        )

    @action(detail=False, methods=["get"])
    def tree(self, request):
        """Return visible categories with their visible top-level subjects.

        Children are loaded on demand via SubjectViewSet's ``children``
        action. This avoids deep nested prefetches that perform poorly.
        """
        visible_entry_ids = self._visible_entry_ids()
        visible_subject_ids = _subjects_with_visible_entries(visible_entry_ids)

        # Two flat queries (categories + top-level subjects with annotation),
        # grouped in Python via the serializer context.
        # We avoid Prefetch(to_attr=...) here because CodexCategory is a
        # SharedMemoryModel: a `to_attr` set during one request persists on
        # the cached instance, and Django's prefetch_related skips re-fetching
        # when the attribute already exists, leaking annotation values across
        # requests with different visibility sets.
        top_subjects = (
            CodexSubject.objects.filter(parent=None, id__in=visible_subject_ids)
            .annotate(
                has_children=Exists(
                    CodexSubject.objects.filter(parent=OuterRef("pk"), id__in=visible_subject_ids)
                ),
                # Canonical + visible filed entries, distinct per relation, so
                # the badge matches the listing (#2896). The two joins never
                # overlap: a filing under the entry's own home is invalid.
                entry_count=Count(
                    "entries", filter=Q(entries__id__in=visible_entry_ids), distinct=True
                )
                + Count(
                    "filed_entries",
                    filter=Q(filed_entries__entry_id__in=visible_entry_ids),
                    distinct=True,
                ),
            )
            .order_by("display_order", "name")
        )
        subjects_by_category: dict[int, list[CodexSubject]] = {}
        for subject in top_subjects:
            subjects_by_category.setdefault(subject.category_id, []).append(subject)

        categories = [
            category
            for category in CodexCategory.objects.order_by("display_order", "name")
            if category.id in subjects_by_category
        ]
        serializer = CodexCategoryTreeSerializer(
            categories,
            many=True,
            context={
                "visible_entry_ids": visible_entry_ids,
                "subjects_by_category": subjects_by_category,
            },
        )
        return Response(serializer.data)


class CodexSubjectViewSet(CodexVisibilityMixin, viewsets.ReadOnlyModelViewSet):
    """List and retrieve codex subjects with a visible subtree.

    A subject whose subtree holds no visible entry 404s on direct retrieve
    too -- its description must not be readable by probing ids.
    """

    serializer_class = CodexSubjectSerializer
    permission_classes = [AllowAny]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["category", "parent"]
    pagination_class = None

    def get_queryset(self):
        visible_subject_ids = _subjects_with_visible_entries(self._visible_entry_ids())
        return CodexSubject.objects.select_related("category", "parent", "breadcrumb_cache").filter(
            id__in=visible_subject_ids
        )

    @action(detail=True, methods=["get"])
    def children(self, request, pk=None):
        """Return visible children of a subject with has_children/entry_count.

        Used for lazy-loading tree expansion in the UI.
        """
        visible_entry_ids = self._visible_entry_ids()
        visible_subject_ids = _subjects_with_visible_entries(visible_entry_ids)
        # Resolved against the set already in hand rather than through
        # ``get_object()``, which would run ``get_queryset`` and pay the public-entry
        # query a second time. The list filterset (category/parent) is deliberately
        # not applied on this detail route.
        subject = get_object_or_404(CodexSubject, pk=pk, id__in=visible_subject_ids)

        children = (
            CodexSubject.objects.filter(parent=subject, id__in=visible_subject_ids)
            .annotate(
                has_children=Exists(
                    CodexSubject.objects.filter(parent=OuterRef("pk"), id__in=visible_subject_ids)
                ),
                # Same canonical + visible-filed count as the tree action, so
                # every badge agrees with the subject's listing (#2896).
                entry_count=Count(
                    "entries", filter=Q(entries__id__in=visible_entry_ids), distinct=True
                )
                + Count(
                    "filed_entries",
                    filter=Q(filed_entries__entry_id__in=visible_entry_ids),
                    distinct=True,
                ),
            )
            .order_by("display_order", "name")
        )

        serializer = CodexSubjectTreeSerializer(
            children, many=True, context={"visible_entry_ids": visible_entry_ids}
        )
        return Response(serializer.data)


class CodexEntryViewSet(CodexVisibilityMixin, viewsets.ReadOnlyModelViewSet):
    """List and retrieve codex entries with visibility control."""

    permission_classes = [AllowAny]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CodexEntryFilter
    # Entries are filtered by visibility and limited, so pagination is not needed for browse UI
    pagination_class = None

    def get_queryset(self):
        """Return only entries visible to the selected characters."""
        beginnings_holder = BeginningsCodexGrant.objects.filter(
            entry=OuterRef("pk"), is_perspective=True
        ).values("beginnings__name")[:1]
        tradition_holder = TraditionCodexGrant.objects.filter(
            entry=OuterRef("pk"), is_perspective=True
        ).values("tradition__name")[:1]
        return (
            CodexEntry.objects.select_related(
                "subject",
                "subject__category",
                "subject__breadcrumb_cache",
            )
            .filter(id__in=self._visible_entry_ids())
            .annotate(
                perspective_of=Coalesce(Subquery(beginnings_holder), Subquery(tradition_holder))
            )
        )

    def get_serializer_class(self):
        if self.action == "retrieve":
            return CodexEntryDetailSerializer
        return CodexEntryListSerializer

    def _filings_by_entry(self, entry_ids: set[int]) -> dict[int, list[CodexEntryFiling]]:
        """Map entry id -> its filing rows, each joined to its subject and breadcrumb.

        One flat query, grouped in Python. Deliberately not a
        ``prefetch_related`` attached to the ``CodexEntry`` instances: those
        are ``SharedMemoryModel`` rows held in the idmapper identity map, and
        Django's prefetch bookkeeping stamps the result onto the instance
        itself (``_prefetched_objects_cache``) - a later request that reuses
        the same cached instance under a different filter would see the
        first request's filings instead of its own (see
        feedback_prefetch_to_attr_leaks and ADR-0260).
        """
        if not entry_ids:
            return {}
        filings = CodexEntryFiling.objects.filter(entry_id__in=entry_ids).select_related(
            "subject", "subject__breadcrumb_cache"
        )
        by_entry: dict[int, list[CodexEntryFiling]] = {}
        for filing in filings:
            by_entry.setdefault(filing.entry_id, []).append(filing)
        return by_entry

    def get_serializer_context(self):
        """Pass the knowledge map, reader characters, and filing map to the serializers."""
        context = super().get_serializer_context()
        context["knowledge_by_entry"] = self._knowledge_by_entry()
        context["roster_entries"] = self._selected_roster_entries()
        visible_entry_ids = self._visible_entry_ids()
        filing_scope_ids = set(visible_entry_ids)
        if self.action == "retrieve":
            # A detail response serializes one entry; intersecting with the
            # visible set keeps the filing query scoped to it instead of
            # fetching filings for the whole visible corpus.
            try:
                filing_scope_ids &= {int(self.kwargs["pk"])}
            except (KeyError, TypeError, ValueError):
                filing_scope_ids = set()
            # The owner's companion rides the same visibility set (#4198): a line to
            # another entry is drawn only when the reader may open that entry.
            user = self.request.user
            context["companion_reader"] = CompanionReader(
                visible_entry_ids=frozenset(visible_entry_ids),
                is_staff=bool(user.is_authenticated and user.is_staff),
            )
        context["filings_by_entry"] = self._filings_by_entry(filing_scope_ids)
        return context
