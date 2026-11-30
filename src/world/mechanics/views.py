"""
Mechanics System Views

API viewsets for game mechanics.
"""

from django.db.models import Prefetch, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated

from world.mechanics.filters import (
    ChallengeInstanceFilter,
    ChallengeTemplateFilter,
    CharacterModifierFilter,
    ModifierTargetFilter,
    SituationInstanceFilter,
    SituationTemplateFilter,
)
from world.mechanics.models import (
    ChallengeApproach,
    ChallengeInstance,
    ChallengeTemplate,
    ChallengeTemplateConsequence,
    ChallengeTemplateProperty,
    CharacterModifier,
    ModifierCategory,
    ModifierTarget,
    SituationChallengeLink,
    SituationInstance,
    SituationTemplate,
)
from world.mechanics.serializers import (
    ChallengeInstanceSerializer,
    ChallengeTemplateDetailSerializer,
    ChallengeTemplateListSerializer,
    CharacterModifierSerializer,
    ModifierCategorySerializer,
    ModifierTargetListSerializer,
    ModifierTargetSerializer,
    SituationInstanceSerializer,
    SituationTemplateDetailSerializer,
    SituationTemplateListSerializer,
)


class ModifierCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve modifier categories."""

    queryset = ModifierCategory.objects.all()
    serializer_class = ModifierCategorySerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    pagination_class = None  # Small lookup table, no pagination needed


class ModifierTargetViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve modifier targets."""

    queryset = ModifierTarget.objects.select_related("category", "target_resonance").filter(
        is_active=True
    )
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ModifierTargetFilter
    pagination_class = None  # Lookup table

    def get_serializer_class(self):
        if self.action == "list":
            return ModifierTargetListSerializer
        return ModifierTargetSerializer


class CharacterModifierViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve the modifiers of the characters the requester plays.

    A modifier names where it came from: a card, which may be a secret one, or a
    striking feature's marking, which may be under clothing or behind a mask (#5283).
    None of the sheet's rules about who reads those run here, so the list is the
    character's own player's and staff's. Until #5283 any signed-in account could list
    every character's modifiers under the character's real name.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = CharacterModifier.objects.select_related(
        "character",
        "character__character",
        "target",
        "target__category",
        "source",
        "source__distinction_effect__distinction",
        "source__feature_trait",
        "source__feature_marking",
    )
    serializer_class = CharacterModifierSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CharacterModifierFilter

    def get_queryset(self) -> QuerySet[CharacterModifier]:
        """Staff read every character's; a player reads those of characters they play now."""
        queryset = super().get_queryset()
        if self.request.user.is_staff:
            return queryset
        return queryset.filter(
            character__roster_entry__tenures__player_data__account=self.request.user,
            character__roster_entry__tenures__end_date__isnull=True,
        ).distinct()


class MechanicsPagination(PageNumberPagination):
    """Standard pagination for mechanics endpoints."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


# ---------------------------------------------------------------------------
# Challenge & Situation ViewSets
# ---------------------------------------------------------------------------


class ChallengeTemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve challenge templates."""

    queryset = ChallengeTemplate.objects.select_related("category").order_by("name")
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ChallengeTemplateFilter
    pagination_class = MechanicsPagination

    def get_serializer_class(self):
        if self.action == "list":
            return ChallengeTemplateListSerializer
        return ChallengeTemplateDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "retrieve":
            qs = qs.prefetch_related(
                Prefetch(
                    "challenge_template_properties",
                    queryset=ChallengeTemplateProperty.objects.select_related("property"),
                    to_attr="cached_template_properties",
                ),
                Prefetch(
                    "approaches",
                    queryset=ChallengeApproach.objects.select_related("application", "check_type"),
                    to_attr="cached_approaches",
                ),
                Prefetch(
                    "challenge_consequences",
                    queryset=ChallengeTemplateConsequence.objects.select_related("consequence"),
                    to_attr="cached_consequences",
                ),
            )
        return qs


class ChallengeInstanceViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve challenge instances."""

    queryset = ChallengeInstance.objects.select_related(
        "template", "location", "target_object"
    ).order_by("-pk")
    serializer_class = ChallengeInstanceSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ChallengeInstanceFilter
    pagination_class = MechanicsPagination


class SituationTemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve situation templates."""

    queryset = SituationTemplate.objects.select_related("category").order_by("name")
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = SituationTemplateFilter
    pagination_class = MechanicsPagination

    def get_serializer_class(self):
        if self.action == "list":
            return SituationTemplateListSerializer
        return SituationTemplateDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "retrieve":
            qs = qs.prefetch_related(
                Prefetch(
                    "challenge_links",
                    queryset=SituationChallengeLink.objects.select_related("challenge_template"),
                    to_attr="cached_challenge_links",
                ),
            )
        return qs


class SituationInstanceViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve situation instances."""

    queryset = SituationInstance.objects.select_related("template", "location").order_by("-pk")
    serializer_class = SituationInstanceSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = SituationInstanceFilter
    pagination_class = MechanicsPagination
