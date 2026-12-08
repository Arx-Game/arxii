"""DRF viewsets for the missions authoring API (Phase D).

D1 ships ``MissionTemplateViewSet`` — staff-only browse + detail. D2
adds editor CRUD for nodes / options / routes / candidates / rewards.
D3 adds the giver library. D4 adds the visibility flip + copy +
staff-power actions. D5 adds the predicate-tree API.

Every viewset in this module uses the project conventions:
- Authoring viewsets (template + its node/option/route/candidate/reward
  children, plus category/predicate-leaf browse) use
  ``IsAuthenticated + IsStaffOrScenarioOwner`` (401 vs 403 split): staff get
  full access, a GM with their own StoryScenario (#3565) is scoped to it via
  ``ScenarioScopedQuerysetMixin``/``ScenarioOwnedChildMixin`` (see
  ``world.missions.permissions``). ``MissionGiverViewSet`` and
  ``MissionInstanceViewSet`` stay ``IsAuthenticated + IsAdminUser``
  (staff-only ops surfaces, not authoring) - ``IsAdminUser`` is DRF's
  built-in check on ``request.user.is_staff``.
- A ``FilterSet`` (never raw request.query_params).
- Explicit ``.order_by(...)`` for stable pagination.
- ``ModelViewSet`` when full CRUD applies; ``ReadOnlyModelViewSet`` for
  pure browse; ``viewsets.ViewSet`` + ``@extend_schema`` for non-CRUD
  surfaces per project_drf_spectacular_viewset_break.
"""

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet

from django.db import IntegrityError
from django.db.models import Exists, OuterRef, ProtectedError, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from world.combat.models import EncounterOutcomeMapping
from world.missions.filters import (
    MissionGiverFilterSet,
    MissionNodeFilterSet,
    MissionOptionFilterSet,
    MissionOptionRouteCandidateFilterSet,
    MissionOptionRouteFilterSet,
    MissionOptionRouteRewardFilterSet,
    MissionTemplateFilterSet,
    OutcomeTierFilterSet,
)
from world.missions.models import (
    MissionCategory,
    MissionGiver,
    MissionInstance,
    MissionNode,
    MissionOption,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionOptionRouteReward,
    MissionTemplate,
)
from world.missions.permissions import (
    IsStaffOrScenarioOwner,
    scenario_scope_q,
    user_leads_template,
)
from world.missions.serializers import (
    BeatResolveRequestSerializer,
    BeatViewSerializer,
    BoardPostingSerializer,
    BoardTakeRequestSerializer,
    GraphCheckSerializer,
    GroupBeatResultSerializer,
    GroupPickRequestSerializer,
    GroupVoteRequestSerializer,
    JournalEntrySerializer,
    MissionAbandonResultSerializer,
    MissionCategorySerializer,
    MissionGiverSerializer,
    MissionInstanceSerializer,
    MissionInviteRequestSerializer,
    MissionInviteRespondSerializer,
    MissionInviteResultSerializer,
    MissionNodeSerializer,
    MissionOptionRouteCandidateSerializer,
    MissionOptionRouteRewardSerializer,
    MissionOptionRouteSerializer,
    MissionOptionSerializer,
    MissionReportRequestSerializer,
    MissionReportResultSerializer,
    MissionTemplateDetailSerializer,
    MissionTemplateSerializer,
    OpportunitiesSerializer,
    OutcomeTierSerializer,
    PendingMissionInviteSerializer,
    ResolvedBeatSerializer,
    SupportDeclareRequestSerializer,
    TaleRequestSerializer,
)
from world.predicates.catalog import leaf_catalog
from world.scenes.name_search import worn_persona_of_sheet
from world.traits.models import CheckOutcome, ResultChartOutcome


