"""API views for the achievements system."""

from django.db.models import Prefetch, Q
import django_filters
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import SearchFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.viewsets import ReadOnlyModelViewSet

from world.achievements.models import (
    Achievement,
    AchievementReward,
    CharacterAchievement,
    Discovery,
    PersonaTitle,
)
from world.achievements.serializers import (
    AchievementListSerializer,
    AchievementSerializer,
    CharacterAchievementSerializer,
    PersonaTitleSerializer,
)
from world.scenes.constants import PersonaType
from world.scenes.persona_display import sheet_id_for_request
from world.stories.pagination import StandardResultsSetPagination


class AchievementViewSet(ReadOnlyModelViewSet):
    """
    ViewSet for listing and retrieving achievements.

    Returns active achievements that are either visible (not hidden) or
    have been earned by the requesting user's characters.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["name", "description"]

    def get_queryset(self):  # type: ignore[override]
        """Return active achievements visible to the requesting user."""
        qs = Achievement.objects.filter(is_active=True)
        earned_ids = CharacterAchievement.objects.filter(
            character_sheet__roster_entry__tenures__player_data__account=self.request.user,
            character_sheet__roster_entry__tenures__end_date__isnull=True,
        ).values_list("achievement_id", flat=True)
        return qs.filter(hidden=False) | qs.filter(id__in=earned_ids)

    def get_serializer_class(self):  # type: ignore[override]
        """Use list serializer for list action, full serializer for detail."""
        if self.action == "list":
            return AchievementListSerializer
        return AchievementSerializer


class CharacterAchievementViewSet(ReadOnlyModelViewSet):
    """
    ViewSet for listing character achievements.

    Returns achievements earned by characters, filterable by character_sheet.
    """

    serializer_class = CharacterAchievementSerializer
    permission_classes = [IsAuthenticated]
    # Paginated (2026-07 audit): the character_sheet filter is optional, so a
    # bare GET returned every character-achievement row game-wide.
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["character_sheet"]

    def get_queryset(self):  # type: ignore[override]
        """Return character achievements with related data prefetched.


        ``achievement__discovery`` is select_related so ``is_discoverer()`` can read
        ``discovered_by_tenure_id`` for free; the shared-co-discoverer M2M is
        prefetched onto ``Discovery.cached_shared_tenures`` so no row triggers an
        extra query for the shared-credit check (#3055 -- replaces the old
        ``discovery`` FK select_related).
        """
        return CharacterAchievement.objects.select_related(
            "achievement", "achievement__discovery"
        ).prefetch_related(
            Prefetch(
                "achievement__rewards",
                queryset=AchievementReward.objects.select_related("reward"),
                to_attr="cached_rewards",
            ),
            Prefetch(
                "achievement__discovery__shared_with_tenures",
                to_attr="cached_shared_tenures",
            ),
        )

    def filter_queryset(self, queryset):  # type: ignore[override]
        """Leave out a first discovery made under a face this viewer may not link (#5403).

        Naming the character in the question and the face in the answer says who wore it.
        """
        filtered = super().filter_queryset(queryset)
        return filtered.exclude(_credited_to_a_face_not_linked(self.request))


def _credited_to_a_face_not_linked(request: Request) -> Q:
    """The rows whose first discovery names a face this viewer may not link to them."""
    hidden = Q(pk__in=[])
    # At most one discovery an achievement, and only those made under another face.
    face_credits = Discovery.discoverer_faces.through.objects.exclude(
        persona__persona_type=PersonaType.PRIMARY
    ).select_related("persona", "discovery")
    for credit in face_credits:
        face = credit.persona
        sheet_id = face.character_sheet_id
        if sheet_id_for_request(request, sheet_id=sheet_id, face=face) is None:
            hidden |= Q(character_sheet_id=sheet_id, achievement_id=credit.discovery.achievement_id)
    return hidden


class PersonaTitleFilterSet(django_filters.FilterSet):
    """Filter ``PersonaTitle`` by owning persona only (#3466).

    ``persona`` is declared explicitly (rather than left to the ``Meta.fields``
    auto-generated filter) so it can be marked ``required``: this view has no pagination
    (see ``PersonaTitleViewSet``), so an unfiltered ``GET`` would otherwise return every
    ``PersonaTitle`` row in the database, unbounded (a correctness/load bug, not a privacy
    one -- the serializer exposes no owner field). ``DjangoFilterBackend.raise_exception``
    defaults to True, so a missing/invalid ``persona`` becomes an HTTP 400 with a clear
    per-field message, not a silent full-table scan.

    Deliberately NOT filterable by ``character_sheet``: traversing from a sheet to
    ALL of its personas would return a masked persona's titles alongside the primary's,
    reopening exactly the sheet-to-mask link this retarget exists to close. Titles are
    persona-scoped now, so ``?persona=<id>`` is the honest (and only safe) parameter.
    """

    persona = django_filters.NumberFilter(
        required=True, help_text="Persona id (required) -- returns that persona's earned titles."
    )

    class Meta:
        model = PersonaTitle
        fields = ["persona"]


class PersonaTitleViewSet(ReadOnlyModelViewSet):
    """List a persona's earned, displayable titles (#1522, #3466).

    Titles are cosmetic and public — a character shows them off — so any authenticated user can
    read any persona's titles. Filter by ``persona`` (== Persona pk, required). Not filterable by
    character sheet on purpose — see ``PersonaTitleFilterSet``.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = PersonaTitleSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PersonaTitleFilterSet

    def get_queryset(self):  # type: ignore[override]
        """Earned titles with the title's reward/deed prefetched, newest first."""
        return PersonaTitle.objects.select_related("reward", "legend_entry").order_by("-earned_at")
