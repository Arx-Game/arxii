"""ViewSet for the read-only battle aggregate API (#2009)."""

from __future__ import annotations

from typing import Any

from django.db.models import Prefetch, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import Serializer
from rest_framework.viewsets import ReadOnlyModelViewSet

from web.api.mixins import ActingPersonaMixin
from world.battles.models import (
    Battle,
    BattleActionDeclaration,
    BattleMapBlueprint,
    BattleParticipant,
    BattlePlace,
    BattleSide,
    BattleUnit,
    BattleUnitTemplate,
    BattleUnitTemplateCapability,
    BlueprintBattlePlace,
    BlueprintFortification,
    Fortification,
)
from world.battles.serializers import (
    BattleDetailSerializer,
    BattleListSerializer,
    BattleMapBlueprintSerializer,
    BattleUnitTemplateSerializer,
)
from world.conditions.models import ConditionInstance
from world.gm.permissions import HasGMTrust
from world.mechanics.models import Property
from world.scenes.models import Scene
from world.societies.models import LegendEntry
from world.stories.pagination import StandardResultsSetPagination


class BattleViewSet(ActingPersonaMixin, ReadOnlyModelViewSet):
    """Read-only battle aggregate API — list (slim) and detail (full aggregate).

    Scene-gated exactly like ``CombatEncounterViewSet`` (world/combat/views.py):
    a Battle is a 1:1 extension of scenes.Scene (world/battles/models.py), so
    scene read-visibility alone decides who may see a battle. No participant
    union needed — enlisting in a battle has no bearing here independent of
    scene visibility.
    """

    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["scene", "outcome"]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type[Serializer]:
        if self.action == "list":
            return BattleListSerializer
        return BattleDetailSerializer

    def _detail_prefetches(self) -> list[Prefetch]:
        """Explicit ``to_attr``-cached prefetches for the retrieve-only nested aggregate.

        Every relation the detail serializer nests (sides/places/units/
        participants, plus places' fortifications and the battle's scene-scoped
        deeds) is loaded via a ``Prefetch`` with ``to_attr`` — never a bare
        string — so the serializer's cache reads cost zero extra queries
        (repo-wide PREFETCH_STRING rule).
        ``BattleSideSerializer``/``BattlePlaceSerializer``/etc. read the
        matching ``cached_*`` attrs via their ``source=`` kwarg.
        """
        return [
            Prefetch(
                "sides",
                queryset=BattleSide.objects.select_related("covenant"),
                to_attr="cached_sides",
            ),
            Prefetch(
                "places",
                queryset=BattlePlace.objects.select_related(
                    "battle", "combat_encounter__scene"
                ).prefetch_related(
                    Prefetch(
                        "fortifications",
                        queryset=Fortification.objects.all(),
                        to_attr="cached_fortifications",
                    ),
                ),
                to_attr="cached_places",
            ),
            Prefetch("units", queryset=BattleUnit.objects.all(), to_attr="cached_units"),
            Prefetch(
                "participants",
                queryset=BattleParticipant.objects.select_related(
                    "character_sheet",
                    "character_sheet__character",
                    "character_sheet__character__display_data",
                    "character_sheet__active_alternate_self",
                    "character_sheet__active_alternate_self__alternate_self",
                    "character_sheet__form_state__active_fake_overlay",
                ).prefetch_related(
                    # #2196: prefetch the character's active condition instances so
                    # resolve_thumbnail() doesn't fire per-participant queries.
                    Prefetch(
                        "character_sheet__character__condition_instances",
                        queryset=ConditionInstance.objects.select_related(
                            "condition", "current_stage"
                        ).filter(
                            is_suppressed=False,
                            resolved_at__isnull=True,
                        ),
                        to_attr="cached_active_conditions",
                    ),
                    # #3389: BattleParticipantSerializer.get_declared_this_round
                    # reads this to_attr against the current_round
                    # BattleDetailSerializer.to_representation puts in the shared
                    # serializer context, instead of a per-participant query.
                    Prefetch(
                        "declarations",
                        queryset=BattleActionDeclaration.objects.all(),
                        to_attr="cached_declarations",
                    ),
                ),
                to_attr="cached_participants",
            ),
            # Deeds scoped to the battle's backing scene (#1735). LegendEntry.scene
            # has related_name="legend_entries" on Scene, so the prefetch path is
            # scene__legend_entries. The to_attr lands on the Scene instance, which
            # BattleDetailSerializer.get_deeds reads as obj.scene.cached_deeds.
            Prefetch(
                "scene__legend_entries",
                queryset=LegendEntry.objects.filter(is_active=True)
                .select_related("persona")
                .order_by("-created_at"),
                to_attr="cached_deeds",
            ),
        ]

    def _base_queryset(self) -> QuerySet[Battle]:
        qs = Battle.objects.select_related("scene").order_by("-created_at")
        if self.action == "retrieve":
            qs = qs.prefetch_related(*self._detail_prefetches())
        return qs

    def get_queryset(self) -> QuerySet[Battle]:
        return self._filter_readable(self._base_queryset())

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        # The sheet of the character this tab plays (``acting_persona``):
        # BattleParticipantSerializer.is_mine marks only that row, instead of sending every
        # participant's sheet id (#5290). A request with no character marks none, never every
        # character the account plays.
        persona = self.acting_persona
        context["character_sheet_ids"] = (
            {persona.character_sheet.pk} if persona is not None else set()
        )
        return context

    def _filter_readable(self, qs: QuerySet[Battle]) -> QuerySet[Battle]:
        """Restrict list/retrieve to battles whose scene the caller may view.

        Exact shape of ``CombatEncounterViewSet._filter_readable``
        (world/combat/views.py:262-273) — staff see everything; everyone else
        is scoped to ``Scene.objects.viewable_by``, the single source of truth
        for scene read-visibility.
        """
        user = self.request.user
        if user.is_staff:
            return qs
        return qs.filter(scene__in=Scene.objects.viewable_by(user)).distinct()