class MissionStudioPagination(PageNumberPagination):
    """Shared pagination for the missions authoring API."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class ScenarioScopedQuerysetMixin:
    """``get_queryset`` narrowed to a non-staff caller's ``scenario_scope_q`` (#3565).

    Every authoring viewset (template + its node/option/route/candidate/
    reward children) mixes this in. ``template_prefix`` is the FK path from
    the queried model to its owning MissionTemplate (empty string on
    MissionTemplateViewSet itself); ``MissionOptionRouteRewardViewSet``
    overrides ``get_queryset`` directly instead (its parent is XOR
    route/candidate, so it needs the OR of two prefixes).
    """

    template_prefix: str = ""

    def get_queryset(self) -> QuerySet:
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        return qs.filter(scenario_scope_q(user, self.template_prefix))


class ScenarioOwnedChildMixin:
    """``perform_create``/``perform_update`` ownership gate for scenario-graph
    child viewsets (#3565).

    DRF never calls ``has_object_permission`` on create (the row doesn't
    exist yet) -- ``IsStaffOrScenarioOwner.has_permission`` only checks
    ``scenario_owner_can_create``. On update, ``has_object_permission`` only
    checks the OLD parent (the object as it exists pre-write) -- a PATCH that
    re-points the parent FK (e.g. ``{"template": <other pk>}`` on a node, or
    the equivalent one level down for option/route/candidate/reward) would
    otherwise let a non-staff owner move authored content into a template
    they do not lead. This mixin is where BOTH the create-time and the
    write-time (target) ownership check actually happen: resolve the parent
    MissionTemplate the row will belong to AFTER the write from the
    validated payload -- falling back to the pre-existing instance's current
    parent when the FK isn't in this particular payload (an update that
    doesn't touch the parent FK) -- via ``parent_template`` (implemented per
    viewset, one shared entry point for both paths) and reject unless staff
    or ``user_leads_template``.
    """

    def parent_template(self, validated_data: dict, instance: Any = None) -> MissionTemplate:
        raise NotImplementedError

    def _check_parent_ownership(self, serializer: BaseSerializer, instance: object) -> None:
        user = self.request.user
        if not user.is_staff:
            template = self.parent_template(serializer.validated_data, instance)
            if not user_leads_template(user, template):
                msg = "Only the Lead GM of this scenario's story or staff may add to it."
                raise PermissionDenied(msg)

    def perform_create(self, serializer: BaseSerializer) -> None:
        self._check_parent_ownership(serializer, None)
        serializer.save()

    def perform_update(self, serializer: BaseSerializer) -> None:
        self._check_parent_ownership(serializer, serializer.instance)
        serializer.save()


class ProtectedDeleteMixin:
    """``destroy`` answers 409 with a plain message instead of 500 when a run recorded the row.

    A mission run's deed records PROTECT the node/option they were made on, so
    deleting one raises ``ProtectedError``. ``protected_message`` names what the
    author tried to delete (#4558).
    """

    protected_message: str = ""

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"detail": self.protected_message}, status=status.HTTP_409_CONFLICT)


class MissionTemplateViewSet(ScenarioScopedQuerysetMixin, viewsets.ModelViewSet):
    """Staff + scenario-owner browse/edit endpoint for MissionTemplate rows (#3565).

    List: paginated, filterable (see MissionTemplateFilterSet), ordered
    by primary key for stable pagination. Non-staff callers are scoped by
    ``ScenarioScopedQuerysetMixin`` to templates their own StoryScenario owns
    plus anything OPEN and within their GM-level risk ceiling; template
    CREATE stays staff-only -- a scenario template is only ever minted
    through ``POST /api/beats/{id}/scenario/`` (``scenario_owner_can_create``
    is False here, so ``IsStaffOrScenarioOwner`` 403s a non-staff POST).

    Detail (D1.3, pending): returns the §5 footprint — lifetime
    completions + currently-active MissionInstance rows + their current
    node — via a custom action overriding ``retrieve()``.

    Editor CRUD on nodes / options / routes is in dedicated viewsets
    (per "separate ViewSet for related-model CRUD" rule); this viewset
    only mutates MissionTemplate's own fields.
    """

    # `prefetch_related("categories")` is intentionally a bare string here
    # rather than `Prefetch(..., to_attr=...)`: DRF's default M2M serialization
    # reads `.categories.all()`, which uses the prefetched cache for bare-string
    # prefetches. Switching to `to_attr` would require a custom serializer field
    # to read from the alias, which is more code than the perf win warrants for
    # a simple PK-list M2M.
    queryset = (
        MissionTemplate.objects.all()
        .select_related("story_scenario", "story_scenario__story")
        .prefetch_related("categories")  # noqa: PREFETCH_STRING
        .order_by("pk")
    )
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionTemplateFilterSet
    template_prefix = ""
    scenario_owner_can_create = False

    def template_of(self, obj: MissionTemplate) -> MissionTemplate:
        return obj

    def get_serializer_class(self) -> type[BaseSerializer[MissionTemplate]]:
        """Detail (retrieve) uses the augmented serializer; list+CRUD use the basic one.

        ``MissionTemplateDetailSerializer`` extends the list serializer with
        the §5 footprint (lifetime completions + active instances). All
        other actions use the lighter list serializer.
        """
        if self.action == "retrieve":
            return MissionTemplateDetailSerializer
        return MissionTemplateSerializer

    @extend_schema(responses=GraphCheckSerializer)
    @action(detail=True, methods=("GET",), url_path="graph-check")
    def graph_check(self, request: Request, pk: int | None = None) -> Response:
        """What is wrong with this mission's graph (#4558); warns, never blocks a save.

        Scoped exactly like template retrieve: ``get_object`` applies the
        caller's queryset scope and object permission.
        """
        from world.missions.services.graph_check import check_mission_graph  # noqa: PLC0415

        problems = check_mission_graph(self.get_object())
        return Response(GraphCheckSerializer({"problems": problems}).data)

    @action(detail=True, methods=("POST",), permission_classes=[IsAuthenticated, IsAdminUser])
    def copy(self, request: Request, pk: int | None = None) -> Response:
        """D4.2 — duplicate this template + its full graph.

        POST body: ``{"new_name": str}`` — optional. If absent, the
        service auto-suffixes the source name via next_available_name
        (``"Heist (copy)"``, ``"Heist (copy) 2"``, ...). All copied
        flavor fields are flagged ``needs_rewrite``.
        """
        from world.missions.services.copy import copy_template  # noqa: PLC0415

        source = self.get_object()
        new_name = request.data.get("new_name")
        if new_name is not None and not new_name.strip():
            return Response(
                {"new_name": ["May not be blank."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        new_template = copy_template(source, new_name=new_name)
        serializer = MissionTemplateSerializer(new_template, context={"request": request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=("POST",), permission_classes=[IsAuthenticated, IsAdminUser])
    def assign(self, request: Request, pk: int | None = None) -> Response:
        """D4.3 — staff-power: drop this mission on a character.

        POST body: ``{"character": <ObjectDB pk>}``. Bypasses all
        availability filters (visibility / predicate / cooldown / level
        band) — operator gesture, not a normal acceptance flow. Returns
        the new MissionInstance shape.
        """
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        from world.missions.services.run import staff_assign_mission  # noqa: PLC0415

        template = self.get_object()
        character_id = request.data.get("character")
        if not character_id:
            return Response(
                {"detail": "character (ObjectDB pk) is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            character = ObjectDB.objects.get(pk=character_id)
        except ObjectDB.DoesNotExist:
            return Response(
                {"detail": f"No character with pk={character_id}."},
                status=status.HTTP_404_NOT_FOUND,
            )
        instance = staff_assign_mission(template, character)
        serializer = MissionInstanceSerializer(instance, context={"request": request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# D2 editor CRUD viewsets — one per nested model, each a full ModelViewSet
# (list/retrieve/create/update/partial-update/destroy). Filtered by parent
# FK (template/node/option/route) via the per-model FilterSets. Staff, or a
# GM writing within their own StoryScenario's scope (#3565) - see
# ScenarioScopedQuerysetMixin / ScenarioOwnedChildMixin / IsStaffOrScenarioOwner.
# ---------------------------------------------------------------------------


# A copy whose key is already used in the mission hits the template-key unique
# constraint; the copy service is atomic, so nothing is left half-copied.
_COPY_KEY_TAKEN = "Another node in this mission already uses that key."
_COPY_PREFIX_TAKEN = (
    "A copied node's key would match one already in this mission. Choose another prefix."
)


class MissionNodeViewSet(
    ProtectedDeleteMixin,
    ScenarioOwnedChildMixin,
    ScenarioScopedQuerysetMixin,
    viewsets.ModelViewSet,
):
    """Editor CRUD for MissionNode rows."""

    protected_message = "This node can't be deleted: a mission run has already recorded it."

    queryset = MissionNode.objects.all().order_by("pk")
    serializer_class = MissionNodeSerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionNodeFilterSet
    template_prefix = "template__"
    scenario_owner_can_create = True

    def template_of(self, obj: MissionNode) -> MissionTemplate:
        return obj.template

    def parent_template(self, validated_data: dict, instance: Any = None) -> MissionTemplate:
        template = validated_data.get("template")
        if template is not None:
            return template
        return instance.template

    @action(detail=True, methods=("POST",))
    def copy(self, request: Request, pk: str | None = None) -> Response:
        """D4.2 — duplicate this single node within its template.

        POST body: ``{"new_key": str}``. Routes keep their original
        target_node FKs; the copy is "stuck" until the author re-wires.
        Useful for "duplicate this entry and tweak."
        """
        from world.missions.services.copy import copy_node  # noqa: PLC0415

        source = self.get_object()
        new_key = request.data.get("new_key")
        if not new_key:
            return Response(
                {"detail": "new_key is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            new_node = copy_node(source, new_key=new_key)
        except IntegrityError:
            return Response({"detail": _COPY_KEY_TAKEN}, status=status.HTTP_400_BAD_REQUEST)
        serializer = MissionNodeSerializer(new_node, context={"request": request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=("POST",), url_path="copy-subtree")
    def copy_subtree(self, request: Request, pk: str | None = None) -> Response:
        """D4.2 — duplicate this node + every downstream reachable node.

        POST body: ``{"new_key_prefix": str}``. Routes within the copied
        set are re-pointed to copies; routes targeting external nodes
        keep the original pointer + needs_rewrite flag.
        """
        from world.missions.services.copy import copy_subtree  # noqa: PLC0415

        source = self.get_object()
        new_key_prefix = request.data.get("new_key_prefix")
        if not new_key_prefix:
            return Response(
                {"detail": "new_key_prefix is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            new_node = copy_subtree(source, new_key_prefix=new_key_prefix)
        except IntegrityError:
            return Response({"detail": _COPY_PREFIX_TAKEN}, status=status.HTTP_400_BAD_REQUEST)
        serializer = MissionNodeSerializer(new_node, context={"request": request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class MissionOptionViewSet(
    ProtectedDeleteMixin,
    ScenarioOwnedChildMixin,
    ScenarioScopedQuerysetMixin,
    viewsets.ModelViewSet,
):
    """Editor CRUD for MissionOption rows (authored + challenge-sourced)."""

    protected_message = "This option can't be deleted: a mission run has already recorded it."

    queryset = MissionOption.objects.all().order_by("pk")
    serializer_class = MissionOptionSerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionOptionFilterSet
    template_prefix = "node__template__"
    scenario_owner_can_create = True

    def template_of(self, obj: MissionOption) -> MissionTemplate:
        return obj.node.template

    def parent_template(self, validated_data: dict, instance: Any = None) -> MissionTemplate:
        node = validated_data.get("node")
        if node is not None:
            return node.template
        return instance.node.template


class MissionOptionRouteViewSet(
    ScenarioOwnedChildMixin, ScenarioScopedQuerysetMixin, viewsets.ModelViewSet
):
    """Editor CRUD for MissionOptionRoute (one row per option per outcome tier)."""

    queryset = MissionOptionRoute.objects.all().order_by("pk")
    serializer_class = MissionOptionRouteSerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionOptionRouteFilterSet
    template_prefix = "option__node__template__"
    scenario_owner_can_create = True

    def template_of(self, obj: MissionOptionRoute) -> MissionTemplate:
        return obj.option.node.template

    def parent_template(self, validated_data: dict, instance: Any = None) -> MissionTemplate:
        option = validated_data.get("option")
        if option is not None:
            return option.node.template
        return instance.option.node.template


class MissionOptionRouteCandidateViewSet(
    ScenarioOwnedChildMixin, ScenarioScopedQuerysetMixin, viewsets.ModelViewSet
):
    """Editor CRUD for MissionOptionRouteCandidate (random-set rolls)."""

    queryset = MissionOptionRouteCandidate.objects.all().order_by("pk")
    serializer_class = MissionOptionRouteCandidateSerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionOptionRouteCandidateFilterSet
    template_prefix = "route__option__node__template__"
    scenario_owner_can_create = True

    def template_of(self, obj: MissionOptionRouteCandidate) -> MissionTemplate:
        return obj.route.option.node.template

    def parent_template(self, validated_data: dict, instance: Any = None) -> MissionTemplate:
        route = validated_data.get("route")
        if route is not None:
            return route.option.node.template
        return instance.route.option.node.template


class MissionOptionRouteRewardViewSet(ScenarioOwnedChildMixin, viewsets.ModelViewSet):
    """Editor CRUD for MissionOptionRouteReward rows (XOR route/candidate parent).

    The parent template lives behind an XOR FK (route OR candidate), so
    ``get_queryset`` ORs ``scenario_scope_q`` over both prefixes instead of
    using ``ScenarioScopedQuerysetMixin``'s single ``template_prefix``.
    """

    queryset = MissionOptionRouteReward.objects.all().order_by("pk")
    serializer_class = MissionOptionRouteRewardSerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionOptionRouteRewardFilterSet
    scenario_owner_can_create = True

    def get_queryset(self) -> QuerySet:
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        return qs.filter(
            scenario_scope_q(user, "route__option__node__template__")
            | scenario_scope_q(user, "candidate__route__option__node__template__")
        )

    def template_of(self, obj: MissionOptionRouteReward) -> MissionTemplate:
        if obj.route_id is not None:
            return obj.route.option.node.template
        return obj.candidate.route.option.node.template

    def parent_template(self, validated_data: dict, instance: Any = None) -> MissionTemplate:
        route = validated_data.get("route")
        if route is not None:
            return route.option.node.template
        candidate = validated_data.get("candidate")
        if candidate is not None:
            return candidate.route.option.node.template
        # Neither FK in this payload (a PATCH not touching the parent) --
        # fall back to the pre-existing instance's current parent.
        if instance is not None:
            if instance.route_id is not None:
                return instance.route.option.node.template
            return instance.candidate.route.option.node.template
        msg = "One of route or candidate is required."
        raise KeyError(msg)


class MissionInstanceViewSet(
    viewsets.mixins.ListModelMixin,
    viewsets.mixins.RetrieveModelMixin,
    viewsets.mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Staff-power read + delete for MissionInstance rows.

    No create endpoint — instances are spawned by ``accept_mission``
    (player flow), ``staff_assign_mission`` (D4.3 assign action above),
    or future Beat-driven launches. The Studio's "remove a stuck instance"
    operation uses DELETE here.

    No update endpoint — instance state is the tuple of (current_node +
    snapshots + deeds) per design §7 invariant; the Studio doesn't mutate
    it directly.
    """

    queryset = MissionInstance.objects.all().order_by("pk")
    serializer_class = MissionInstanceSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = MissionStudioPagination


class MissionCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    """Browse of seeded MissionCategory rows -- staff or any GM (#3565).

    Categories are managed via fixture/admin — no authoring endpoints.
    Read-only, so there is nothing here to scope by ownership; a GM authoring
    their own scenario needs the same category list staff use for the
    multi-select on the create page and the edit-categories dialog.
    """

    queryset = MissionCategory.objects.all().order_by("display_order", "name")
    serializer_class = MissionCategorySerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    filter_backends = []
    pagination_class = MissionStudioPagination
    # No create endpoint on a ReadOnlyModelViewSet, but IsStaffOrScenarioOwner.
    # has_permission still reads this attribute for a would-be POST (DRF runs
    # permission checks before routing 405s) -- declared False, never reached.
    scenario_owner_can_create = False


class OutcomeTierViewSet(viewsets.mixins.ListModelMixin, viewsets.GenericViewSet):
    """The check outcome tiers a route can key on, worst to best (#4558).

    Only tiers a result chart or an encounter outcome mapping actually names
    are listed; a tier nothing can ever roll would be a route that never fires.
    Same audience as the category browse: staff or any GM.
    """

    queryset = (
        CheckOutcome.objects.filter(
            Exists(ResultChartOutcome.objects.filter(outcome=OuterRef("pk")))
            | Exists(EncounterOutcomeMapping.objects.filter(check_outcome=OuterRef("pk")))
        )
        .annotate(
            rolled_by_checks=Exists(ResultChartOutcome.objects.filter(outcome=OuterRef("pk")))
        )
        .order_by("success_level", "pk")
    )
    serializer_class = OutcomeTierSerializer
    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OutcomeTierFilterSet
    # List only; declared False for the permission class's POST check (never reached).
    scenario_owner_can_create = False


# ---------------------------------------------------------------------------
# D5 predicate-tree API — list the registry's available leaf types so the
# Mission Studio's predicate-tree builder can render leaf-type dropdowns.
# Read/write of the rule trees themselves is already covered by the
# JSONField on MissionTemplate.availability_rule and MissionOption.
# visibility_rule (D1/D2 serializers round-trip them as-is).
# ---------------------------------------------------------------------------


class PredicateLeafCatalogViewSet(viewsets.ViewSet):
    """D5 — the available predicate-leaf catalog for the builder palette.

    Read-only. Returns ``[{"name": str, "params": [{"name": str, "type":
    str}, ...]}]`` for every leaf in ``LEAF_RESOLVERS``. The Mission
    Studio's predicate-tree builder uses this to render leaf-type
    dropdowns + per-param input widgets typed correctly (int vs str)
    without hard-coding the registry on the frontend. Param introspection
    lives in ``world.predicates.catalog`` — shared with the server-side
    tree validator (#870) so palette and validation can't drift.
    """

    permission_classes = [IsAuthenticated, IsStaffOrScenarioOwner]
    # No create endpoint on a plain ViewSet with only list(), but see the
    # comment on MissionCategoryViewSet -- declared False, never reached.
    scenario_owner_can_create = False

    @extend_schema(
        responses={200: OpenApiResponse(description="List of available predicate leaves.")},
    )
    def list(self, request: Request) -> Response:
        return Response(leaf_catalog())


class MissionGiverViewSet(viewsets.ModelViewSet):
    """Staff CRUD for trigger-based MissionGiver rows (#729).

    Covers the two surviving GiverKind variants (ROOM_TRIGGER,
    ENVIRONMENTAL_DETAIL); NPC-mediated giving lives on the npc-services
    offer framework (#686/#728). ``templates`` is a flat M2M draw pool —
    each template self-gates at draw time via its own ``availability_rule``
    (Option A, #729).
    """

    queryset = MissionGiver.objects.all().prefetch_related("templates").order_by("pk")  # noqa: PREFETCH_STRING
    serializer_class = MissionGiverSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = MissionStudioPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionGiverFilterSet


# ---------------------------------------------------------------------------
# #885 player journal/beat surface — the first PLAYER-scoped missions API
# (everything above is staff authoring/ops). Wires the previously
# caller-less ``journal_for`` plus the new ``services.play`` orchestration.
# ---------------------------------------------------------------------------


_MSG_NO_SUCH_MISSION = "No such mission."
_MSG_RUN_CONCLUDED = "That mission has concluded — see your journal for the epilogue."


def _journal_paginated_response() -> serializers.Serializer:
    """Inline schema for the paginated journal list (items-app pattern)."""
    return inline_serializer(
        name="PaginatedJournalEntryList",
        fields={
            "count": serializers.IntegerField(),
            "next": serializers.URLField(allow_null=True),
            "previous": serializers.URLField(allow_null=True),
            "results": JournalEntrySerializer(many=True),
        },
    )


# Shared query parameter for every acting-character endpoint below (#3479):
# the class-level ``extend_schema`` on the two player-facing viewsets
# advertises it on each of their operations.
_ENTRY_ID_PARAM = OpenApiParameter(
    name="entry_id",
    type=int,
    required=False,
    description="RosterEntry id of one of the caller's own characters to act as, instead "
    "of the account's durable selection (per-tab browsing identity, #3479). 403 for an "
    "id that is not the caller's own.",
)


def _entry_id_param(request: Request) -> int | None:
    """The optional ``entry_id`` query parameter (#3479), or 400 on a non-integer."""
    from rest_framework.exceptions import ValidationError  # noqa: PLC0415

    raw = request.query_params.get("entry_id")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"entry_id": "A valid integer is required."}) from exc


def _acting_character(request: Request) -> "ObjectDB":
    """Return the character the caller is acting as, or 400.

    An explicit ``entry_id`` query parameter names the tab's browsing
    identity (#3479); otherwise the account's durable selection
    (``PlayerData.selected_entry``, #3412) answers. Never
    ``request.user.puppet``: under ``MULTISESSION_MODE = 2`` that property
    is a list (empty with no session, never ``None``) and it does not exist
    on the base ``AccountDB`` at all, which is how the journal 500'd in
    production (Sentry ARX2-7).
    """
    from rest_framework.exceptions import ValidationError  # noqa: PLC0415

    from world.roster.services.selection import character_for_request  # noqa: PLC0415

    character = character_for_request(request, entry_id=_entry_id_param(request))
    if character is None:
        msg = "Select a character before using the journal."
        raise ValidationError(msg)
    return character


def _resolve_character_sheet(character_id: int) -> "CharacterSheet | None":
    """Resolve a character ObjectDB pk to its ``CharacterSheet`` (#887).

    Returns ``None`` if no CharacterSheet is attached (the caller surfaces 404).
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    return CharacterSheet.objects.filter(pk=character_id).first()


@extend_schema(parameters=[_ENTRY_ID_PARAM])
class MissionJournalViewSet(viewsets.ViewSet):
    """#885 — the player's mission journal + beat play loop.

    list: every mission the puppeted character participates in (compass +
    deeds + bookends). beat: the current node as the character sees it —
    LIVE options only (location ∧ visibility; visibility=eligibility, no
    greyed-out entries). resolve: take an option; the engine rolls and
    routes; the actor gets clear STORY prose, the room gets a
    source-ambiguous ambient stir.

    Participant gating: a non-participant probing instance ids gets 404
    (never 403 — existence must not leak).
    """

    permission_classes = [IsAuthenticated]

    def _instance_for(self, request: Request, pk: str | None) -> "tuple[MissionInstance, ObjectDB]":
        from rest_framework.exceptions import NotFound  # noqa: PLC0415

        from world.missions.services.play import (  # noqa: PLC0415
            NotParticipantError,
            participant_for,
        )

        character = _acting_character(request)
        instance = MissionInstance.objects.filter(pk=pk).first()
        if instance is None:
            raise NotFound(_MSG_NO_SUCH_MISSION)
        try:
            participant_for(instance, character)
        except NotParticipantError as exc:
            raise NotFound(exc.user_message) from exc
        return instance, character

    @extend_schema(responses=_journal_paginated_response())
    def list(self, request: Request) -> Response:
        from world.missions.services.journal import journal_for  # noqa: PLC0415

        character = _acting_character(request)
        entries = journal_for(character)
        paginator = MissionStudioPagination()
        # DRF pagination accepts any sized iterable at runtime; the stub
        # wants a QuerySet — cast keeps ty happy without a real conversion.
        page = paginator.paginate_queryset(cast("Any", entries), request)
        serializer = JournalEntrySerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(responses={200: PendingMissionInviteSerializer(many=True)})
    @action(detail=False, methods=("GET",), url_path="pending-invites")
    def pending_invites(self, request: Request) -> Response:
        """Pending mission invites for the puppet, independent of participations (#audit2).

        The journal list returns nothing for a character with no participations,
        so a brand-new character invited to their first mission never saw the
        invite. Invites are persona-scoped, so they get their own endpoint —
        the web reads this instead of piggybacking on journal entry 0.
        """
        from world.missions.services.journal import (  # noqa: PLC0415
            pending_invites_for_character,
        )

        character = _acting_character(request)
        invites = pending_invites_for_character(character)
        return Response(PendingMissionInviteSerializer(invites, many=True).data)

    @extend_schema(
        responses={
            200: BeatViewSerializer,
            404: OpenApiResponse(description="Not a participant / run concluded."),
        },
    )
    @action(detail=True, methods=("GET",))
    def beat(self, request: Request, pk: str | None = None) -> Response:
        from rest_framework.exceptions import NotFound  # noqa: PLC0415

        from world.missions.services.play import beat_for  # noqa: PLC0415

        instance, character = self._instance_for(request, pk)
        beat = beat_for(instance, character)
        if beat is None:
            raise NotFound(_MSG_RUN_CONCLUDED)
        return Response(BeatViewSerializer(beat).data)

    @extend_schema(
        request=BeatResolveRequestSerializer,
        responses={
            200: ResolvedBeatSerializer,
            400: OpenApiResponse(description="Option not live here / run not active."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",))
    def resolve(self, request: Request, pk: str | None = None) -> Response:
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            resolve_beat_option,
        )
        from world.quirks.check_context import check_context_from_ids  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        body = BeatResolveRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        instance, character = self._instance_for(request, pk)
        try:
            # #5381: the goal, the like or struggle and the reverie the roll carries.
            check_context = check_context_from_ids(
                character.character_sheet,
                goal_id=body.validated_data["tag_goal_id"],
                quirk_id=body.validated_data["tag_quirk_id"],
                spend_reverie=body.validated_data["spend_reverie"],
            )
            result = resolve_beat_option(
                instance,
                character,
                option_id=body.validated_data["option_id"],
                approach_id=body.validated_data.get("approach_id"),
                invoke=body.invoke_choice(),
                check_context=check_context,
            )
        except QuirkError as exc:
            raise ValidationError(exc.user_message) from exc
        except BeatActionError as exc:
            # Typed exception with a user-safe message — never str() of
            # an internal error (CodeQL exception-exposure rule).
            raise ValidationError(exc.user_message) from exc
        return Response(ResolvedBeatSerializer(result).data)

    @extend_schema(
        request=None,
        responses={
            200: MissionAbandonResultSerializer,
            400: OpenApiResponse(description="Run not active / not the contract holder."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",))
    def abandon(self, request: Request, pk: str | None = None) -> Response:
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            abandon_mission,
        )

        instance, character = self._instance_for(request, pk)
        try:
            instance = abandon_mission(instance, character)
        except BeatActionError as exc:
            # Typed, user-safe message (CodeQL exception-exposure rule); a
            # non-participant already 404'd in _instance_for.
            raise ValidationError(exc.user_message) from exc
        return Response(
            MissionAbandonResultSerializer({"id": instance.pk, "status": instance.status}).data
        )

    @extend_schema(
        request=MissionReportRequestSerializer,
        responses={
            200: MissionReportResultSerializer,
            400: OpenApiResponse(
                description=(
                    "Unknown style / run not RESOLVED / no report-to role / "
                    "no co-located Functionary of that role."
                )
            ),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",))
    def report(self, request: Request, pk: str | None = None) -> Response:
        """#1753 — report a RESOLVED run's outcome to its report-to Functionary, by style."""
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.report import (  # noqa: PLC0415
            MissionReportError,
            report_mission,
        )

        instance, character = self._instance_for(request, pk)
        body = MissionReportRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            result = report_mission(
                instance=instance, style=body.validated_data["style"], reporter=character
            )
        except MissionReportError as exc:
            # Typed, user-safe message (CodeQL); non-participant already 404'd in _instance_for.
            raise ValidationError(exc.user_message) from exc
        return Response(
            MissionReportResultSerializer(
                {
                    "id": result.instance.pk,
                    "status": result.instance.status,
                    "style": result.style,
                    "embellish_success": result.embellish_success,
                    "dodge_success": result.dodge_success,
                }
            ).data
        )

    @extend_schema(
        request=TaleRequestSerializer,
        responses={
            200: OpenApiResponse(description="Tale saved."),
            400: OpenApiResponse(description="Run not terminal / text invalid."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",))
    def tale(self, request: Request, pk: str | None = None) -> Response:
        """#2047 — tell the tale of a completed run."""
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            save_run_tale,
        )

        body = TaleRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        instance, character = self._instance_for(request, pk)
        try:
            tale = save_run_tale(instance, character, body.validated_data["text"])
        except BeatActionError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response({"id": instance.pk, "tale": tale.text})

    @extend_schema(
        responses={
            200: GroupBeatResultSerializer,
            400: OpenApiResponse(description="Run not active."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("GET",), url_path="group-beat")
    def group_beat(self, request: Request, pk: str | None = None) -> Response:
        """#1036 — the group decision beat (resolves first if the window expired)."""
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            group_beat as group_beat_service,
        )

        instance, character = self._instance_for(request, pk)
        try:
            result = group_beat_service(instance, character)
        except BeatActionError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(GroupBeatResultSerializer(result).data)

    @extend_schema(
        request=GroupPickRequestSerializer,
        responses={
            200: GroupBeatResultSerializer,
            400: OpenApiResponse(description="Option not live / run not active."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",), url_path="group-pick")
    def group_pick(self, request: Request, pk: str | None = None) -> Response:
        """#1036 — submit this participant's stage-1 pick for the group node."""
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import BeatActionError, submit_group_pick  # noqa: PLC0415

        body = GroupPickRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        instance, character = self._instance_for(request, pk)
        try:
            result = submit_group_pick(
                instance,
                character,
                option_id=body.validated_data["option_id"],
                approach_id=body.validated_data.get("approach_id"),
                invoke=body.invoke_choice(),
            )
        except BeatActionError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(GroupBeatResultSerializer(result).data)

    @extend_schema(
        request=GroupVoteRequestSerializer,
        responses={
            200: GroupBeatResultSerializer,
            400: OpenApiResponse(description="Voting not open / option not surfaced / not active."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",), url_path="group-vote")
    def group_vote(self, request: Request, pk: str | None = None) -> Response:
        """#1036 — cast this participant's stage-2 vote; auto-resolves when all in."""
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import BeatActionError, cast_group_vote  # noqa: PLC0415

        body = GroupVoteRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        instance, character = self._instance_for(request, pk)
        try:
            result = cast_group_vote(
                instance, character, option_id=body.validated_data["option_id"]
            )
        except BeatActionError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(GroupBeatResultSerializer(result).data)

    @extend_schema(
        request=SupportDeclareRequestSerializer,
        responses={
            200: GroupBeatResultSerializer,
            400: OpenApiResponse(description="Not a group beat / already declared / cap reached."),
            404: OpenApiResponse(description="Not a participant / no such mission."),
        },
    )
    @action(detail=True, methods=("POST",), url_path="support")
    def support(self, request: Request, pk: str | None = None) -> Response:
        """#2046 — declare a support move in place of a pick/vote."""
        from rest_framework.exceptions import ValidationError  # noqa: PLC0415

        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            declare_support_play,
        )

        body = SupportDeclareRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        instance, character = self._instance_for(request, pk)
        try:
            result = declare_support_play(
                instance,
                character,
                source_kind=body.validated_data["source_kind"],
                source_id=body.validated_data["source_id"],
            )
        except BeatActionError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(GroupBeatResultSerializer(result).data)

    @extend_schema(
        request=MissionInviteRequestSerializer,
        responses={
            201: MissionInviteResultSerializer,
            400: OpenApiResponse(
                description="Not the contract holder / not active / already a participant."
            ),
            404: OpenApiResponse(
                description="Not a participant / no such mission / no such character."
            ),
        },
    )
    @action(detail=True, methods=("POST",))
    def invite(self, request: Request, pk: str | None = None) -> Response:
        """#887 — invite a co-located character to join this mission run."""
        from rest_framework.exceptions import NotFound, ValidationError  # noqa: PLC0415

        from world.missions.services.run import InviteError, invite_to_mission  # noqa: PLC0415

        body = MissionInviteRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        instance, character = self._instance_for(request, pk)
        # The faces the two show each other (#5403, #981), never either primary.
        holder_persona = worn_persona_of_sheet(character.sheet_data)

        from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

        invitee_character = character_for_web_ref(
            character,
            persona_id=body.validated_data.get("invitee_persona_id"),
            object_id=body.validated_data.get("invitee_character_id"),
        )
        invitee_sheet = (
            None if invitee_character is None else _resolve_character_sheet(invitee_character.pk)
        )
        if invitee_sheet is None:
            msg = "No such character."
            raise NotFound(msg)
        invitee_persona = worn_persona_of_sheet(invitee_sheet)
        if holder_persona is None or invitee_persona is None:
            msg = "No such character."
            raise NotFound(msg)

        try:
            invite = invite_to_mission(instance, holder_persona, invitee_persona)
        except InviteError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(
            MissionInviteResultSerializer(
                {
                    "invite_id": invite.pk,
                    "response": invite.response,
                    "instance_id": instance.pk,
                }
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        request=MissionInviteRespondSerializer,
        responses={
            200: MissionInviteResultSerializer,
            400: OpenApiResponse(description="Already responded / run not active / bad response."),
            404: OpenApiResponse(description="No such invitation for your persona."),
        },
    )
    @action(detail=False, methods=("POST",), url_path="respond")
    def respond(self, request: Request) -> Response:
        """#887 — accept or decline a pending mission invitation.

        The invitee is NOT a participant yet, so this is detail=False with the
        invite_id in the body (not _instance_for, which would 404).
        """
        from rest_framework.exceptions import NotFound, ValidationError  # noqa: PLC0415

        from world.missions.models import MissionInvite  # noqa: PLC0415
        from world.missions.services.run import (  # noqa: PLC0415
            InviteError,
            respond_to_mission_invite,
        )

        body = MissionInviteRespondSerializer(data=request.data)
        body.is_valid(raise_exception=True)

        character = _acting_character(request)
        invite = MissionInvite.objects.filter(
            pk=body.validated_data["invite_id"],
            target_persona__character_sheet=character.sheet_data,
        ).first()
        if invite is None:
            msg = "No such invitation for your persona."
            raise NotFound(msg)

        decision = (
            MissionInvite.Response.ACCEPTED
            if body.validated_data["response"] == "accept"  # noqa: STRING_LITERAL
            else MissionInvite.Response.DECLINED
        )
        try:
            respond_to_mission_invite(invite, decision)
        except InviteError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(
            MissionInviteResultSerializer(
                {
                    "invite_id": invite.pk,
                    "response": invite.response,
                    "instance_id": invite.instance_id,
                }
            ).data
        )

    @extend_schema(
        responses={200: OpportunitiesSerializer},
    )
    @action(detail=False, methods=("GET",), url_path="opportunities")
    def opportunities(self, request: Request) -> Response:
        """#2044 — the three-group discovery view (here/nearby/your-orgs)."""
        from world.missions.services.opportunities import (  # noqa: PLC0415
            opportunities_for_character,
        )

        character = _acting_character(request)
        result = opportunities_for_character(character)
        serializer = OpportunitiesSerializer(result)
        return Response(serializer.data)


@extend_schema(parameters=[_ENTRY_ID_PARAM])
class MissionBoardViewSet(viewsets.ViewSet):
    """Player-scoped board surface (#2044).

    postings: the viewer's eligible postings on a board (preview-only).
    take: accept a posting — re-runs eligibility server-side before granting.
    """

    permission_classes = [IsAuthenticated]

    _MSG_NO_BOARD = "No board here."

    def _giver_for(self, object_pk: str | None) -> MissionGiver | None:
        from world.missions.constants import GiverKind  # noqa: PLC0415

        if object_pk is None:
            return None
        return (
            MissionGiver.objects.filter(
                target_id=object_pk, giver_kind=GiverKind.BOARD, is_active=True
            )
            .prefetch_related("templates")  # noqa: PREFETCH_STRING
            .first()
        )

    @extend_schema(
        responses={
            200: inline_serializer(
                name="PaginatedBoardPostingList",
                fields={
                    "count": serializers.IntegerField(),
                    "results": BoardPostingSerializer(many=True),
                },
            ),
            404: OpenApiResponse(description="No board at this location."),
        },
    )
    @action(detail=True, methods=("GET",))
    def postings(self, request: Request, pk: str | None = None) -> Response:
        from rest_framework.exceptions import NotFound  # noqa: PLC0415

        from world.missions.services.boards import postings_for_giver  # noqa: PLC0415

        character = _acting_character(request)
        giver = self._giver_for(pk)
        if giver is None:
            raise NotFound(self._MSG_NO_BOARD)
        postings = postings_for_giver(giver, character)
        serializer = BoardPostingSerializer(postings, many=True)
        return Response({"count": len(postings), "results": serializer.data})

    @extend_schema(
        request=BoardTakeRequestSerializer,
        responses={
            201: inline_serializer(
                name="BoardTakeResult",
                fields={
                    "instance_id": serializers.IntegerField(),
                    "template_id": serializers.IntegerField(),
                },
            ),
            400: OpenApiResponse(description="Not eligible / not on this board."),
            404: OpenApiResponse(description="No board here."),
        },
    )
    @action(detail=True, methods=("POST",))
    def take(self, request: Request, pk: str | None = None) -> Response:
        from rest_framework.exceptions import NotFound, ValidationError  # noqa: PLC0415

        from world.missions.services.boards import (  # noqa: PLC0415
            BoardTakeError,
            take_from_board,
        )

        body = BoardTakeRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        character = _acting_character(request)
        giver = self._giver_for(pk)
        if giver is None:
            raise NotFound(self._MSG_NO_BOARD)
        try:
            instance = take_from_board(giver, character, body.validated_data["template_id"])
        except BoardTakeError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(
            {"instance_id": instance.pk, "template_id": body.validated_data["template_id"]},
            status=status.HTTP_201_CREATED,
        )