class BattleMapBlueprintViewSet(ReadOnlyModelViewSet):
    """Read-only GM staging catalog of reusable battle-map layouts (#2010).

    JUNIOR-trust GMs (or staff) browse this catalog rather than inventing
    terrain/fortification layouts from scratch when staging a Battle; see
    ``world.battles.models.BattleMapBlueprint``.
    """

    serializer_class = BattleMapBlueprintSerializer
    permission_classes = [HasGMTrust]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["is_active"]
    pagination_class = StandardResultsSetPagination

    def get_queryset(self) -> QuerySet[BattleMapBlueprint]:
        return BattleMapBlueprint.objects.order_by("name").prefetch_related(
            Prefetch(
                "places",
                queryset=BlueprintBattlePlace.objects.order_by("name").prefetch_related(
                    Prefetch(
                        "fortifications",
                        queryset=BlueprintFortification.objects.all(),
                        to_attr="cached_fortifications",
                    ),
                ),
                to_attr="cached_places",
            ),
        )


class BattleUnitTemplateViewSet(ReadOnlyModelViewSet):
    """Read-only GM staging catalog of reusable unit stat blocks (#2010).

    JUNIOR-trust GMs (or staff) browse this catalog rather than authoring
    strength/morale/property/capability values from scratch when staging a
    Battle; see ``world.battles.models.BattleUnitTemplate``.
    """

    serializer_class = BattleUnitTemplateSerializer
    permission_classes = [HasGMTrust]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["is_active"]
    pagination_class = StandardResultsSetPagination

    def get_queryset(self) -> QuerySet[BattleUnitTemplate]:
        return BattleUnitTemplate.objects.order_by("name").prefetch_related(
            Prefetch(
                "capability_values",
                queryset=BattleUnitTemplateCapability.objects.select_related("capability"),
                to_attr="cached_capability_values",
            ),
        )

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """List a page of templates, reading each one's properties from one query.

        Properties are identity-mapped rows that templates share, so a ``Prefetch`` of
        them would hand one row's prefetch bookkeeping to every template that lists it.
        The through rows are read once for the page instead and handed to the serializer.
        """
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        templates = list(queryset) if page is None else page
        context = {
            **self.get_serializer_context(),
            "properties_by_template": self._properties_by_template(templates),
        }
        serializer = self.get_serializer(templates, many=True, context=context)
        if page is None:
            return Response(serializer.data)
        return self.get_paginated_response(serializer.data)

    @staticmethod
    def _properties_by_template(templates: list[BattleUnitTemplate]) -> dict[int, list[Property]]:
        """Map each template's id to its properties, ordered by name, in one query."""
        through = BattleUnitTemplate.properties.through
        links = (
            through.objects.filter(battleunittemplate__in=templates)
            .select_related("property")
            .order_by("property__name")
        )
        by_template: dict[int, list[Property]] = {template.pk: [] for template in templates}
        for link in links:
            by_template[link.battleunittemplate_id].append(link.property)
        return by_template
