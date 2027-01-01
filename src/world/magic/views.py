"""
API views for the magic system.

This module provides ViewSets for:
- Lookup tables (read-only): TechniqueStyle, EffectType, Restriction, Facet
- CG CRUD: Gift, Technique
- Character magic data: Aura, Gifts, Anima, Rituals
- Spec A §4.5 surface: Thread, Ritual perform, Thread pull preview,
  ThreadWeavingTeachingOffer
"""

from collections.abc import Mapping
import dataclasses
from dataclasses import asdict
from typing import cast

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Model, Prefetch, Q, QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.helpers import forced_singular_serializer
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.mixins import ListModelMixin, RetrieveModelMixin
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from actions.definitions.thread_perks import (
    BuyThreadPerkAction,
    RefundThreadPerkAction,
    RenameThreadPerkAction,
    ShowThreadPerkAction,
)
from actions.errors import InputRefused
from web.api.exceptions import plain_errors
from web.api.mixins import ActingPersonaMixin, acting_sheet, acting_sheet_ids
from web.api.permissions import (
    PlaysCatalogSheet,
    named_sheet,
    query_character_sheet_id,
    readable_sheet_ids,
)
from world.character_sheets.models import CharacterSheet
from world.codex.views import CodexLinksMixin
from world.conditions.models import ConditionInstance
from world.distinctions.models import CharacterDistinction
from world.items.models import ItemInstance
from world.magic.constants import (
    SOCIAL_PULL_EXCLUDED_KINDS,
    GlimpseTagAxis,
    PendingAlterationStatus,
    RestrictionKind,
    RitualExecutionKind,
    TargetKind,
    is_imbuing_ritual,
)
from world.magic.crossing.handlers import (
    THREAD_LABEL_RELATED,
    open_labels_by_relationship_id,
)
from world.magic.exceptions import (
    AnimaCheckChangeError,
    AnimaRitualDefineError,
    AnimaRitualPickError,
    DuplicateTechniqueName,
    EndorsementValidationError,
    InvalidImbueAmount,
    PerkDoesNotFit,
    ResonanceUndoError,
    TechniqueAuthoringNotPermitted,
    TechniqueBudgetExceeded,
    UnknownResonance,
)
from world.magic.filters import (
    AnimaRitualEndorsementFilterSet,
    CharacterAnimaFilter,
    CharacterAuraFilter,
    CharacterGiftFilter,
    CharacterResonanceFilter,
    ConsequencePoolCatalogFilter,
    DramaticMomentTagFilter,
    PreparedCrossingTextFilter,
    PreparedSurgeTextFilter,
    ResonanceGrantFilterSet,
    RitualSessionFilterSet,
    ThreadFilter,
    ThreadPerkFilter,
    ThreadWeavingTeachingOfferFilter,
)
from world.magic.models import (
    Affinity,
    AnimaRitualPerformance,
    CharacterAnima,
    CharacterAura,
    CharacterCrossingText,
    CharacterGift,
    CharacterResonance,
    CharacterSurgeText,
    EffectType,
    Facet,
    Gift,
    GlimpseTag,
    PendingAlteration,
    PoseEndorsement,
    Resonance,
    ResonanceGrant,
    Restriction,
    Ritual,
    SceneEntryEndorsement,
    StylePresentationEndorsement,
    Technique,
    TechniqueStyle,
    Thread,
    ThreadWeavingTeachingOffer,
    aura_shares_prefetch,
)
from world.magic.models.dramatic_moment import (
    DramaticMomentTag,
    DramaticMomentType,
)
from world.magic.models.perks import ThreadPerk
from world.magic.models.sessions import RitualSession, RitualSessionParticipant
from world.magic.permissions import (
    CanPrepareCharacterText,
    CanUndoResonanceGrant,
    IsRitualAuthorOrStaff,
    IsStaffForBaseWrites,
    IsStaffOrReadOnly,
    IsThreadOwner,
    PlaysTheRitualPartner,
    known_ritual_ids_for_persona,
)
from world.magic.serializers import (
    AcceptTeachingOfferResponseSerializer,
    AcceptTeachingOfferSerializer,
    AcceptTechniqueOfferRequestSerializer,
    AffinitySerializer,
    AlterationResolutionResponseSerializer,
    AlterationResolutionSerializer,
    AnimaRitualAnswerSerializer,
    AnimaRitualAttunedSerializer,
    AnimaRitualAttuneSerializer,
    AnimaRitualChoicesSerializer,
    AnimaRitualDefinedSerializer,
    AnimaRitualDefineSerializer,
    AnimaRitualEndorsementSerializer,
    AnimaRitualSetUpSerializer,
    ApplicablePullsRequestSerializer,
    AudereMajoraCrossingResultSerializer,
    AudereMajoraRespondSerializer,
    AudereOfferResultSerializer,
    AudereRespondSerializer,
    AudereUltimateStateSerializer,
    ChangePoseEndorsementSerializer,
    CharacterAnimaSerializer,
    CharacterAuraSerializer,
    CharacterGiftSerializer,
    CharacterResonanceSerializer,
    ChooseUltimateSerializer,
    ConsequencePoolCatalogSerializer,
    ConsequencePoolDetailSerializer,
    CrossXPLockResponseSerializer,
    CrossXPLockSerializer,
    DissolveSerializer,
    DramaticMomentTagSerializer,
    DramaticMomentTypeSerializer,
    DriftConversionOfferSerializer,
    EffectTypeSerializer,
    EntryFlourishRespondSerializer,
    EntryFlourishResultSerializer,
    FacetCreateSerializer,
    FacetMatchSerializer,
    FacetSerializer,
    GiftCreateSerializer,
    GiftListSerializer,
    GiftSerializer,
    GlimpseDistinctionLinkSerializer,
    GlimpseSetProseSerializer,
    GlimpseSetTagsSerializer,
    HeldThreadPerksSerializer,
    LibraryEntrySerializer,
    MageScarLookSerializer,
    MageScarSerializer,
    MoveThreadSerializer,
    PendingAlterationSerializer,
    PerkPreviewSerializer,
    PoseEndorsementSerializer,
    PreparedCrossingTextSerializer,
    PreparedSurgeTextSerializer,
    ProgressionStageSerializer,
    PurchaseGiftUnlockRequestSerializer,
    ReadiedUltimateSerializer,
    RescueOutcomeSerializer,
    ResonanceGrantSerializer,
    ResonanceSerializer,
    RestrictionSerializer,
    RitualPatchSerializer,
    RitualPerformRequestSerializer,
    RitualSerializer,
    RitualSessionDetailSerializer,
    RitualSessionDraftSerializer,
    SceneEntryEndorsementSerializer,
    SettlingRitePerformSerializer,
    SettlingRiteReadingSerializer,
    SettlingRiteResultSerializer,
    SoulTetherDetailSerializer,
    SoulTetherRescueSerializer,
    StageAdvanceBonusResultSerializer,
    StageAdvanceRespondSerializer,
    StylePresentationEndorsementSerializer,
    TechniqueDesignSerializer,
    TechniqueSerializer,
    TechniqueStyleSerializer,
    ThreadApplicabilitySerializer,
    ThreadDetailSerializer,
    ThreadHubSummarySerializer,
    ThreadPerkBuySerializer,
    ThreadPerkListSerializer,
    ThreadPerkPreviewSerializer,
    ThreadPerkRenameSerializer,
    ThreadPerkShowSerializer,
    ThreadPullPreviewRequestSerializer,
    ThreadPullPreviewResponseSerializer,
    ThreadResonanceOptionsSerializer,
    ThreadSerializer,
    ThreadWeavingTeachingOfferSerializer,
    aura_drift_readings,
    primary_persona_names_for,
    thread_rows_by_thread,
)
from world.magic.services import (
    facets as facet_services,
    get_library_entries,
    glimpse as glimpse_services,
    preview_resonance_pull,
)
from world.magic.services.alterations import editable_scars, scar_looks_for
from world.magic.services.aura_picture import aura_picture, picture_data
from world.magic.services.gain import (
    accept_pose_proposal,
    change_pose_endorsement,
    decline_pose_proposal,
    withdraw_pose_endorsement,
)
from world.magic.services.perks import (
    held_perks_for_sheet,
    preview_perk_lines,
    retire_threads,
    sync_thread_perks,
    thread_perk_listing,
)
from world.magic.services.pull_applicability import PullActionContext, compute_thread_applicability
from world.magic.services.pull_payers import resolve_pull_payers
from world.magic.services.technique_builder import (
    PlayerPolicy,
    StaffPolicy,
    author_staff_technique,
    enforce_policy,
)
from world.magic.services.undo import undo_resonance_grant, undoable_in_scenes
from world.magic.types.burn import BurnPartRequest
from world.roster.models import RosterEntry
from world.roster.selectors import played_by
from world.scenes.models import Interaction, Scene, SceneParticipation
from world.stories.pagination import StandardResultsSetPagination
from world.vitals.models import Wound

# Error messages — module constants keep tests stable and satisfy STRING_LITERAL.
_ERR_THREAD_NOT_FOUND = "Thread not found or not owned by the actor."
_ERR_RESONANCE_NOT_FOUND = "Resonance not found."
_ERR_IMBUING_REQUIRES_THREAD = "Imbuing ritual requires thread_id in kwargs (int)."
_ERR_IMBUING_REQUIRES_AMOUNT = "Imbuing ritual requires amount in kwargs (positive int)."
_KWARG_TARGET_AFFINITY = "target_affinity"
_KWARG_TARGET_RESONANCE = "target_resonance"
_KWARG_FROM_RESONANCE = "from_resonance"
_KWARG_AMOUNT = "amount"
_KWARG_THREAD_ID = "thread_id"

# =============================================================================
# Lookup Table ViewSets (Read-Only)
# =============================================================================


class TechniqueStyleViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for TechniqueStyle lookup records.

    Provides read-only access to technique styles (Manifestation, Subtle, etc.).
    """

    # Use Prefetch with to_attr for SharedMemoryModel to avoid cache pollution
    queryset = TechniqueStyle.objects.prefetch_related(
        Prefetch("capability_requirements", to_attr="cached_capability_requirements")
    )
    serializer_class = TechniqueStyleSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Small lookup table


class AffinityViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only list of the three Affinities, for pickers (character creation)."""

    queryset = Affinity.objects.order_by("name")
    serializer_class = AffinitySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Three rows; a picker needs all of them.


class ResonanceViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only list of Resonance rows with their Affinity, for pickers.

    The character-creation Gift stage lists every Resonance and stores the chosen
    picks as ``draft_data["gift_resonance_weights"]``. Filter by ``?affinity=<pk>``.
    """

    queryset = Resonance.objects.select_related("affinity").order_by("affinity__name", "name")
    serializer_class = ResonanceSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["affinity"]
    pagination_class = None  # A bounded catalog the CG picker shows in full.


class EffectTypeViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for EffectType lookup records.

    Provides read-only access to effect types (Attack, Defense, Movement, etc.).
    """

    queryset = EffectType.objects.all()
    serializer_class = EffectTypeSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Small lookup table


class ConsequencePoolCatalogViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only catalog of curated consequence-pool flavors a technique author
    may select — children of the shared base 'Magic: Technique Cast' pool AND
    children of the combat 'Combat: Melee Offense' pool (#1995), in one flat
    list by default. An optional ``?action_category=`` query param narrows to
    the category-matching catalog (physical → combat flavors, anything else →
    magic flavors) so pickers with draft context (e.g. a path-derived category)
    only offer flavors the technique can legally keep —
    resolve_cast_action_template enforces the same split at submit/finalize
    time. The technique builder's category-agnostic picker keeps the flat
    union by passing no param.

    **Beat-authoring parity (#3562):** ``?scope=beat`` widens the listing to
    every authored ``ConsequencePool``, since a GM authoring a beat's stakes
    isn't limited to the technique-cast catalog. ``retrieve`` is always
    unfiltered (any pool, not just a catalog member) and returns
    ``ConsequencePoolDetailSerializer``, the resolved entries list (parent
    inheritance + own entries minus exclusions) the beat form's pool picker
    needs to preview a pool before selecting it.
    """

    serializer_class = ConsequencePoolCatalogSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Small lookup table
    filter_backends = [DjangoFilterBackend]
    filterset_class = ConsequencePoolCatalogFilter

    # drf-spectacular sets this to True on the view instance while generating
    # the schema. Declaring the default here keeps get_queryset's guard a plain
    # attribute read rather than a getattr with a literal name.
    swagger_fake_view = False

    def get_serializer_class(self):
        """Detail responses resolve a pool's entries; list responses stay the
        lightweight id/name/description row (#3562)."""
        if self.action == "retrieve":
            return ConsequencePoolDetailSerializer
        return ConsequencePoolCatalogSerializer

    def get_queryset(self):
        from actions.models import ConsequencePool  # noqa: PLC0415
        from world.combat.seeds_offense import get_melee_offense_pool  # noqa: PLC0415
        from world.magic.seeds_cast import get_standalone_cast_pool  # noqa: PLC0415

        # Schema generation must never reach the database. The pool lookups below
        # query authored content, so on any checkout whose database is behind the
        # code drf-spectacular caught the exception, dropped this viewset, and
        # emitted a degraded schema: the path parameter fell back to "string" and
        # the filterset vanished. That output is committable and looks plausible,
        # so the generated API types silently depended on the generating machine's
        # migration state. Return an empty queryset instead: spectacular still
        # resolves the model (typing the path parameter and the filterset), and
        # the result no longer varies by database.
        if self.swagger_fake_view:
            return ConsequencePool.objects.none()

        if self.action == "retrieve":
            # Beat authoring (#3562) can point at any pool, not just a curated
            # catalog member, so retrieve stays unfiltered by the narrow-list
            # rule below (and by ?scope=, since it's a no-op unless applied).
            # No prefetch here: ConsequencePoolDetailSerializer.get_entries
            # (#3562 review) bulk-loads outcome tiers and effects itself,
            # since resolve_pool_consequences() runs its own select_related
            # queries that would bypass anything prefetched on this queryset.
            return ConsequencePool.objects.all().order_by("name")

        # checks.CheckType is content-repo-owned (#2698) — get_melee_offense_pool()
        # is None when the 'Melee Attack' CheckType isn't authored; drop it
        # rather than passing None into __in (which would wrongly also match
        # every top-level, parent-less pool). ?scope=beat (#3562) widens this
        # back out to every pool via the filterset's filter_scope method.
        base_pools = [
            pool
            for pool in (get_standalone_cast_pool(), get_melee_offense_pool())
            if pool is not None
        ]
        return ConsequencePool.objects.filter(parent__in=base_pools).order_by("name")


class RestrictionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Restriction lookup records.

    Provides read-only access to the DESIGN restriction catalog — the
    technique-authoring limitations ("Touch Range", "Undead Only") that refund
    builder budget. A ``kind=PRICE`` row is a different thing wearing the same
    table (a caster's own chosen cost, #4099) and must never appear here; no
    consumer of this endpoint needs PRICE rows today, so there is no ``kind``
    query param — see the ``Restriction`` model row in ``docs/systems/magic.md``'s
    model table.
    """

    # Use Prefetch with to_attr for SharedMemoryModel to avoid cache pollution
    queryset = Restriction.objects.filter(kind=RestrictionKind.DESIGN).prefetch_related(
        Prefetch("allowed_effect_types", to_attr="cached_allowed_effect_types")
    )
    serializer_class = RestrictionSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["allowed_effect_types"]
    pagination_class = None  # Small lookup table


class FacetViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """The flat Facet vocabulary: every player reads it, staff grow it (#4197).

    ``POST`` names a facet; a name whose spelling already resolves (a facet or an
    alias, by ``facet_key``) answers with that facet and ``matched: true`` instead
    of a near-duplicate. ``GET near/?name=`` is what a picker shows before it
    offers to create.
    """

    queryset = Facet.objects.order_by("name")
    serializer_class = FacetSerializer
    permission_classes = [IsStaffOrReadOnly]
    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["name", "description"]
    pagination_class = None  # Small, flat, fully-browsable vocabulary.

    @extend_schema(
        request=FacetCreateSerializer,
        responses={200: FacetMatchSerializer, 201: FacetMatchSerializer},
    )
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        serializer = FacetCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data["name"]
        existing = facet_services.find_facet(name)
        if existing is not None:
            return Response(_facet_match(existing, matched=True), status=status.HTTP_200_OK)
        created = Facet.objects.create(name=name)
        return Response(_facet_match(created, matched=False), status=status.HTTP_201_CREATED)

    @extend_schema(
        parameters=[OpenApiParameter("name", str, OpenApiParameter.QUERY, required=True)],
        responses=FacetSerializer(many=True),
    )
    @action(detail=False, methods=["get"])
    def near(self, request: Request) -> Response:
        # A lookup term for the vocabulary, not a filter on the queryset.
        name = request.query_params.get("name", "")  # noqa: USE_FILTERSET
        rows = facet_services.near_facets(name)
        return Response(FacetSerializer(rows, many=True).data)


def _facet_match(facet: Facet, *, matched: bool) -> dict[str, object]:
    data = FacetSerializer(facet).data
    data["matched"] = matched
    return data


class GiftViewSet(CodexLinksMixin, viewsets.ModelViewSet):
    """
    ViewSet for Gift records.

    Provides CRUD access to magical gift definitions for character creation.
    Note: technique_count is annotated to avoid N+1 queries in serializer.
    """

    # Queryset is built in get_queryset() (it depends on request.user.is_staff —
    # see #4098 catalog-leak fix). ``queryset.model`` is still needed by DRF's
    # router/schema introspection in some code paths, so keep a bare model
    # reference rather than duplicating the Prefetch/annotate chain here.
    queryset = Gift.objects.none()
    permission_classes = [IsStaffForBaseWrites]
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        """Non-staff never see ultimates — not name, not description, not count.

        Ultimates are revealed only through the Audere ceremony (#4098); listing
        them here would leak their existence (and the count would hint at how many
        a gift holds) to any authenticated user. Staff see the full catalog.
        """
        queryset = Gift.objects.prefetch_related(
            Prefetch(
                "resonances",
                queryset=Resonance.objects.select_related(
                    "affinity", "modifier_target__codex_entry"
                ),
                to_attr="cached_resonances",
            ),
        ).order_by("name")
        technique_qs = Technique.objects.select_related("effect_type")
        count_filter = Q()
        if self.request is None or not self.request.user.is_staff:
            technique_qs = technique_qs.filter(is_ultimate=False)
            count_filter = Q(techniques__is_ultimate=False)
        return queryset.prefetch_related(
            Prefetch("techniques", queryset=technique_qs, to_attr="cached_techniques"),
        ).annotate(technique_count=Count("techniques", filter=count_filter))

    def get_serializer_class(self):
        """Use create serializer for write ops, list/detail serializers for reads."""
        if self.action in ["create", "update", "partial_update"]:
            return GiftCreateSerializer
        if self.action == "list":
            return GiftListSerializer
        return GiftSerializer


def _breakdown_to_dict(breakdown) -> dict:
    """Serialize a TechniqueCostBreakdown to a plain dict for API responses."""
    return {
        "tier": breakdown.tier,
        "budget": breakdown.budget,
        "gross_cost": breakdown.gross_cost,
        "refund": breakdown.refund,
        "total_cost": breakdown.total_cost,
        "within_budget": breakdown.within_budget,
        "lines": [
            {"dimension": line.dimension, "label": line.label, "power_cost": line.power_cost}
            for line in breakdown.lines
        ],
    }


def _map_author_result(action_result) -> Response:
    """Map an ``AuthorTechniqueAction`` result to the HTTP contract for ``author``.

    - success → 201 with TechniqueSerializer data + ``breakdown`` key
    - failure with ``error=not_permitted`` in data → 403
    - failure with ``breakdown`` in data → 400 with detail + breakdown
    - other failure → 400 with detail
    """
    if not action_result.success:
        err_data = action_result.data or {}
        if err_data.get("error") == "not_permitted":  # noqa: STRING_LITERAL
            return Response({"detail": action_result.message}, status=status.HTTP_403_FORBIDDEN)
        if "breakdown" in err_data:  # noqa: STRING_LITERAL
            return Response(
                {
                    "detail": action_result.message,
                    "breakdown": _breakdown_to_dict(err_data["breakdown"]),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"detail": action_result.message}, status=status.HTTP_400_BAD_REQUEST)
    data = TechniqueSerializer(action_result.data["technique"]).data
    data["breakdown"] = _breakdown_to_dict(action_result.data["breakdown"])
    return Response(data, status=status.HTTP_201_CREATED)


class TechniqueViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Technique records.

    Provides CRUD access to techniques for character creation.
    The base create/update/destroy are staff-only; players and GMs
    author techniques through the budget-enforced ``author`` action.
    """

    # Queryset is built in get_queryset() (it depends on request.user.is_staff —
    # see #4098 catalog-leak fix). ``queryset.model`` is still needed by DRF's
    # router/schema introspection in some code paths, so keep a bare model
    # reference rather than duplicating the Prefetch chain here.
    queryset = Technique.objects.none()
    serializer_class = TechniqueSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, OrderingFilter]
    filterset_fields = ["gift", "effect_type"]
    ordering_fields = ["name", "level"]
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        """Non-staff never see ultimates — they're revealed only via Audere (#4098)."""
        queryset = (
            Technique.objects.select_related("gift", "effect_type")
            .prefetch_related(
                Prefetch(
                    "restrictions",
                    queryset=Restriction.objects.all(),
                    to_attr="cached_restrictions",
                ),
            )
            .order_by("name")
        )
        if self.request is None or not self.request.user.is_staff:
            queryset = queryset.filter(is_ultimate=False)
        return queryset

    def get_permissions(self):
        """Base create/update/destroy are staff-only raw admin; authoring goes
        through the budget-enforced ``author`` action."""
        if self.action in {"create", "update", "partial_update", "destroy"}:
            return [IsAuthenticated(), IsAdminUser()]
        if self.action in {"price", "author"} and not self.request.user.is_staff:
            # A player names the character authoring: the page is about that character.
            return [IsAuthenticated(), PlaysCatalogSheet()]
        return [IsAuthenticated()]

    def _resolve_policy_and_character(self, request):
        if request.user.is_staff:
            return StaffPolicy(), None
        sheet = self._resolve_owned_character(request)
        return PlayerPolicy(), sheet

    def _resolve_owned_character(self, request):
        """The CharacterSheet ``?character_sheet=`` names, a character the requester plays.

        ``PlaysCatalogSheet`` has already refused a missing, malformed or unplayed id.
        """
        return named_sheet(request)

    @action(detail=False, methods=["post"])
    def price(self, request):
        """Dry-run: price a design and return the cost breakdown (no rows created)."""
        policy, character = self._resolve_policy_and_character(request)
        ser = TechniqueDesignSerializer(
            data=request.data,
            context={"policy": policy, "character": character, "request": request},
        )
        ser.is_valid(raise_exception=True)
        design = ser.validated_data["_design"]
        try:
            breakdown = enforce_policy(design, policy, character)
        except TechniqueBudgetExceeded as exc:
            # Even when over-budget (enforced policy), return the breakdown.
            breakdown = exc.breakdown
        return Response(_breakdown_to_dict(breakdown))

    @action(detail=False, methods=["post"])
    def author(self, request):
        """Author a technique via the budget policy layer.

        Player path: enforces budget, binds CharacterTechnique.
        Staff path: advisory budget, no character binding.
        Returns 201 with the Technique + breakdown on success;
        400 with breakdown when a player exceeds budget;
        403 when the tier is not permitted for the character.

        Both the player path and the staff path (when the staff user has an
        acting in-game character) converge on ``AuthorTechniqueAction.run()``
        (#1496 ADR-0001 convergence). Staff users with no acting character fall
        back to the direct service layer — that path requires no ObjectDB actor.
        """
        policy, character = self._resolve_policy_and_character(request)
        ser = TechniqueDesignSerializer(
            data=request.data,
            context={"policy": policy, "character": character, "request": request},
        )
        ser.is_valid(raise_exception=True)
        design = ser.validated_data["_design"]

        # Resolve the ObjectDB actor.  Players always have a character; staff
        # may not (pure data-authoring role with no in-game presence).
        actor_obj = character.character if character is not None else None

        if actor_obj is not None:
            from actions.definitions.technique_authoring import (  # noqa: PLC0415
                AuthorTechniqueAction,
            )

            action_result = AuthorTechniqueAction().run(
                actor=actor_obj,
                design=design,
                as_staff=isinstance(policy, StaffPolicy),
            )
            return _map_author_result(action_result)

        # Staff with no acting in-game character — direct service path.
        try:
            tech, breakdown = author_staff_technique(design)
        except TechniqueBudgetExceeded as exc:
            return Response(
                {"detail": exc.user_message, "breakdown": _breakdown_to_dict(exc.breakdown)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except TechniqueAuthoringNotPermitted as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_403_FORBIDDEN)
        except DuplicateTechniqueName as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        data = TechniqueSerializer(tech).data
        data["breakdown"] = _breakdown_to_dict(breakdown)
        return Response(data, status=status.HTTP_201_CREATED)


# =============================================================================
# Character Magic ViewSets
# =============================================================================


class CharacterAuraViewSet(viewsets.ModelViewSet):
    """
    ViewSet for CharacterAura records.

    Provides access to character aura data. Non-staff users see all
    characters they currently play (active roster tenure), regardless
    of whether they are actively puppeting them right now. Frontends
    that need a single-character view should pass ``?character=<pk>``
    to disambiguate when the user has alts.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CharacterAuraSerializer
    permission_classes = [IsStaffForBaseWrites]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CharacterAuraFilter

    def get_queryset(self):
        """Filter to characters the current user plays (or all if staff)."""
        user = self.request.user
        if user.is_staff:
            return CharacterAura.objects.prefetch_related(aura_shares_prefetch())
        character_ids = RosterEntry.objects.for_account(cast(AccountDB, user)).character_ids()
        return CharacterAura.objects.filter(character_id__in=character_ids).prefetch_related(
            aura_shares_prefetch()
        )

    def get_serializer(self, *args, **kwargs):
        """Hand the serializer every aura's drift reading, each read once (ADR-0260), and the
        live picture of each aura the caller may play now, so not one lent away (#5642)."""
        instance = args[0] if args else kwargs.get("instance")
        if instance is not None:
            auras = list(instance) if kwargs.get("many") else [instance]
            played = set(
                RosterEntry.objects.playable_by(cast(AccountDB, self.request.user)).character_ids()
            )
            kwargs["context"] = {
                **self.get_serializer_context(),
                "drift_readings": aura_drift_readings(auras),
                "aura_pictures": {
                    aura.pk: picture_data(aura_picture(aura.character, live=True))
                    for aura in auras
                    if aura.character_id in played
                },
            }
        return super().get_serializer(*args, **kwargs)

    @extend_schema(request=GlimpseSetTagsSerializer, responses={200: CharacterAuraSerializer})
    @action(detail=True, methods=["post"], url_path="set-glimpse-tags")
    def set_glimpse_tags(self, request: Request, pk: int | None = None) -> Response:
        """Write the aura's answers to one or more axes of the Glimpse (#2427, #5292).

        Through ``write_glimpse``: a player is refused where a story is to settle the
        Glimpse and where an axis has its answer, and an answer gives its card.
        """
        serializer = GlimpseSetTagsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        aura = self.get_object()
        rows = serializer.validated_data["answers"]
        wanted = {tag_id for row in rows for tag_id in row["tag_ids"]}
        tags = {tag.pk: tag for tag in GlimpseTag.objects.filter(pk__in=wanted, is_active=True)}
        if len(tags) != len(wanted):
            return Response(
                {"detail": "Unknown or inactive glimpse tag."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        answers = {
            GlimpseTagAxis(row["axis"]): [tags[tag_id] for tag_id in row["tag_ids"]] for row in rows
        }
        return self._write_glimpse(request, aura, answers=answers)

    def _write_glimpse(
        self,
        request: Request,
        aura: CharacterAura,
        *,
        answers: dict[GlimpseTagAxis, list[GlimpseTag]] | None = None,
        story: str | None = None,
    ) -> Response:
        """One Glimpse write for either action, answered with the aura or the refusal."""
        try:
            by_staff = bool(request.user.is_staff)
            glimpse_services.write_glimpse(
                aura,
                by_staff=by_staff,
                answers=answers,
                story=story,
                # A staff edit of the story is recorded as theirs, as the staff sheet
                # editor records it; a player's own write names nobody.
                edited_by=request.user if by_staff else None,
            )
        except DjangoValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if exc.messages else "The Glimpse was not saved."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(self.get_serializer(aura).data)

    @extend_schema(request=GlimpseSetProseSerializer, responses={200: CharacterAuraSerializer})
    @action(detail=True, methods=["post"], url_path="set-glimpse-prose")
    def set_glimpse_prose(self, request: Request, pk: int | None = None) -> Response:
        """Write the aura's glimpse story prose (#2427).

        Through ``write_glimpse`` (#5292): refused for a player with no memory of the
        Glimpse, and it gives any card an earlier answer is still owed.
        """
        serializer = GlimpseSetProseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        aura = self.get_object()
        return self._write_glimpse(request, aura, story=serializer.validated_data["text"])

    @extend_schema(
        request=GlimpseDistinctionLinkSerializer, responses={200: CharacterAuraSerializer}
    )
    @action(detail=True, methods=["post"], url_path="link-glimpse-distinction")
    def link_glimpse_distinction(self, request: Request, pk: int | None = None) -> Response:
        """Mark one of the character's distinctions as born in the Glimpse (#2427)."""
        serializer = GlimpseDistinctionLinkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        aura = self.get_object()
        character_distinction = get_object_or_404(
            CharacterDistinction,
            pk=serializer.validated_data["character_distinction_id"],
            character=aura.character,
        )
        try:
            glimpse_services.link_distinction_to_glimpse(character_distinction, aura)
        except DjangoValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if exc.messages else "Cannot link."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(self.get_serializer(aura).data)

    @extend_schema(
        request=GlimpseDistinctionLinkSerializer, responses={200: CharacterAuraSerializer}
    )
    @action(detail=True, methods=["post"], url_path="unlink-glimpse-distinction")
    def unlink_glimpse_distinction(self, request: Request, pk: int | None = None) -> Response:
        """Clear a distinction's Glimpse provenance (#2427)."""
        serializer = GlimpseDistinctionLinkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        aura = self.get_object()
        character_distinction = get_object_or_404(
            CharacterDistinction,
            pk=serializer.validated_data["character_distinction_id"],
            character=aura.character,
        )
        glimpse_services.unlink_distinction_from_glimpse(character_distinction)
        return Response(self.get_serializer(aura).data)


class CharacterResonanceViewSet(CodexLinksMixin, viewsets.ModelViewSet):
    """
    ViewSet for CharacterResonance records.

    Manages personal resonances attached to characters. Non-staff users
    see all characters they currently play (active roster tenure),
    regardless of whether they are actively puppeting them right now.
    Frontends that operate on a single character (e.g., the resonance
    picker for rituals) should pass ``?character_sheet=<pk>`` so the
    result is unambiguous when the user has alts.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CharacterResonanceSerializer
    permission_classes = [IsStaffForBaseWrites]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CharacterResonanceFilter

    def get_queryset(self):
        """Filter to characters the current user plays (or all if staff)."""
        user = self.request.user
        queryset = CharacterResonance.objects.select_related(
            "character_sheet",
            "character_sheet__character",
            "resonance",
            "resonance__affinity",
            "resonance__modifier_target__codex_entry",
        )
        if user.is_staff:
            return queryset
        sheet_ids = RosterEntry.objects.for_account(cast(AccountDB, user)).character_ids()
        return queryset.filter(character_sheet_id__in=sheet_ids)


class CharacterGiftViewSet(CodexLinksMixin, viewsets.ModelViewSet):
    """
    ViewSet for CharacterGift records.

    Manages gifts possessed by characters. Non-staff users see all
    characters they currently play (active roster tenure), regardless
    of whether they are actively puppeting them right now. Pass
    ``?character=<pk>`` to narrow to a single character.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CharacterGiftSerializer
    permission_classes = [IsStaffForBaseWrites]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CharacterGiftFilter

    def get_queryset(self):
        """Filter to characters the current user plays (or all if staff).

        Scoped to the requesting account's own characters — a viewer cannot read
        another character's gifts, including species Minor Gifts (GiftKind.MINOR).
        This scope is the ADR-0033 concealment gate for #1580.  The broader
        per-gift visibility hardening (staff-readable species gifts, public gift
        catalog vs. character-held gifts, etc.) is owned by #1587 — do NOT widen
        this queryset without coordinating with that issue.

        Non-staff also never see an ultimate through ``gift_detail.techniques``
        (#4098 final fix round 2, item 1) — holding the gift is not the same as
        having discovered the ultimate through Audere, and this prefetch otherwise
        leaked name + description to any player who holds the gift.
        """
        user = self.request.user
        technique_qs = Technique.objects.select_related("effect_type")
        if not user.is_staff:
            technique_qs = technique_qs.filter(is_ultimate=False)
        queryset = CharacterGift.objects.select_related("gift").prefetch_related(
            Prefetch(
                "gift__resonances",
                queryset=Resonance.objects.select_related(
                    "affinity", "modifier_target__codex_entry"
                ),
                to_attr="cached_resonances",
            ),
            Prefetch(
                "gift__techniques",
                queryset=technique_qs,
                to_attr="cached_techniques",
            ),
        )
        if user.is_staff:
            return queryset
        character_ids = RosterEntry.objects.for_account(cast(AccountDB, user)).character_ids()
        return queryset.filter(character_id__in=character_ids)

    def perform_destroy(self, instance: CharacterGift) -> None:
        """A removed gift takes its natural weapon with it (#4898)."""
        from django.db import transaction  # noqa: PLC0415

        from world.items.services.natural_weapons import deprovision_natural_weapon  # noqa: PLC0415

        with transaction.atomic():
            deprovision_natural_weapon(instance.character, instance.gift)
            instance.delete()


class CharacterAnimaViewSet(viewsets.ModelViewSet):
    """
    ViewSet for CharacterAnima records.

    Manages character anima (magical energy) tracking. Non-staff users
    see all characters they currently play (active roster tenure),
    regardless of whether they are actively puppeting them right now.
    Pass ``?character=<pk>`` to narrow to a single character.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CharacterAnimaSerializer
    permission_classes = [IsStaffForBaseWrites]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CharacterAnimaFilter

    def get_queryset(self):
        """Filter to characters the current user plays (or all if staff).

        Staff-or-own-tenure only. DELIBERATE (Tehom ruling 2026-08-08, #3071) —
        anima is closer to private character state than a public wound badge, so
        no `viewer_can_gm` carve-out exists here either (mirrors
        `world.vitals.views.CharacterVitalsView._can_view`). A scene's GM narrates
        off what the character shows, not a raw resource number. Do not add a
        GM/scene-participant exception without a fresh ruling — see
        `docs/systems/gm.md`, "Pool opacity".
        """
        user = self.request.user
        if user.is_staff:
            return CharacterAnima.objects.all()
        character_ids = RosterEntry.objects.for_account(cast(AccountDB, user)).character_ids()
        return CharacterAnima.objects.filter(character_id__in=character_ids)


# =============================================================================
# Alteration ViewSets
# =============================================================================


class PendingAlterationViewSet(
    ListModelMixin,
    RetrieveModelMixin,
    GenericViewSet,
):
    """ViewSet for pending Mage Scars.

    list: Returns the authenticated player's open pending alterations.
    retrieve: Returns a single pending alteration.
    resolve: Custom action to resolve a pending via author or library path.
    library: Custom action to browse tier-matched library entries.
    """

    serializer_class = PendingAlterationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["status", "tier"]

    def get_queryset(self):
        """Filter to pending alterations for characters owned by the current user.

        Defaults to status=OPEN when no ?status= query param is supplied. Clients may
        pass ?status=resolved (or any other value) to see non-open rows; django-filter
        then applies the explicit status filter on top of the base ownership queryset.
        """
        qs = (
            PendingAlteration.objects.filter(
                character_id__in=RosterEntry.objects.for_account(
                    cast(AccountDB, self.request.user)
                ).character_ids(),
            )
            .select_related(
                "character",
                "origin_affinity",
                "origin_resonance",
                "triggering_scene",
            )
            .order_by("-pk")
        )
        # Apply OPEN default only when the client has not explicitly requested a status.
        if "status" not in self.request.query_params:  # noqa: STRING_LITERAL
            qs = qs.filter(status=PendingAlterationStatus.OPEN)
        return qs

    @extend_schema(
        request=AlterationResolutionSerializer,
        responses={200: AlterationResolutionResponseSerializer},
    )
    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        """Resolve a pending alteration via author-from-scratch or library path."""
        from actions.definitions.alterations import (  # noqa: PLC0415
            ResolveAlterationAction,
            ScarVisibility,
        )

        pending = self.get_object()
        serializer = AlterationResolutionSerializer(
            data=request.data,
            context={
                "pending": pending,
                "request": request,
                "character_sheet": pending.character,
            },
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        kwargs = {
            "pending_id": pending.pk,
            "entry_line": data.get("entry_line", ""),
            "own_entry_line": data.get("own_entry_line", ""),
        }

        library_template = data.get("library_template_id")
        if library_template is not None:
            kwargs["library_template_id"] = library_template.pk
        else:
            kwargs.update(
                {
                    "name": data.get("name", ""),
                    "player_description": data.get("player_description", ""),
                    "observer_description": data.get("observer_description", ""),
                    "weakness_damage_type": data.get("weakness_damage_type_id"),
                    "weakness_magnitude": data.get("weakness_magnitude", 0),
                    "resonance_bonus_magnitude": data.get("resonance_bonus_magnitude", 0),
                    "social_reactivity_magnitude": data.get("social_reactivity_magnitude", 0),
                    "is_visible_at_rest": ScarVisibility.YES
                    if data.get("is_visible_at_rest", False)
                    else ScarVisibility.NO,
                    "parent_template": data.get("parent_template_id"),
                    "body_region": data.get("body_region", ""),
                    "sight_text": data.get("sight_text", ""),
                }
            )

        action_result = ResolveAlterationAction().run(
            actor=pending.character.character,
            **kwargs,
        )
        if not action_result.success:
            return Response(
                {"detail": action_result.message},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "status": "resolved",
                "event_id": action_result.data["event_id"],
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(responses={200: LibraryEntrySerializer(many=True)})
    @action(detail=True, methods=["get"], pagination_class=None)
    def library(self, request, pk=None):
        """Browse tier-matched library entries for a pending alteration."""
        pending = self.get_object()
        entries = get_library_entries(
            tier=pending.tier,
            character_affinity_id=pending.origin_affinity_id,
        )
        serializer = LibraryEntrySerializer(entries, many=True)
        return Response(serializer.data)


class MageScarViewSet(ListModelMixin, GenericViewSet):
    """The resolved Mage Scars whose spot and sight text the player may change (#5403).

    list: every Mage Scar of the characters the account plays; ``?target=`` narrows to one.
    look: set a scar's spot on the body and its sight text, through ``SetScarLookAction``.
    """

    serializer_class = MageScarSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["target"]

    def get_queryset(self):
        character_ids = RosterEntry.objects.for_account(
            cast(AccountDB, self.request.user)
        ).character_ids()
        return editable_scars(character_ids).order_by("-pk")

    def _scar_context(self, scars: list[ConditionInstance]) -> dict[str, object]:
        """The serializer context: names and own texts, read once for every row."""
        sheet_ids = {scar.target_id for scar in scars}
        return {
            **self.get_serializer_context(),
            "character_names": primary_persona_names_for(sheet_ids),
            "scar_looks": scar_looks_for(sheet_ids),
        }

    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        page = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        serializer = self.get_serializer(page, many=True, context=self._scar_context(page))
        return self.get_paginated_response(serializer.data)

    @extend_schema(request=MageScarLookSerializer, responses={200: MageScarSerializer})
    @action(detail=True, methods=["post"], filter_backends=[])
    def look(self, request, pk=None):
        from actions.definitions.alterations import SetScarLookAction  # noqa: PLC0415

        scar = self.get_object()
        body = MageScarLookSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        # Only what the request names is passed on: a field left out is kept.
        sent = {
            name: body.validated_data[name]
            for name in ("body_region", "sight_text")
            if name in request.data
        }
        result = SetScarLookAction().run(
            actor=scar.target.sheet_data.character, scar_id=scar.pk, **sent
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        saved = self.get_object()
        return Response(self.get_serializer(saved, context=self._scar_context([saved])).data)


# =============================================================================
# Resonance Pivot Spec A — Phase 16 API surface (§4.5, §5.6)
# =============================================================================


class ThreadViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """ViewSet for Thread records (Spec A §4.5).

    list / retrieve: returns threads the requesting account owns (staff can
    see all), excluding soft-retired rows.
    create: delegates to the serializer, which calls ``weave_thread`` for the
    character the request acts as (``acting_persona``).
    destroy: soft-retire — sets ``retired_at`` rather than deleting the row,
    so historical references remain.
    """

    serializer_class = ThreadSerializer
    permission_classes = [IsAuthenticated, IsThreadOwner]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = ThreadFilter

    def get_serializer_class(self):
        """One thread also says what its next level costs."""
        return ThreadDetailSerializer if self.action == "retrieve" else ThreadSerializer

    def get_queryset(self):
        """Filter to threads owned by the requesting account; exclude retired."""
        user = self.request.user
        qs = (
            Thread.objects.filter(retired_at__isnull=True)
            .select_related(
                "owner",
                "owner__character",
                "resonance__affinity",
                # Everything a thread's display name reads, so a list costs no query per thread.
                *THREAD_LABEL_RELATED,
            )
            .order_by("-pk")
        )
        if user.is_staff:
            return qs
        character_ids = RosterEntry.objects.for_account(
            cast(AccountDB, user),
        ).character_ids()
        return qs.filter(owner_id__in=character_ids)

    def list(self, request: Request, *args, **kwargs) -> Response:
        """List the page of threads, reading every thread's resonance rows in one query."""
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        threads = list(queryset) if page is None else page
        serializer = self.get_serializer(
            threads,
            many=True,
            context={
                **self.get_serializer_context(),
                "thread_rows": thread_rows_by_thread(threads),
                "open_labels": open_labels_by_relationship_id(threads),
            },
        )
        if page is None:
            return Response(serializer.data)
        return self.get_paginated_response(serializer.data)

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        """Soft-retire the thread by stamping ``retired_at`` instead of deleting.

        Spec A §4.5: DELETE is a soft-retire — retired threads stop appearing
        in list/detail, never contribute to pulls or passives, but remain
        intact so historical journal references keep resolving.
        """
        thread = self.get_object()
        # A retired thread's perks go inactive and their conditions are suppressed (#4458).
        retire_threads([thread], timezone.now())
        sync_thread_perks(thread.owner)
        if thread.target_kind == TargetKind.MANTLE:
            # A retired mantle thread attunes to nothing: the worn conditions its levels
            # gave go with it (#5074).
            from world.items.services.worn_conditions import (  # noqa: PLC0415
                reconcile_worn_conditions,
            )

            reconcile_worn_conditions(thread.owner)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        request=CrossXPLockSerializer,
        responses={200: CrossXPLockResponseSerializer},
    )
    @action(detail=True, methods=["post"])
    def cross_xp_lock(self, request: Request, pk: int | None = None) -> Response:
        """Pay XP to unlock the next level boundary on this thread (Spec A §3.2).

        POST /api/magic/threads/{id}/cross-xp-lock/

        Request body: ``{boundary_level}`` — the XP-locked boundary level to unlock.
        Response: ``{thread_id, unlocked_level, xp_spent}``.
        Idempotent: repeat calls with the same boundary_level return the existing
        ThreadLevelUnlock without re-spending XP.
        """
        thread = self.get_object()
        serializer = CrossXPLockSerializer(
            data=request.data,
            context={"request": request, "thread": thread},
        )
        serializer.is_valid(raise_exception=True)
        unlock = serializer.save()
        return Response(
            {
                "thread_id": thread.pk,
                "unlocked_level": unlock.unlocked_level,
                "xp_spent": unlock.xp_spent,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(request=MoveThreadSerializer, responses={200: ThreadSerializer})
    @action(detail=True, methods=["post"])
    def move(self, request: Request, pk: int | None = None) -> Response:
        """Move a facet thread to another facet for gold (#6164).

        POST /api/magic/threads/{id}/move/ with ``{facet}``. The thread's ``move_cost`` says
        the price in coppers.
        """
        from actions.definitions.threads import MoveThreadAction  # noqa: PLC0415

        thread = self.get_object()
        serializer = MoveThreadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = MoveThreadAction().run(
            actor=thread.owner.character, thread=thread, facet=serializer.validated_data["facet"]
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(thread).data)

    @extend_schema(responses={200: ThreadResonanceOptionsSerializer})
    @action(detail=True, methods=["get"], url_path="resonance-options")
    def resonance_options(self, request: Request, pk: int | None = None) -> Response:
        """Where this thread can be moved, and what the owner carries that pays the rite.

        GET /api/magic/threads/{id}/resonance-options/  (slice 6 of #4672)

        Query: ``from_resonance`` (id of one of the thread's resonances, default the leading
        one) and ``amount`` (points to move, default all of that resonance's row).

        Response: ``{ritual_id, offering_required, offering_count, unavailable_reason,
        options: [{resonance_id, resonance_name, affinity_name, conversion_type,
        projected_points, qualifying: [{item_id, name, mode}]}]}``.
        ``ritual_id`` is null while no retune rite is authored; perform it through
        ``POST /api/magic/rituals/perform/`` with
        ``kwargs: {thread_id, target_resonance, from_resonance?, amount?}``.
        ``qualifying`` is filled only when the rite asks for a target-resonance offering.
        """
        from world.magic.services.drift import (  # noqa: PLC0415
            qualifying_components_by_target,
        )
        from world.magic.services.ritual_components import (  # noqa: PLC0415
            target_resonance_meaning_bar,
            target_resonance_offering_count,
        )
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            thread_resonance_options,
            thread_resonance_ritual,
            thread_resonance_unavailable_reason,
        )

        thread = self.get_object()
        ritual = thread_resonance_ritual()
        options: list = []
        if ritual is not None:
            query: dict = {}
            for key in (_KWARG_FROM_RESONANCE, _KWARG_AMOUNT):
                # Two parameters of this one detail action, not a list filter.
                if key in request.query_params:  # noqa: USE_FILTERSET
                    query[key] = request.query_params[key]  # noqa: USE_FILTERSET
            error = _resolve_retune_kwargs(query)
            if error is not None:
                return error
            options = thread_resonance_options(
                thread, query.get(_KWARG_FROM_RESONANCE), query.get(_KWARG_AMOUNT)
            )
        offering_count = target_resonance_offering_count(ritual) if ritual is not None else 0
        qualifying = {}
        if offering_count:
            items = list(
                ItemInstance.objects.filter(
                    holder_character_sheet_id=thread.owner_id
                ).select_related("template")
            )
            qualifying = qualifying_components_by_target(
                thread.owner,
                [option.resonance for option in options],
                items,
                min_item_meaning=target_resonance_meaning_bar(ritual),
            )
        serializer = ThreadResonanceOptionsSerializer(
            {
                "ritual_id": ritual.pk if ritual is not None else None,
                "offering_required": offering_count > 0,
                "offering_count": offering_count,
                "unavailable_reason": thread_resonance_unavailable_reason(thread, ritual, options),
                "options": options,
            },
            context={"qualifying": qualifying},
        )
        return Response(serializer.data)


def _pull_preview_target(sheet: CharacterSheet, action_ctx: dict) -> ObjectDB | None:
    """The live target a pull preview modulates against, or None (#2035)."""
    # #2035: resolve the optional live target so relationship-bond/Court-regard
    # pull modulation (apply_target_modulation) shows up in the preview exactly
    # as it would at commit time (spend_resonance_for_pull). Gated by
    # can_perceive — this is a free, repeatable, uncommitted read, so (unlike
    # the commit path) it must not become an oracle for probing private
    # regard/relationship facts about personas the requester cannot perceive
    # (mirrors pull_applicability.py's _court_pull_would_have_effect /
    # _relationship_pull_would_have_effect gates, ADR-0086). An unresolvable or
    # unperceivable target silently degrades to the unmodulated preview.
    target_persona_id = action_ctx.get("target_persona_id") if action_ctx else None
    if not target_persona_id:
        return None
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415
    from world.conditions.services import can_perceive  # noqa: PLC0415

    # A face not worn now reaches nobody (#5403).
    target = character_for_web_ref(sheet.character, persona_id=target_persona_id)
    if target is None or not can_perceive(sheet.character, target):
        return None
    return target


def _cast_preview_target(sheet: CharacterSheet, target_id: int) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM - sheet is a CharacterSheet; the target is any game object
    """The object a cast preview is aimed at, or None when she cannot perceive it (#5347).

    A character, or the game object an NPC opponent stands on. Gated by ``can_perceive`` like
    the persona target: a free, repeatable read must not tell her the affinity of something
    she cannot see. An unknown or unseen target degrades to a preview with no edge.
    """
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415
    from world.conditions.services import can_perceive  # noqa: PLC0415

    # A character showing another face is not reached by their own number (#5403).
    target = character_for_web_ref(sheet.character, object_id=target_id)
    if target is None or not can_perceive(sheet.character, target):
        return None
    return target


def _cast_preview_wound(
    sheet: CharacterSheet,
    wound_id: int | None,
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the previewed target
) -> Wound | None:
    """The wound a heal preview mends, or None unless it is one of ``target``'s (#5347, #5436).

    A target showing a face the caster has not seen through has no wound to name by number:
    the answer would say whose wound it is (#5403).
    """
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

    if wound_id is None or target is None:
        return None
    if character_for_web_ref(sheet.character, object_id=target.pk) is None:
        return None
    # A wound's sheet shares its character's pk, so the target's pk names the sheet.
    return Wound.objects.filter(pk=wound_id, character_sheet_id=target.pk).first()


class ThreadPullPreviewView(APIView):
    """Read-only preview of a resonance pull (Spec A §5.6).

    POST /api/magic/thread-pull-preview/

    ``?character_sheet=<id>`` names the character the pull is for. Request body: ``{tier,
    thread_ids[], payers?, burn_parts?, action_context?, technique_id?,
    target_id?, wound_id?}`` (``payers`` maps a thread id to the resonance id paying for it,
    else its leading resonance, #5123; ``burn_parts`` is ``[{resonance_id, points}]``, #5347;
    ``target_id`` is the object the cast is aimed at and ``wound_id`` the wound a heal mends).
    Response: ``{resonance_cost, anima_cost, affordable, resolved_effects[], per_thread[],
    capped_intensity, burn, safe, power}``; ``burn``, ``safe`` and ``power`` are null without
    ``technique_id`` (#4736, #5347).
    Never mutates state.
    """

    permission_classes = [IsAuthenticated, IsAdminUser | PlaysCatalogSheet]

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=ThreadPullPreviewRequestSerializer,
        responses={200: ThreadPullPreviewResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        """Run the preview and return its wire representation."""
        serializer = ThreadPullPreviewRequestSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        sheet = named_sheet(request)

        burn_asked: list[dict] = data["burn_parts"]
        burn_resonances = Resonance.objects.in_bulk([part["resonance_id"] for part in burn_asked])
        if len(burn_resonances) != len(burn_asked):
            return Response(
                {"detail": "That resonance does not exist."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        burn_parts = [
            BurnPartRequest(resonance=burn_resonances[part["resonance_id"]], points=part["points"])
            for part in burn_asked
        ]

        thread_ids: list[int] = data["thread_ids"]
        threads = list(
            Thread.objects.filter(
                pk__in=thread_ids,
                owner=sheet,
                retired_at__isnull=True,
            ).select_related("resonance", "owner")
        )
        if len(threads) != len(thread_ids):
            return Response(
                {"detail": _ERR_THREAD_NOT_FOUND},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            payers = resolve_pull_payers(sheet.pk, thread_ids, data.get("payers"))
        except InvalidImbueAmount as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)

        combat_encounter = None
        action_ctx = data.get("action_context") or {}
        encounter_id = action_ctx.get("combat_encounter_id") if action_ctx else None
        if encounter_id:
            from world.combat.models import CombatEncounter  # noqa: PLC0415

            # Only a fight she is in: the preview reads the encounter's lethality, so an
            # encounter she is not part of is treated as no encounter at all (#5347).
            combat_encounter = CombatEncounter.objects.filter(
                pk=encounter_id, participants__character_sheet=sheet
            ).first()

        target = _pull_preview_target(sheet, action_ctx)
        if data.get("target_id") is not None:
            target = _cast_preview_target(sheet, data["target_id"]) or target
        wound = _cast_preview_wound(sheet, data.get("wound_id"), target)

        technique = None
        technique_id = data.get("technique_id")
        if technique_id is not None:
            # Only a technique she knows: the preview reads its runtime intensity.
            technique = get_object_or_404(
                Technique, pk=technique_id, character_grants__character=sheet
            )

        try:
            result = preview_resonance_pull(
                technique=technique,
                character_sheet=sheet,
                tier=data["tier"],
                threads=threads,
                combat_encounter=combat_encounter,
                scene_id=data.get("scene_id"),
                excluded_kinds=SOCIAL_PULL_EXCLUDED_KINDS if data.get("exclude_gift") else None,
                target=target,
                burn_parts=burn_parts,
                wound=wound,
                payers=payers,
            )
        except InvalidImbueAmount as exc:
            return Response(
                {"detail": exc.user_message},
                status=status.HTTP_400_BAD_REQUEST,
            )

        response_serializer = ThreadPullPreviewResponseSerializer(result)
        return Response(response_serializer.data)


class RitualViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """ViewSet exposing authored Rituals with author-restricted PATCH.

    Used by the frontend to discover available rituals and their `input_schema`
    for rendering the perform form. The actual dispatch happens through
    `RitualPerformView` at `POST /api/magic/rituals/perform/`.

    PATCH is restricted to the Ritual's author or staff. DELETE is disabled
    (rituals are not deleted via API — staff can remove from admin).
    """

    queryset = Ritual.objects.select_related(
        "check_config__stat",
        "check_config__skill",
        "check_config__check_type",
        "check_config__primal_resonance",
        "check_config__outward_resonance",
    ).order_by("name")
    permission_classes = [IsAuthenticated, IsRitualAuthorOrStaff]
    pagination_class = StandardResultsSetPagination
    http_method_names = ["get", "patch", "head", "options"]

    def get_serializer_class(self):
        """Use write serializer for PATCH, read serializer otherwise."""
        if self.action == "partial_update":
            return RitualPatchSerializer
        return RitualSerializer

    def get_serializer_context(self) -> dict:
        """Add the character the requester acts as and the ritual ids they know, once a page."""
        context = super().get_serializer_context()
        persona = self.acting_persona
        context["known_ritual_ids"] = known_ritual_ids_for_persona(self.request.user, persona)
        context["acting_sheet"] = None if persona is None else persona.character_sheet
        return context

    def get_queryset(self):
        """Visibility IS eligibility (#3001): quiescent viewers see hedge rites only.

        Staff and accounts with no selected character see everything (backoffice
        reads); a selected character with no magical profile browses only
        ``hedge_accessible`` rituals — the same predicate the perform and
        draft seams enforce (``ritual_visible_to``).

        A SCENE_ACTION ritual is a character's own anima ritual (#5280), so a player
        sees only the one the character she is browsing as knows. Staff see them all.
        """
        from world.magic.services.resonance_environment import magical_profile  # noqa: PLC0415

        queryset = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return queryset
        persona = self.acting_persona
        queryset = queryset.filter(
            ~Q(execution_kind=RitualExecutionKind.SCENE_ACTION)
            | Q(pk__in=known_ritual_ids_for_persona(user, persona))
        )
        # Accounts without a selected character browse the unfiltered catalog.
        sheet = persona.character_sheet if persona is not None else None
        if sheet is None or magical_profile(sheet) is not None:
            return queryset
        return queryset.filter(hedge_accessible=True)


def _validate_imbuing_amount(kwargs: dict) -> Response | None:
    """Validate the imbuing ``amount`` kwarg is a positive integer.

    Args:
        kwargs: The kwargs dict carrying ``amount``.

    Returns:
        A 400 ``Response`` if ``amount`` is missing or invalid, else ``None``.
    """
    amount = kwargs.get("amount")
    if not isinstance(amount, int) or amount < 1:
        return Response(
            {"detail": _ERR_IMBUING_REQUIRES_AMOUNT},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


def _resolve_retune_kwargs(kwargs: dict) -> Response | None:
    """Resolve the retune's optional ``from_resonance`` id and ``amount`` in place (#5123).

    ``from_resonance`` becomes a ``Resonance`` and ``amount`` a positive int; either that
    is not one is a 400. Both share their resolvers with the telnet ``ritual`` command.
    """
    from world.magic.exceptions import ThreadResonanceChangeError  # noqa: PLC0415
    from world.magic.services.thread_resonance import (  # noqa: PLC0415
        resolve_retune_amount,
        resolve_target_resonance,
    )

    try:
        if kwargs.get(_KWARG_FROM_RESONANCE) is not None:
            kwargs[_KWARG_FROM_RESONANCE] = resolve_target_resonance(kwargs[_KWARG_FROM_RESONANCE])
        if _KWARG_AMOUNT in kwargs:
            kwargs[_KWARG_AMOUNT] = resolve_retune_amount(kwargs[_KWARG_AMOUNT])
    except (UnknownResonance, ThreadResonanceChangeError) as err:
        return Response({"detail": err.user_message}, status=status.HTTP_400_BAD_REQUEST)
    return None


def _model_ref(value: object) -> object:
    """A model instance as its ``{id, name}`` reference; anything else unchanged.

    A service result may be, or carry, the rows it acted on (the Rite of Attunement returns the
    item, the Ritual of Falling its from/to ``Affinity``); the JSON encoder cannot serialize a
    model.
    """
    return {"id": value.pk, "name": str(value)} if isinstance(value, Model) else value


def _model_ref_dict(pairs: list[tuple[str, object]]) -> dict:
    """``asdict`` dict factory that sends each model instance as its reference."""
    return {key: _model_ref(value) for key, value in pairs}


class RitualPerformView(APIView):
    """Dispatch a Ritual via ``PerformRitualAction.run()`` (Spec A §4.5, #1331).

    POST /api/magic/rituals/perform/?character_sheet=<id>

    Accepts ``{ritual_id, kwargs, components[]}`` for the character ``character_sheet`` names
    (a thread's owner on its page, else the character the tab plays); ``kwargs`` values are
    restricted to primitives by the serializer. For SERVICE rituals that
    take model instances (Imbuing takes a Thread), the view resolves the
    primitive key (``thread_id``) into the live model instance before
    invoking the action. Both telnet and web converge on
    ``actions.definitions.ritual.PerformRitualAction`` — the action catches the
    ritual-surface exceptions and returns a failure ``ActionResult`` whose
    ``message`` is the exception's ``user_message``; this view maps that to
    HTTP 400.
    """

    permission_classes = [IsAuthenticated, IsAdminUser | PlaysCatalogSheet]

    @staticmethod
    def _resolve_imbuing_kwargs(sheet: CharacterSheet, kwargs: dict) -> Response | None:
        """Resolve/validate the imbuing ``thread_id``/``amount`` kwargs in place.

        Returns a 400 ``Response`` on invalid input, else ``None`` (with
        ``kwargs["thread"]`` resolved to an owned, non-retired Thread and
        ``kwargs["resonance"]`` to the resonance that pays: the optional ``resonance_id``,
        else the thread's leading one, #5123).
        """
        thread_id = kwargs.pop("thread_id", None)
        if not isinstance(thread_id, int):
            return Response(
                {"detail": _ERR_IMBUING_REQUIRES_THREAD},
                status=status.HTTP_400_BAD_REQUEST,
            )
        thread = Thread.objects.filter(
            pk=thread_id,
            owner=sheet,
            retired_at__isnull=True,
        ).first()
        if thread is None:
            return Response(
                {"detail": _ERR_THREAD_NOT_FOUND},
                status=status.HTTP_400_BAD_REQUEST,
            )
        kwargs["thread"] = thread
        resonance_id = kwargs.pop("resonance_id", None)
        resonance = thread.resonance
        if resonance_id is not None:
            from world.magic.services.thread_resonance import (  # noqa: PLC0415
                resolve_target_resonance,
            )

            try:
                resonance = resolve_target_resonance(resonance_id)
            except UnknownResonance as err:
                return Response({"detail": err.user_message}, status=status.HTTP_400_BAD_REQUEST)
        kwargs["resonance"] = resonance
        return _validate_imbuing_amount(kwargs)

    @staticmethod
    def _resolve_target_affinity_kwargs(kwargs: dict) -> Response | None:
        """Resolve the Ritual of Falling's ``target_affinity`` id in place.

        Returns a 400 ``Response`` for an unknown id, else ``None`` (with
        ``kwargs["target_affinity"]`` an ``Affinity``). Shares its resolver with the
        telnet ``ritual`` command.
        """
        from world.magic.exceptions import UnknownAffinity  # noqa: PLC0415
        from world.magic.services.fall_redemption import (  # noqa: PLC0415
            resolve_target_affinity,
        )

        if _KWARG_TARGET_AFFINITY not in kwargs:
            return None
        try:
            kwargs[_KWARG_TARGET_AFFINITY] = resolve_target_affinity(kwargs[_KWARG_TARGET_AFFINITY])
        except UnknownAffinity as err:
            return Response({"detail": err.user_message}, status=status.HTTP_400_BAD_REQUEST)
        return None

    def _resolve_primitive_kwargs(
        self, sheet: CharacterSheet, ritual: Ritual, kwargs: dict, *, imbuing: bool
    ) -> Response | None:
        """Turn the primitive-only kwargs surface into the objects the action wants.

        Imbuing takes a Thread and carries ``thread_id``; a ritual whose form offers a pick
        carries the picked row's id. Returns an error Response when a thread, resonance or
        affinity cannot be resolved, or None when the kwargs are ready.
        """
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            THREAD_RESONANCE_SERVICE_PATH,
        )

        if imbuing:
            error = self._resolve_imbuing_kwargs(sheet, kwargs)
            if error is not None:
                return error
        if ritual.service_function_path == THREAD_RESONANCE_SERVICE_PATH:
            error = self._resolve_owned_thread_kwargs(sheet, kwargs)
            if error is not None:
                return error
            error = _resolve_retune_kwargs(kwargs)
            if error is not None:
                return error
        error = self._resolve_target_resonance_kwargs(kwargs)
        if error is not None:
            return error
        error = self._resolve_target_affinity_kwargs(kwargs)
        if error is None:
            self._resolve_chosen_row(sheet, ritual, kwargs)
        return error

    @staticmethod
    def _resolve_chosen_row(sheet: CharacterSheet, ritual: Ritual, kwargs: dict) -> None:
        """Turn the picked row's id into the row, in place, for a ritual whose form offers one.

        Only a row the form offers this character is taken. One that is missing or not offered
        is left out, and the action refuses the ritual in words (#5765). An affinity is
        resolved before this, and ``perform_fall`` refuses one whose path is shut.
        """
        from world.magic.services.ritual_form import chosen_row, ritual_choice  # noqa: PLC0415

        choice = ritual_choice(ritual)
        if choice is None or isinstance(kwargs.get(choice.kwarg), Model):
            return
        row = chosen_row(choice, sheet, kwargs.pop(choice.field, None))
        kwargs.pop(choice.kwarg, None)  # a bare number under the service's own name
        if row is not None:
            kwargs[choice.kwarg] = row

    @staticmethod
    def _resolve_owned_thread_kwargs(sheet: CharacterSheet, kwargs: dict) -> Response | None:
        """Resolve an optional ``thread_id`` into the performer's own live Thread, in place.

        Absent is left to the ritual to refuse; anything else that is not one of the
        performer's live threads (another's, a retired one, a non-integer) is a 400. Shares
        ``resolve_owned_thread`` with the telnet ``ritual`` command.
        """
        from world.magic.exceptions import UnknownOwnedThread  # noqa: PLC0415
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            resolve_owned_thread,
        )

        if _KWARG_THREAD_ID not in kwargs:
            return None
        try:
            kwargs["thread"] = resolve_owned_thread(sheet, kwargs.pop(_KWARG_THREAD_ID))
        except UnknownOwnedThread as err:
            return Response({"detail": err.user_message}, status=status.HTTP_400_BAD_REQUEST)
        return None

    @staticmethod
    def _resolve_target_resonance_kwargs(kwargs: dict) -> Response | None:
        """Resolve a ``target_resonance`` id into a ``Resonance`` in place (slice 6 of #4672).

        Shares ``resolve_target_resonance`` with telnet's ``resonance=``: a non-integer or
        unknown id is a 400.
        """
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            resolve_target_resonance,
        )

        if _KWARG_TARGET_RESONANCE not in kwargs:
            return None
        try:
            kwargs[_KWARG_TARGET_RESONANCE] = resolve_target_resonance(
                kwargs[_KWARG_TARGET_RESONANCE]
            )
        except UnknownResonance as err:
            return Response({"detail": err.user_message}, status=status.HTTP_400_BAD_REQUEST)
        return None

    def _run_imbue_finisher(
        self, sheet: CharacterSheet, ritual: Ritual, kwargs: dict, components: list
    ) -> Response:
        """Perform a web-hosted Rite of Imbuing and the telnet ``thread imbue`` finisher.

        The canonical rite is CEREMONY-kind: performing it only mints the
        PendingRitualEffect the telnet finisher consumes. The web is the
        "specialized host UI" (Ritual.client_hosted) and sends one POST, so both
        run here -- without the finisher the pending effect was created and the
        imbue silently never happened (2026-07 audit). A refused imbue leaves no
        rite in progress and nothing spent (#5123, #5827).
        """
        from actions.definitions.imbue import ImbueAction  # noqa: PLC0415
        from actions.definitions.ritual import perform_rite_and_finish  # noqa: PLC0415

        actor = sheet.character
        finisher_result = perform_rite_and_finish(
            actor,
            ritual,
            lambda: ImbueAction().run(
                actor=actor,
                thread=kwargs["thread"],
                amount=kwargs["amount"],
                resonance_id=kwargs["resonance"].pk,
            ),
            components=components,
            **kwargs,
        )
        if not finisher_result.success:
            return Response({"detail": finisher_result.message}, status=status.HTTP_400_BAD_REQUEST)
        imbue_result = finisher_result.data.get("result")
        return Response(
            {
                "ritual_id": ritual.pk,
                "execution_kind": ritual.execution_kind,
                "result": (
                    asdict(imbue_result) if dataclasses.is_dataclass(imbue_result) else imbue_result
                ),
                "message": finisher_result.message,
                "new_perks_open": bool(finisher_result.data.get("new_perks_open")),
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(parameters=[OpenApiParameter("character_sheet", int, required=True)])
    def post(self, request: Request) -> Response:
        """Validate, resolve, and dispatch the ritual; return a result payload."""
        serializer = RitualPerformRequestSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        sheet = named_sheet(request)

        ritual = data["ritual_id"]
        kwargs: dict = dict(data.get("kwargs") or {})
        components = list(data.get("components") or [])

        # Imbuing takes a Thread. The primitive-only kwargs surface carries
        # ``thread_id``; resolve here (covers both the canonical CEREMONY
        # ritual and a staff-authored SERVICE variant).
        imbuing = is_imbuing_ritual(
            name=ritual.name, service_function_path=ritual.service_function_path
        )
        error = self._resolve_primitive_kwargs(sheet, ritual, kwargs, imbuing=imbuing)
        if error is not None:
            return error

        from actions.definitions.ritual import PerformRitualAction  # noqa: PLC0415

        # The canonical Rite of Imbuing is CEREMONY-kind, and the web sends one POST
        # for the rite and its finisher.
        if imbuing and ritual.execution_kind == RitualExecutionKind.CEREMONY:
            return self._run_imbue_finisher(sheet, ritual, kwargs, components)

        # Both telnet and web converge on PerformRitualAction.run() (#1331).
        # run() does not propagate the ritual-surface exceptions: the action
        # catches them and returns a failure ActionResult whose ``message`` is
        # the exception's ``user_message``. Map that straight to HTTP 400.
        action_result = PerformRitualAction().run(
            actor=sheet.character,
            ritual=ritual,
            components_provided=components,
            **kwargs,
        )
        if not action_result.success:
            return Response(
                {"detail": action_result.message},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = action_result.data.get("result")
        # The action's line, which a service result may extend (the thread retune does), so
        # the web shows what telnet prints.
        payload: dict = {
            "ritual_id": ritual.pk,
            "execution_kind": ritual.execution_kind,
            "message": action_result.message,
        }
        if ritual.execution_kind == RitualExecutionKind.SERVICE and result is not None:
            payload["new_perks_open"] = bool(action_result.data.get("new_perks_open"))
            payload["result"] = (
                asdict(result, dict_factory=_model_ref_dict)
                if dataclasses.is_dataclass(result)
                else _model_ref(result)
            )
        return Response(payload, status=status.HTTP_200_OK)


class ThreadWeavingTeachingOfferViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only ViewSet for ThreadWeavingTeachingOffer records (Spec A §4.5)."""

    queryset = ThreadWeavingTeachingOffer.objects.select_related(
        "teacher",
        # FK chain consumed by ThreadWeavingTeachingOfferSerializer.teacher_display_name
        # (RosterTenure.display_name walks roster_entry → character_sheet → character).
        "teacher__roster_entry__character_sheet__character",
        "unlock",
        "unlock__unlock_trait",
        "unlock__unlock_gift",
        "unlock__unlock_type",
    ).order_by("-pk")
    serializer_class = ThreadWeavingTeachingOfferSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = ThreadWeavingTeachingOfferFilter

    @extend_schema(
        request=AcceptTeachingOfferSerializer,
        responses={201: AcceptTeachingOfferResponseSerializer},
    )
    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def accept(self, request: Request, pk: int | None = None) -> Response:
        """Accept a ThreadWeavingTeachingOffer on behalf of the requesting learner.

        POST /api/magic/teaching-offers/{id}/accept/

        The learner is the character the request acts as.
        """
        offer = self.get_object()
        serializer = AcceptTeachingOfferSerializer(
            data=request.data,
            context={"request": request, "view": self, "offer": offer},
        )
        serializer.is_valid(raise_exception=True)
        accepted = serializer.save()
        char_unlock = accepted.unlock
        return Response(
            {
                "id": char_unlock.pk,
                "unlock_id": char_unlock.unlock_id,
                "xp_spent": char_unlock.xp_spent,
                "message": accepted.message,
                "bonus_development_points": accepted.bonus_development_points,
            },
            status=status.HTTP_201_CREATED,
        )


# =============================================================================
# Resonance Pivot Spec C — Pose + Scene Entry Endorsement surfaces (Tasks 23, 24)
# =============================================================================

# Error messages — module constants keep tests stable and satisfy STRING_LITERAL.


class PoseEndorsementViewSet(
    ActingPersonaMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    GenericViewSet,
):
    """Create + delete-if-unsettled pose endorsements (Spec C Task 23), and answer proposals.

    Listing is not supported here — use ResonanceGrantViewSet (Task 25) for
    audit queries.

    POST /api/magic/pose-endorsements/ — create an endorsement. On a pose that named no
        resonance it is saved waiting for the poser (``awaiting_acceptance`` true).
    DELETE /api/magic/pose-endorsements/<pk>/ — retract an unsettled endorsement.
    POST /api/magic/pose-endorsements/<pk>/change/ — the endorser picks another resonance,
        body ``{"resonance": <resonance id>}``; the row waits for the poser again (#5327).
    POST /api/magic/pose-endorsements/<pk>/accept/ — the poser, the scene's GM or staff accept a
        waiting pick; no body (#5327).
    POST /api/magic/pose-endorsements/<pk>/decline/ — the same people decline it, which deletes
        the row; no body, 204 (#5327).

    Change, accept and decline read only the endorsements the requester made, was endorsed
    by, or GMs the scene of (staff read all); DELETE reads only the ones she made; anyone else
    gets a 404.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = PoseEndorsement.objects.select_related(
        "endorser_sheet",
        "endorsee_sheet",
        "interaction",
        "resonance",
    )
    serializer_class = PoseEndorsementSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):  # type: ignore[override]
        """Scope what an action may reach to the rows it is about (#5327).

        ``destroy`` reads only the endorsements the requester's own characters made, so
        another player's pick and a missing one both answer 404. ``change``, ``accept`` and
        ``decline`` read the ones she made, was endorsed by, or GMs the scene of when she can
        read the pose. Who plays a character follows the loan rule (``playable_by``): a lent
        NPC's borrower reads and answers it, and the holder who lent it away does not. Staff
        read all of them for the three answers.
        """
        qs = super().get_queryset()
        if self.action not in {"change", "accept", "decline", "destroy"}:
            return qs
        user = self.request.user
        played = RosterEntry.objects.playable_by(user).values("character_sheet_id")
        if self.action == "destroy":
            return qs.filter(endorser_sheet_id__in=played)
        if user.is_staff:
            return qs
        gm_scenes = SceneParticipation.objects.filter(account=user, is_gm=True).values("scene_id")
        readable = Interaction.objects.readable_by(user).filter(scene__in=gm_scenes).values("pk")
        return qs.filter(
            Q(endorser_sheet_id__in=played)
            | Q(endorsee_sheet_id__in=played)
            | Q(interaction__scene__in=gm_scenes, interaction__in=readable)
        ).distinct()

    def perform_create(self, serializer: PoseEndorsementSerializer) -> None:
        """The endorser is the character the request acts as."""
        serializer.save(endorser_sheet=acting_sheet(self))

    def destroy(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Delete an unsettled endorsement of one's own.

        The queryset holds only the requester's own endorsements, so anyone else's answers
        404. A settled one is refused: the weekly tick has paid it and it is now a record.
        """
        endorsement = self.get_object()
        try:
            withdraw_pose_endorsement(endorsement, request.user)
        except EndorsementValidationError as exc:
            raise Http404(exc.user_message) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        request=ChangePoseEndorsementSerializer, responses={200: PoseEndorsementSerializer}
    )
    @action(detail=True, methods=["post"])
    def change(self, request: Request, pk: str | None = None) -> Response:
        """The endorser picks another resonance; the row waits for the poser again."""
        endorsement = self.get_object()
        body = ChangePoseEndorsementSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            changed = change_pose_endorsement(
                endorsement, body.validated_data["resonance"], request.user
            )
        except EndorsementValidationError as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc
        return Response(self.get_serializer(changed).data)

    @extend_schema(request=None, responses={200: PoseEndorsementSerializer})
    @action(detail=True, methods=["post"])
    def accept(self, request: Request, pk: str | None = None) -> Response:
        """Accept a waiting pick, so the weekly settlement pays it."""
        endorsement = self.get_object()
        try:
            accepted = accept_pose_proposal(endorsement, request.user)
        except EndorsementValidationError as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc
        return Response(self.get_serializer(accepted).data)

    @extend_schema(request=None, responses={204: None})
    @action(detail=True, methods=["post"])
    def decline(self, request: Request, pk: str | None = None) -> Response:
        """Decline a waiting pick: the row is deleted and pays nothing."""
        endorsement = self.get_object()
        try:
            decline_pose_proposal(endorsement, request.user)
        except EndorsementValidationError as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class SceneEntryEndorsementViewSet(
    ActingPersonaMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    GenericViewSet,
):
    """Create + retrieve — scene-entry endorsements are immutable (Spec C Task 24).

    DELETE is deferred until ResonanceGrantReversal ships. Grant fires
    immediately at creation time — no weekly settlement step. Retrieve is
    exposed so the detail URL is registered, which means DELETE returns 405
    (Method Not Allowed) rather than 404 (not found).

    POST /api/magic/scene-entry-endorsements/ — create an endorsement.
    GET  /api/magic/scene-entry-endorsements/<pk>/ — retrieve an endorsement.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = SceneEntryEndorsement.objects.select_related(
        "endorser_sheet",
        "endorsee_sheet",
        "scene",
        "resonance",
    )
    serializer_class = SceneEntryEndorsementSerializer
    permission_classes = [IsAuthenticated]

    def perform_create(self, serializer: SceneEntryEndorsementSerializer) -> None:
        """The endorser is the character the request acts as."""
        serializer.save(endorser_sheet=acting_sheet(self))


# =============================================================================
# Magical-Aesthetic Axis Phase C — StylePresentationEndorsement (Task C3, #1152)
# =============================================================================


class StylePresentationEndorsementViewSet(
    ActingPersonaMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    GenericViewSet,
):
    """Create + retrieve — style-presentation endorsements are immutable (#1152).

    Grant fires immediately at creation time — no weekly settlement step.
    Retrieve is exposed so the detail URL is registered, which means DELETE
    returns 405 (Method Not Allowed) rather than 404 (not found).

    POST /api/magic/style-presentation-endorsements/ — create an endorsement.
    GET  /api/magic/style-presentation-endorsements/<pk>/ — retrieve an endorsement.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = StylePresentationEndorsement.objects.select_related(
        "endorser_sheet",
        "endorsee_sheet",
        "scene",
        "resonance",
    )
    serializer_class = StylePresentationEndorsementSerializer
    permission_classes = [IsAuthenticated]

    def perform_create(self, serializer: StylePresentationEndorsementSerializer) -> None:
        """The endorser is the character the request acts as."""
        serializer.save(endorser_sheet=acting_sheet(self))


# =============================================================================
# Resonance Pivot Spec C — ResonanceGrant read-only ledger (Task 25)
# =============================================================================


class ResonanceGrantViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Read-only audit ledger of all grants. User-scoped; staff see all.

    GET  /api/magic/resonance-grants/       — list (user-scoped or staff-all)
    GET  /api/magic/resonance-grants/<pk>/  — retrieve one row

    Ordering: newest-first (descending granted_at). This is a timeline surface
    and ordering is justified per CLAUDE.md policy.

    Filter params: source, resonance (PK), granted_after, granted_before.
    """

    # Paginated via the project default (ADR-0138): this audit ledger accrues a
    # row every time a character earns resonance (poses, scene entries, style
    # endorsements, dramatic moments, …), so it grows without bound over a
    # character's life — a timeline surface that must be served in pages.
    serializer_class = ResonanceGrantSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ResonanceGrantFilterSet
    queryset = ResonanceGrant.objects.select_related(
        "character_sheet",
        "resonance",
        "bonus_outcome",
    ).order_by("-granted_at")

    def get_queryset(self):  # type: ignore[override]
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff or user.is_superuser:
            return qs
        return qs.filter(played_by(user)).distinct()


class ResonanceGrantUndoViewSet(viewsets.GenericViewSet):
    """Undo a resonance reward (#5327): staff, or the GM of the scene it happened in.

    POST /api/magic/resonance-grants/<pk>/undo/ — no body. Returns ``{id, nullified_at}`` and
    nothing else of the grant: the reader may not know whose character it paid or how much.
    A refusal is a 400 with ``detail`` (already undone). A grant outside the requester's
    reach is a 404, and so is one whose pose she cannot read, so a refusal never reveals that
    a reward exists. This is an action, never a model update: nothing here writes a row
    directly.

    There is no list or retrieve (``ResonanceGrantViewSet`` is the ledger), so the paginator is
    off and the filter set is the ledger's own, there for the detail lookup only.
    """

    queryset = ResonanceGrant.objects.select_related("character_sheet", "resonance")
    serializer_class = ResonanceGrantSerializer
    permission_classes = [IsAuthenticated, CanUndoResonanceGrant]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ResonanceGrantFilterSet
    pagination_class = None
    http_method_names = ["post", "options"]

    def get_queryset(self):  # type: ignore[override]
        """Staff reach every grant. A GM reaches the scene-bound rewards of her own scenes
        whose pose she can read (one table, ``REWARD_SCENE_PATHS``, names them all)."""
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        gm_scenes = SceneParticipation.objects.filter(account=user, is_gm=True).values("scene_id")
        readable = Interaction.objects.readable_by(user).filter(scene__in=gm_scenes).values("pk")
        return qs.filter(undoable_in_scenes(gm_scenes, readable)).distinct()

    @extend_schema(
        request=None,
        responses={
            200: inline_serializer(
                name="UndoneResonanceGrant",
                fields={
                    "id": serializers.IntegerField(),
                    "nullified_at": serializers.DateTimeField(),
                },
            )
        },
    )
    @action(detail=True, methods=["post"])
    def undo(self, request: Request, pk: str | None = None) -> Response:
        """Lower the character's totals by what the grant paid and stamp the ledger row."""
        grant = self.get_object()
        try:
            undone = undo_resonance_grant(grant, request.user)
        except ResonanceUndoError as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc
        return Response({"id": undone.pk, "nullified_at": undone.nullified_at})


# =============================================================================
# Resonance Pivot Spec B — Soul Tether API views (Phase 11)
# =============================================================================


class SoulTetherDetailView(APIView):
    """View tether state (Spec B §18).

    GET /api/magic/soul-tether/{relationship_id}/

    Returns Hollow current/max, Thread levels, Sineater stats, and roles.
    Either party may retrieve; relationship_id may be either directional row. Anyone who plays
    neither character of the bond, and is not staff, gets a 404 (#5177): the numbers are the
    bond's own. An NPC a GM runs counts as played.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: SoulTetherDetailSerializer})
    def get(self, request: Request, relationship_id: int) -> Response:
        """Fetch and serialise the tether state for the given relationship."""
        from world.relationships.models import CharacterRelationship  # noqa: PLC0415

        rel = get_object_or_404(CharacterRelationship, pk=relationship_id, is_soul_tether=True)
        played = {entry.character_sheet_id for entry in request.user.cached_roster_entries}
        if not request.user.is_staff and not {rel.source_id, rel.target_id} & played:
            raise Http404
        serializer = SoulTetherDetailSerializer(rel, context={"request": request})
        return Response(serializer.data)


class SoulTetherRescueView(ActingPersonaMixin, APIView):
    """Sineater performs stage-3+ rescue ritual (Spec B §9).

    POST /api/magic/soul-tether/rescue/

    Accepts ``{sinner_sheet_id, resonance_id, scene_id}``; the Sineater is the character the
    request acts as.
    Calls ``perform_soul_tether_rescue``; returns the RescueOutcome payload.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=SoulTetherRescueSerializer,
        responses={200: RescueOutcomeSerializer},
    )
    def post(self, request: Request) -> Response:
        """Validate and dispatch perform_soul_tether_rescue; return outcome payload."""
        serializer = SoulTetherRescueSerializer(
            data=request.data,
            context={"request": request, "view": self},
        )
        serializer.is_valid(raise_exception=True)
        outcome = serializer.save()
        return Response(
            RescueOutcomeSerializer(outcome).data,
            status=status.HTTP_200_OK,
        )


class SoulTetherDissolveView(ActingPersonaMixin, APIView):
    """Dissolve a Soul Tether bond (Spec B §13).

    POST /api/magic/soul-tether/dissolve/

    Accepts ``{relationship_id}``. Either party may dissolve, as the character the request
    acts as.
    Calls ``dissolve_soul_tether``; returns HTTP 204 on success.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(request=DissolveSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        """Validate and dispatch dissolve_soul_tether; return 204 on success."""
        serializer = DissolveSerializer(
            data=request.data,
            context={"request": request, "view": self},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class SineatingPendingOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only Sineater-facing inbox of pending Sineating offers (Task 1.6).

    GET /api/magic/soul-tether/sineating/pending/
    GET /api/magic/soul-tether/sineating/pending/{id}/

    Scoped to the authenticated user as the Sineater — returns only offers where
    the caller's character sheets appear as the Sineater.
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type:
        from world.magic.serializers import SineatingPendingOfferSerializer  # noqa: PLC0415

        return SineatingPendingOfferSerializer

    def get_queryset(self):
        from world.magic.models.soul_tether import SineatingPendingOffer  # noqa: PLC0415

        # The characters the requester plays now, a lent NPC included (the loan-aware rule the
        # Sineating options and decline surfaces use), never a bare tenure join.
        played = [entry.character_sheet_id for entry in self.request.user.cached_roster_entries]
        from world.magic.services.sineating import shown_tether_offers  # noqa: PLC0415

        offers = SineatingPendingOffer.objects.filter(sineater_sheet_id__in=played)
        shown = shown_tether_offers(offers.select_related("sinner_sheet", "sineater_sheet"))
        return (
            offers.filter(pk__in=[offer.pk for offer in shown])
            .select_related("sinner_sheet", "scene", "resonance")
            .order_by("-created_at")
        )


class PendingStageAdvanceOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only Sineater-facing inbox of pending stage-advance bonus offers (Task 1.7).

    GET /api/magic/soul-tether/stage-advance/pending/
    GET /api/magic/soul-tether/stage-advance/pending/{id}/

    Scoped to the authenticated user as the Sineater — returns only offers where
    the caller's character sheets appear as the Sineater. The UI should also
    filter client-side by ``expires_at`` to hide already-expired rows (the server
    does not proactively prune; rows are deleted on the next respond attempt).
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type:
        from world.magic.serializers import PendingStageAdvanceOfferSerializer  # noqa: PLC0415

        return PendingStageAdvanceOfferSerializer

    def get_queryset(self):
        from world.magic.models.soul_tether import PendingStageAdvanceOffer  # noqa: PLC0415

        played = [entry.character_sheet_id for entry in self.request.user.cached_roster_entries]
        from world.magic.services.sineating import shown_tether_offers  # noqa: PLC0415

        offers = PendingStageAdvanceOffer.objects.filter(sineater_sheet_id__in=played)
        shown = shown_tether_offers(offers.select_related("sinner_sheet", "sineater_sheet"))
        return (
            offers.filter(pk__in=[offer.pk for offer in shown])
            .select_related("sinner_sheet", "scene", "resonance")
            .order_by("-created_at")
        )


class StageAdvanceRespondView(ActingPersonaMixin, APIView):
    """Sineater accepts or declines a stage-advance bonus offer (Spec B §8.1).

    POST /api/magic/soul-tether/stage-advance/respond/

    Looks up the persisted ``PendingStageAdvanceOffer`` row, validates TTL and
    co-location, then delegates to ``resolve_stage_advance_prompt_from_db``.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=StageAdvanceRespondSerializer,
        responses={200: StageAdvanceBonusResultSerializer},
    )
    def post(self, request: Request) -> Response:
        """Validate offer + dispatch resolve; return result payload."""
        serializer = StageAdvanceRespondSerializer(
            data=request.data,
            context={"request": request, "view": self},
        )
        serializer.is_valid(raise_exception=True)
        result = serializer.save()

        out = StageAdvanceBonusResultSerializer(result)
        return Response(out.data, status=status.HTTP_200_OK)


# =============================================================================
# Audere / Audere Majora shared helpers (#873, #543)
# =============================================================================


def _account_scoped_offer_queryset(model, user, *select_related: str):
    """Return a queryset of offer rows scoped to the authenticated user's active tenures.

    Shared by ``PendingAudereOfferViewSet`` and ``PendingAudereMajoraOfferViewSet``;
    both models use the same FK path to the account and the same ordering/distinct.
    ``select_related`` is passed through so each ViewSet can add its own
    model-specific related fields on top of the common ``character_sheet`` select.
    """
    return (
        model.objects.filter(played_by(user))
        .select_related(*select_related)
        .order_by("-created_at")
        .distinct()
    )


def _dispatch_respond(
    request: Request, serializer_cls, result_serializer_cls, *, view: ActingPersonaMixin
) -> Response:
    """Validate ownership via ``serializer_cls``, dispatch the service, and return the result.

    Shared by ``AudereRespondView`` and ``AudereMajoraRespondView``; both follow the
    same validate → save → serialize pattern with different serializer pairs.
    """
    serializer = serializer_cls(data=request.data, context={"request": request, "view": view})
    serializer.is_valid(raise_exception=True)
    result = serializer.save()
    return Response(result_serializer_cls(result).data, status=status.HTTP_200_OK)


class PendingAudereOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only inbox of pending Audere offers (#873).

    GET /api/magic/audere/pending/
    GET /api/magic/audere/pending/{id}/

    Scoped to the authenticated user's character sheets (active tenures).
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type:
        from world.magic.serializers import PendingAudereOfferSerializer  # noqa: PLC0415

        return PendingAudereOfferSerializer

    def get_queryset(self):
        from world.magic.audere import PendingAudereOffer  # noqa: PLC0415

        return _account_scoped_offer_queryset(
            PendingAudereOffer, self.request.user, "character_sheet"
        )


class AudereRespondView(ActingPersonaMixin, APIView):
    """Accept or decline a pending Audere offer (#873).

    POST /api/magic/audere/respond/  {offer_id, accept}
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=AudereRespondSerializer,
        responses={200: AudereOfferResultSerializer},
    )
    def post(self, request: Request) -> Response:
        """Validate ownership + dispatch resolve_audere_offer; return the result."""
        return _dispatch_respond(
            request, AudereRespondSerializer, AudereOfferResultSerializer, view=self
        )


class AudereUltimatesView(ActingPersonaMixin, APIView):
    """The owner's Audere state: open reveal, readied pick, deferred-death line (#4098).

    GET /api/magic/audere/ultimates/ reads the character the request acts as.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: AudereUltimateStateSerializer})
    def get(self, request: Request) -> Response:
        from world.magic.services.ultimates import audere_ultimate_state  # noqa: PLC0415

        state = audere_ultimate_state(acting_sheet(self))
        return Response(AudereUltimateStateSerializer(state).data, status=status.HTTP_200_OK)


class ChooseUltimateView(ActingPersonaMixin, APIView):
    """POST /api/magic/audere/ultimates/choose/  {choice_key}, as the acting character."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=ChooseUltimateSerializer, responses={200: ReadiedUltimateSerializer})
    def post(self, request: Request) -> Response:
        return _dispatch_respond(
            request, ChooseUltimateSerializer, ReadiedUltimateSerializer, view=self
        )


# =============================================================================
# Audere Majora REST surface (#543)
# =============================================================================


class PendingAudereMajoraOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only inbox of pending Audere Majora (Crossing) offers (#543).

    GET /api/magic/audere-majora/pending/
    GET /api/magic/audere-majora/pending/{id}/

    Scoped to the authenticated user's character sheets (active tenures).
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type:
        from world.magic.serializers import PendingAudereMajoraOfferSerializer  # noqa: PLC0415

        return PendingAudereMajoraOfferSerializer

    def get_queryset(self):
        from world.magic.audere_majora import PendingAudereMajoraOffer  # noqa: PLC0415

        return _account_scoped_offer_queryset(
            PendingAudereMajoraOffer, self.request.user, "threshold", "character_sheet"
        )


class AudereMajoraRespondView(ActingPersonaMixin, APIView):
    """Accept or decline a pending Audere Majora (Crossing) offer (#543).

    POST /api/magic/audere-majora/respond/  {offer_id, accept, path_id, declaration_text}
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=AudereMajoraRespondSerializer,
        responses={200: AudereMajoraCrossingResultSerializer},
    )
    def post(self, request: Request) -> Response:
        """Validate ownership + dispatch resolve_audere_majora_offer; return the result."""
        return _dispatch_respond(
            request,
            AudereMajoraRespondSerializer,
            AudereMajoraCrossingResultSerializer,
            view=self,
        )


# =============================================================================
# Entry flourish REST surface (#1140)
# =============================================================================


class PendingEntryFlourishOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only inbox of pending entry-flourish offers (#1140).

    GET /api/magic/entry-flourish/pending/
    GET /api/magic/entry-flourish/pending/{id}/

    Scoped to the authenticated user's character sheets (active tenures).
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type:
        from world.magic.serializers import PendingEntryFlourishOfferSerializer  # noqa: PLC0415

        return PendingEntryFlourishOfferSerializer

    def get_queryset(self):
        from world.magic.entry_flourish import PendingEntryFlourishOffer  # noqa: PLC0415

        return _account_scoped_offer_queryset(
            PendingEntryFlourishOffer, self.request.user, "character_sheet", "scene"
        )


class EntryFlourishRespondView(APIView):
    """Pick a resonance to broadcast for a pending entry-flourish offer (#1140).

    POST /api/magic/entry-flourish/respond/  {offer_id, resonance_id}
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=EntryFlourishRespondSerializer,
        responses={200: EntryFlourishResultSerializer},
    )
    def post(self, request: Request) -> Response:
        """Resolve the entry-flourish offer via action dispatch (telnet + web converge)."""
        from actions.definitions.social import ResolveFlourishOfferAction  # noqa: PLC0415
        from world.magic.entry_flourish import PendingEntryFlourishOffer  # noqa: PLC0415

        serializer = EntryFlourishRespondSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        offer_id = serializer.validated_data["offer_id"]
        resonance_id = serializer.validated_data["resonance_id"]

        sheets = CharacterSheet.objects.filter(played_by(request.user, ""))
        offer = get_object_or_404(
            PendingEntryFlourishOffer, pk=offer_id, character_sheet__in=sheets
        )
        resonance = get_object_or_404(Resonance, pk=resonance_id)

        actor = offer.character_sheet.character
        result = ResolveFlourishOfferAction().run(actor=actor, offer=offer, resonance=resonance)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        entry_result = result.data["entry_flourish_result"]
        return Response(EntryFlourishResultSerializer(entry_result).data)


# =============================================================================
# Drift correction REST surface (#4733, slice 4 of #4672)
# =============================================================================


class PendingDriftConversionOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only inbox of the caller's open chances to atone (#4733, one per character, #5124).

    GET /api/magic/drift-correction/pending/
    GET /api/magic/drift-correction/pending/{id}/

    Scoped to the authenticated user's character sheets (active tenures). A chance stays open
    until the rite of settling spends it, so a finished scene hides nothing.
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type:
        return DriftConversionOfferSerializer

    def get_queryset(self) -> QuerySet:
        from world.magic.models import DriftConversionOffer  # noqa: PLC0415

        return _account_scoped_offer_queryset(
            DriftConversionOffer, self.request.user, "character_sheet", "scene"
        )


def _plain_detail(errors: object) -> str:
    """Every message in DRF validation ``errors``, field names dropped, joined by spaces."""
    if isinstance(errors, dict):
        parts = [_plain_detail(value) for value in errors.values()]
    elif isinstance(errors, list):
        parts = [_plain_detail(value) for value in errors]
    else:
        return str(errors)
    return " ".join(part for part in parts if part)


class AnimaRitualSetupViewSet(GenericViewSet):
    """The picks of the character's anima ritual: what she may choose, and the free first setup
    (#5280).

    A ViewSet of its own, never part of ``RitualViewSet``: that is a ``ModelViewSet`` whose
    ``create`` would let any player write a ritual. Every route names the character the ritual
    belongs to with ``?character_sheet=<id>`` (#5593), because the sheet page that creates one
    may be about another of the player's characters than the one the tab plays.
    ``PlaysCatalogSheet`` refuses one the requester may not play (404); staff may name any.

    GET  /api/magic/anima-ritual/resonances/
        The Primal and the Celestial or Abyssal resonances she holds, the picks the ritual
        carries, whether they are locked, and what attuning costs. With no ritual yet the picks
        are empty, so the create dialog can offer what she holds (#5210). ``teacher`` names the
        NPC and room she must go to for her first ritual, or is null (#5603).
    POST /api/magic/anima-ritual/define/  {name, description, stat_id, skill_id,
        primal_resonance_id?, outward_resonance_id?}
        Creates her first anima ritual for free, through ``create_first_ritual`` (#5210,
        #5603). When an NPC teaches it she must stand in the NPC's room, and a roll follows.
        Replies 201 ``{id, name, message}``; a refusal is a 400 ``{detail}``.
    POST /api/magic/anima-ritual/set-up/  {primal_resonance_id, outward_resonance_id}
        Writes both picks for free, once. A refusal is a 400 ``{detail}``.
    POST /api/magic/anima-ritual/attune/  {primal_resonance_id, outward_resonance_id}
        Pays to change the picks after the first setup, through ``AttuneAnimaRitualAction``.
        Replies ``{choices, message, changed}``; a refusal is a 400 ``{detail}``.

    The ``GET`` returns one object, so ``pagination_class`` is ``None``.
    """

    permission_classes = [IsAuthenticated, IsAdminUser | PlaysCatalogSheet]
    pagination_class = None
    filter_backends: list = []
    serializer_class = AnimaRitualChoicesSerializer
    queryset = CharacterSheet.objects.none()  # every route resolves its own character

    @staticmethod
    def _require_ritual(sheet: CharacterSheet) -> None:
        from world.magic.services.anima import get_character_anima_ritual  # noqa: PLC0415

        ritual = get_character_anima_ritual(sheet.character)
        if ritual is None or ritual.check_config_or_none is None:
            msg = "You have no anima ritual to set up."
            raise NotFound(msg)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        responses={200: AnimaRitualChoicesSerializer},
    )
    @action(detail=False, methods=["get"], url_path="resonances")
    def resonances(self, request: Request) -> Response:
        from world.magic.services.anima_ritual_picks import anima_ritual_choices  # noqa: PLC0415
        from world.npc_services.anima_ritual_teaching import teacher_for  # noqa: PLC0415

        sheet = named_sheet(request)
        choices = dataclasses.replace(
            anima_ritual_choices(sheet), teacher=teacher_for(sheet, request.user)
        )
        return Response(AnimaRitualChoicesSerializer(choices).data)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=AnimaRitualDefineSerializer,
        responses={201: AnimaRitualDefinedSerializer},
    )
    @action(detail=False, methods=["post"], url_path="define")
    def define(self, request: Request) -> Response:
        """Create the character's first anima ritual from the player's picks, for free."""
        from world.npc_services.anima_ritual_teaching import (  # noqa: PLC0415
            create_first_ritual,
        )

        serializer = AnimaRitualDefineSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"detail": _plain_detail(plain_errors(serializer.errors))},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        try:
            first = create_first_ritual(
                named_sheet(request),
                request.user,
                name=data["name"].strip(),
                description=data["description"].strip(),
                stat=data["stat_id"],
                skill=data["skill_id"],
                primal=data.get("primal_resonance_id"),
                outward=data.get("outward_resonance_id"),
            )
        except (
            InputRefused,
            AnimaRitualDefineError,
            AnimaCheckChangeError,
            AnimaRitualPickError,
        ) as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        except DjangoValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            AnimaRitualDefinedSerializer(
                {"id": first.ritual.pk, "name": first.ritual.name, "message": first.message}
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=AnimaRitualSetUpSerializer,
        responses={200: AnimaRitualChoicesSerializer},
    )
    @action(detail=False, methods=["post"], url_path="set-up")
    def set_up(self, request: Request) -> Response:
        from world.magic.services.anima_ritual_picks import (  # noqa: PLC0415
            anima_ritual_choices,
            set_up_anima_ritual_resonances,
        )

        serializer = AnimaRitualSetUpSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"detail": _plain_detail(plain_errors(serializer.errors))},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        sheet = named_sheet(request)
        self._require_ritual(sheet)
        try:
            set_up_anima_ritual_resonances(
                sheet, data.get("primal_resonance_id"), data.get("outward_resonance_id")
            )
        except AnimaRitualPickError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        except DjangoValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AnimaRitualChoicesSerializer(anima_ritual_choices(sheet)).data)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=AnimaRitualAttuneSerializer,
        responses={200: AnimaRitualAttunedSerializer},
    )
    @action(detail=False, methods=["post"], url_path="attune")
    def attune(self, request: Request) -> Response:
        """Pay to change the picks: converges on ``AttuneAnimaRitualAction`` with telnet.

        A refusal (nothing changes, an unheld or wrong-affinity pick, too little resonance or
        action points) is a 400 ``{detail}`` and spends nothing. A failed roll is a 200: the
        costs are spent and the picks are as they were, which the ``message`` says.
        """
        from actions.definitions.anima_ritual import AttuneAnimaRitualAction  # noqa: PLC0415
        from world.magic.services.anima_ritual_picks import anima_ritual_choices  # noqa: PLC0415

        serializer = AnimaRitualAttuneSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"detail": _plain_detail(plain_errors(serializer.errors))},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        sheet = named_sheet(request)
        self._require_ritual(sheet)
        primal, outward = data["primal_resonance_id"], data["outward_resonance_id"]
        result = AttuneAnimaRitualAction().run(
            actor=sheet.character,
            primal_resonance_id=primal.pk if primal else None,
            outward_resonance_id=outward.pk if outward else None,
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        reply = {
            "choices": anima_ritual_choices(sheet),
            "message": result.message,
            "changed": result.data["changed"],
        }
        return Response(AnimaRitualAttunedSerializer(reply).data)


class AnimaRitualEndorsementViewSet(ListModelMixin, GenericViewSet):
    """The anima rituals waiting for the requester's answer, and the answer (#5280).

    GET  /api/magic/anima-ritual-endorsements/?scene=<id>
        The requester's own pending rows: rituals that reached for a character they play, newest
        first. ``scene`` narrows to one scene.
    POST /api/magic/anima-ritual-endorsements/<id>/answer/  {endorse: bool}
        Answers through ``EndorseAnimaRitualAction`` (telnet ``ritual endorse|withhold``
        converges on it). Only the player of the partner may answer (403 otherwise); a ritual no
        longer pending is a 400 ``{detail}``.
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = AnimaRitualEndorsementFilterSet
    serializer_class = AnimaRitualEndorsementSerializer

    def get_permissions(self) -> list:
        permissions = super().get_permissions()
        if self.action == "answer":
            permissions.append(PlaysTheRitualPartner())
        return permissions

    def get_queryset(self) -> QuerySet:
        from world.magic.constants import AnimaRitualEndorsement  # noqa: PLC0415

        rows = AnimaRitualPerformance.objects.select_related(
            "performer_persona", "outward_resonance__affinity", "target_character"
        )
        if self.action == "answer":
            # Any row: an answered one is refused in words by the action, not hidden as a 404.
            return rows
        played = RosterEntry.objects.for_account(cast(AccountDB, self.request.user)).character_ids()
        # A row whose performer's persona or outward resonance is gone has nothing to ask about.
        return rows.filter(
            endorsement=AnimaRitualEndorsement.PENDING,
            target_character_id__in=played,
            performer_persona__isnull=False,
            outward_resonance__isnull=False,
        ).order_by("-performed_at")

    @extend_schema(
        request=AnimaRitualAnswerSerializer,
        responses={
            200: inline_serializer(
                name="AnimaRitualAnswerResponse",
                fields={
                    "detail": serializers.CharField(),
                },
            )
        },
    )
    @action(detail=True, methods=["post"], url_path="answer")
    def answer(self, request: Request, pk: str | None = None) -> Response:
        from actions.definitions.anima_ritual import EndorseAnimaRitualAction  # noqa: PLC0415

        row = self.get_object()
        serializer = AnimaRitualAnswerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = EndorseAnimaRitualAction().run(
            actor=row.target_character.character,
            performance_id=row.pk,
            endorse=serializer.validated_data["endorse"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": result.message})


class SettlingRiteView(APIView):
    """The rite of settling (#5124): read what it would take, and perform it.

    GET  /api/magic/settling-rite/?character_sheet=<id>
        The character's waiting reflections, the carried items that count as the offering,
        and whether the rite is set up. Only the character's own player may read it.
    POST /api/magic/settling-rite/?character_sheet=<id>  {component_ids}
        Dispatches ``PerformSettlingRiteAction`` for that character: one offering, one roll,
        every waiting reflection. A refusal is a 400 ``{detail}``.
    """

    permission_classes = [IsAuthenticated, PlaysCatalogSheet]

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        responses={200: SettlingRiteReadingSerializer},
    )
    def get(self, request: Request) -> Response:
        from world.magic.services.settling_preview import settling_rite_reading  # noqa: PLC0415

        sheet = named_sheet(request)
        items = ItemInstance.objects.filter(holder_character_sheet_id=sheet.pk).select_related(
            "template"
        )
        return Response(SettlingRiteReadingSerializer(settling_rite_reading(sheet, items)).data)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=SettlingRitePerformSerializer,
        responses={200: SettlingRiteResultSerializer},
    )
    def post(self, request: Request) -> Response:
        """Dispatch the rite through its action (telnet + web converge)."""
        from actions.definitions.drift_correction import (  # noqa: PLC0415
            PerformSettlingRiteAction,
        )

        serializer = SettlingRitePerformSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            # The same {detail} shape an action refusal has: the player reads the sentence,
            # never the request field it came from.
            return Response(
                {"detail": _plain_detail(plain_errors(serializer.errors))},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        result = PerformSettlingRiteAction().run(
            actor=data["sheet"].character, components_provided=data["components"]
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(SettlingRiteResultSerializer(result.data["settling_rite_result"]).data)


# =============================================================================
# Gift/technique acquisition surface (#2116)
# =============================================================================


class PurchaseGiftUnlockView(ActingPersonaMixin, APIView):
    """Spend XP to purchase a GiftUnlock — the web face of `purchase_gift_unlock` (#2116).

    POST /api/magic/gift-unlocks/purchase/
    Body: {gift_unlock_id, teacher_tenure_id?}; the learner is the acting character.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=PurchaseGiftUnlockRequestSerializer,
        responses={
            201: inline_serializer(
                name="PurchaseGiftUnlockResponse",
                fields={
                    "gift_unlock_id": serializers.IntegerField(),
                    "receipt_id": serializers.IntegerField(),
                    "message": serializers.CharField(),
                    "bonus_development_points": serializers.IntegerField(),
                },
            )
        },
    )
    def post(self, request: Request) -> Response:
        """Validate and dispatch PurchaseGiftUnlockAction; return the receipt ids."""
        from actions.definitions.gift_acquisition import PurchaseGiftUnlockAction  # noqa: PLC0415

        serializer = PurchaseGiftUnlockRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sheet = acting_sheet(self)

        result = PurchaseGiftUnlockAction().run(
            actor=sheet.character,
            gift_unlock_id=serializer.validated_data["gift_unlock_id"],
            teacher_tenure_id=serializer.validated_data.get("teacher_tenure_id"),
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response({**result.data, "message": result.message}, status=status.HTTP_201_CREATED)


class AcceptTechniqueOfferView(ActingPersonaMixin, APIView):
    """Accept a TechniqueTeachingOffer — the web face of `accept_technique_offer` (#2116).

    POST /api/magic/technique-offers/accept/
    Body: {offer_id}; the learner is the acting character.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=AcceptTechniqueOfferRequestSerializer,
        responses={
            201: inline_serializer(
                name="AcceptTechniqueOfferResponse",
                fields={
                    "offer_id": serializers.IntegerField(),
                    "character_technique_id": serializers.IntegerField(),
                    "technique_id": serializers.IntegerField(),
                },
            )
        },
    )
    def post(self, request: Request) -> Response:
        """Validate and dispatch AcceptTechniqueOfferAction; return the minted ids."""
        from actions.definitions.gift_acquisition import AcceptTechniqueOfferAction  # noqa: PLC0415

        serializer = AcceptTechniqueOfferRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sheet = acting_sheet(self)

        result = AcceptTechniqueOfferAction().run(
            actor=sheet.character,
            offer_id=serializer.validated_data["offer_id"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data, status=status.HTTP_201_CREATED)


# =============================================================================
# Magic Progression Dashboard (GET /api/magic/progression/)
# =============================================================================


class MagicProgressionView(ActingPersonaMixin, APIView):
    """Progression dashboard payload for a character's magic journey.

    Returns all six stage views with per-stage milestone lists and
    discovery metadata in one round-trip.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: ProgressionStageSerializer(many=True)})
    def get(self, request: Request) -> Response:
        """Return the progression dashboard for the acting character."""
        from world.magic.services.progression_dashboard import (  # noqa: PLC0415
            build_progression_dashboard,
        )

        sheet = acting_sheet(self)
        stages = build_progression_dashboard(sheet, is_staff=request.user.is_staff)
        return Response({"stages": ProgressionStageSerializer(stages, many=True).data})


# =============================================================================
# Thread Hub Summary (GET /api/magic/thread-hub-summary/)
# =============================================================================


class ThreadHubSummaryView(APIView):
    """Aggregate dashboard payload for the Thread Hub page.

    Returns resonance balances, prospect ID lists (ready/near-xp-lock/blocked),
    and per-TargetKind weaving eligibility flags in one round-trip.
    """

    permission_classes = [IsAuthenticated, PlaysCatalogSheet]

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        responses={200: ThreadHubSummarySerializer},
    )
    def get(self, request: Request) -> Response:
        """Return the Thread Hub summary for the character ``?character_sheet=`` names."""
        from world.magic.constants import TargetKind  # noqa: PLC0415
        from world.magic.models.weaving import CharacterThreadWeavingUnlock  # noqa: PLC0415
        from world.magic.services.threads import (  # noqa: PLC0415
            imbue_ready_threads,
            near_xp_lock_threads,
            threads_blocked_by_cap,
            weaving_eligibility_for,
        )
        from world.traits.models import CharacterTraitValue  # noqa: PLC0415

        sheet = named_sheet(request)
        balances = [
            {
                "resonance_id": cr.resonance_id,
                "balance": cr.balance,
                "lifetime_earned": cr.lifetime_earned,
                "flavor_text": cr.flavor_text,
            }
            for cr in CharacterResonance.objects.filter(character_sheet=sheet)
        ]
        ready = [t.pk for t in imbue_ready_threads(sheet)]
        near = [
            {
                "thread_id": p.thread.pk,
                "boundary_level": p.boundary_level,
                "xp_cost": p.xp_cost,
                "dev_points_to_boundary": p.dev_points_to_boundary,
            }
            for p in near_xp_lock_threads(sheet)
        ]
        blocked = [t.pk for t in threads_blocked_by_cap(sheet)]
        eligibility = weaving_eligibility_for(sheet)

        # Picker data for the Weave Thread Wizard anchor steps.
        # Reads from character handler caches — zero extra queries after first load.
        unlocks = list(
            CharacterThreadWeavingUnlock.objects.filter(character=sheet).select_related(
                "unlock",
                "unlock__unlock_trait",
                "unlock__unlock_gift",
            )
        )
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            technique_display_name,
        )

        character = sheet.character
        weavable_traits: list[dict] = []
        weavable_techniques: list[dict] = []
        weavable_relationship_type_ids: list[int] = []

        for cu in unlocks:
            unlock = cu.unlock
            kind = unlock.target_kind

            if kind == TargetKind.TRAIT and unlock.unlock_trait_id:
                trait = unlock.unlock_trait
                tv = character.traits.get_trait_object(trait.name)
                if isinstance(tv, CharacterTraitValue) and tv.value > 0:
                    weavable_traits.append(
                        {
                            "trait_id": trait.pk,
                            "name": trait.name,
                            "trait_type": trait.trait_type,
                            "value": tv.value,
                        }
                    )
            elif kind == TargetKind.TECHNIQUE and unlock.unlock_gift_id:
                gift = unlock.unlock_gift
                weavable_techniques.extend(
                    {
                        "technique_id": technique.pk,
                        "name": technique_display_name(character, technique),
                        "gift_id": gift.pk,
                        "gift_name": gift.name,
                    }
                    for technique in character.techniques.all()
                    if technique.gift_id == gift.pk
                )
            elif kind == TargetKind.RELATIONSHIP_TRACK and unlock.unlock_type_id:
                weavable_relationship_type_ids.append(unlock.unlock_type_id)

        payload = {
            "balances": balances,
            "ready_thread_ids": ready,
            "near_xp_lock_thread_ids": near,
            "blocked_thread_ids": blocked,
            "weaving_eligibility": eligibility,
            "weavable_traits": weavable_traits,
            "weavable_techniques": weavable_techniques,
            "weavable_relationship_type_ids": weavable_relationship_type_ids,
        }
        return Response(ThreadHubSummarySerializer(payload).data)


class RitualSessionViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """Multi-participant ritual session endpoints (Covenants Slice B §4.12).

    Scoping (non-staff): sessions where the user is initiator OR invited participant.
    Staff: all sessions.

    Actions:
    - list / retrieve: read
    - create: draft (initiator-only, non-SINGLE_ACTOR rituals)
    - destroy: cancel (initiator-only)
    - accept / decline: participant-only
    - fire: initiator-only, threshold-gated
    """

    # Every write is the acting character's (``acting_persona``, #5593): the invitation
    # answered, the anima paid and the right to fire or cancel. Reading covers every
    # character in ``readable_sheet_ids``. A comment, not the docstring, which
    # is published as each endpoint's description.

    pagination_class = None
    filter_backends = [DjangoFilterBackend]
    filterset_class = RitualSessionFilterSet
    permission_classes = [IsAuthenticated]

    def get_serializer_context(self) -> dict:
        """Compute the requester's sheet ids ONCE (2026-07 audit).

        RitualSessionListSerializer.get_my_role re-ran
        ``RosterEntry.for_account(...).character_ids()`` per row on an
        unpaginated list; seed it here so the serializer reads from context.
        """
        context = super().get_serializer_context()
        user = self.request.user
        if user.is_authenticated:
            context["my_sheet_ids"] = readable_sheet_ids(user)
        return context

    def get_queryset(self):
        """Scope to sessions where user is initiator or invited participant."""
        from django.db.models import Q  # noqa: PLC0415

        qs = RitualSession.objects.select_related("ritual", "initiator").prefetch_related(
            Prefetch(
                "participants",
                queryset=RitualSessionParticipant.objects.select_related(
                    "character_sheet", "persona"
                ),
                to_attr="participants_cached",
            ),
            "references__ref_covenant",  # noqa: PREFETCH_STRING
            "references__ref_covenant_role",  # noqa: PREFETCH_STRING
            "references__ref_organization",  # noqa: PREFETCH_STRING
        )
        if self.action == "list":
            # One that ran out is left out of the list; asked for by id it still answers,
            # so that accepting or firing it is refused in words.
            qs = qs.filter(expires_at__gt=timezone.now())
        user = self.request.user
        my_sheet_ids = readable_sheet_ids(user)
        if self.action == "list":
            from world.magic.services.sessions import sessions_closed_to  # noqa: PLC0415

            qs = qs.exclude(pk__in=sessions_closed_to(my_sheet_ids))
        if user.is_staff:
            return qs.order_by("-created_at")
        return (
            qs.filter(
                Q(initiator_id__in=my_sheet_ids)
                | Q(participants__character_sheet_id__in=my_sheet_ids)
            )
            .distinct()
            .order_by("-created_at")
        )

    def get_serializer_class(self):
        from world.magic.serializers import (  # noqa: PLC0415
            RitualSessionAcceptSerializer,
            RitualSessionDetailSerializer,
            RitualSessionDraftSerializer,
            RitualSessionListSerializer,
        )

        if self.action == "create":
            return RitualSessionDraftSerializer
        if self.action == "retrieve":
            return RitualSessionDetailSerializer
        if self.action in ("accept", "decline"):
            return RitualSessionAcceptSerializer
        return RitualSessionListSerializer

    def get_permissions(self):
        from world.magic.permissions import (  # noqa: PLC0415
            IsInvitedParticipant,
            IsRitualSessionInitiator,
            IsRitualSessionParticipantOrInitiator,
        )

        if self.action == "destroy":
            return [IsAuthenticated(), IsRitualSessionInitiator()]
        if self.action == "fire":
            return [IsAuthenticated(), IsRitualSessionInitiator()]
        if self.action in ("accept", "decline"):
            return [IsAuthenticated(), IsInvitedParticipant()]
        if self.action == "retrieve":
            return [IsAuthenticated(), IsRitualSessionParticipantOrInitiator()]
        return super().get_permissions()

    def perform_create(self, serializer) -> None:
        """Call draft_session with the serializer's validated_data."""
        from world.magic.services.sessions import draft_session  # noqa: PLC0415

        session = draft_session(**serializer.validated_data)
        serializer.instance = session

    def perform_destroy(self, instance) -> None:
        """Cancel = delete via the typed service (which has its own select_for_update)."""
        from world.magic.services.sessions import cancel_session  # noqa: PLC0415

        cancel_session(session=instance)

    @extend_schema(
        request=RitualSessionDraftSerializer,
        responses={201: RitualSessionDetailSerializer},
    )
    def create(self, request: Request, *args, **kwargs) -> Response:
        """POST /api/rituals/sessions/ — draft a new session.

        Request body: RitualSessionDraftSerializer.
        Response: RitualSessionDetailSerializer (201) — includes the new
        session's id so the frontend can navigate to its detail page.
        """
        from world.magic.services.sessions import SESSION_REFUSALS  # noqa: PLC0415

        serializer = RitualSessionDraftSerializer(
            data=request.data, context={"request": request, "view": self}
        )
        serializer.is_valid(raise_exception=True)
        try:
            self.perform_create(serializer)
        except SESSION_REFUSALS as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        out = RitualSessionDetailSerializer(
            serializer.instance, context={"request": request, "view": self}
        )
        return Response(out.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def accept(self, request: Request, pk: int | None = None) -> Response:
        """Accept invitation, supplying participant_kwargs + references.

        Mirrors telnet's ``ritual join`` auto-fire behavior (#3045): a
        site-convened session (e.g. a Durance opened via ``durance convene`` /
        ``DuranceConveneView``) has no live initiator to issue a separate
        ``fire`` call, so this checks the same
        ``adapter.should_auto_fire(session=...)`` telnet's ``_maybe_auto_fire``
        does and fires immediately when true. Every other adapter's
        ``should_auto_fire`` returns False, so this is a no-op for ordinary
        (non-Durance, non-site-convened) sessions.
        """
        from commands.ritual_adapters import get_adapter  # noqa: PLC0415
        from world.magic.exceptions import RitualSessionError, ThresholdNotMetError  # noqa: PLC0415
        from world.magic.serializers import (  # noqa: PLC0415
            RitualSessionAcceptSerializer,
            RitualSessionDetailSerializer,
        )
        from world.magic.services.sessions import (  # noqa: PLC0415
            SESSION_REFUSALS,
            accept_session,
            fire_session,
            invitation_to_answer,
        )

        session = self.get_object()
        participant = invitation_to_answer(session.pk, acting_sheet_ids(self))
        if participant is None:
            return Response(
                {"detail": "You are not an invited participant of this session."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = RitualSessionAcceptSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            accept_session(
                participant=participant,
                participant_kwargs=data.get("participant_kwargs", {}),
                references=data.get("references", []),
            )
        except RitualSessionError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)

        if get_adapter(session.ritual).should_auto_fire(session=session):
            try:
                fire_session(session=session)
            except ThresholdNotMetError:
                # Still waiting on other participants — session survives; fall through
                # to the normal accepted-state response below.
                pass
            except SESSION_REFUSALS as exc:
                return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
            else:
                # fire_session deletes the session row on success — nothing left to
                # refresh/serialize (mirrors telnet's "the rite is complete" message).
                return Response(
                    {"detail": "The rite is complete.", "fired": True},
                    status=status.HTTP_200_OK,
                )

        session.refresh_from_db()
        out = RitualSessionDetailSerializer(session, context={"request": request, "view": self})
        return Response(out.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def decline(self, request: Request, pk: int | None = None) -> Response:
        """Decline invitation. Returns 204 if session was deleted, 200 otherwise."""
        from world.magic.exceptions import RitualSessionError  # noqa: PLC0415
        from world.magic.serializers import RitualSessionDetailSerializer  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            decline_session,
            invitation_to_answer,
        )

        session = self.get_object()
        participant = invitation_to_answer(session.pk, acting_sheet_ids(self))
        if participant is None:
            return Response(
                {"detail": "You are not an invited participant of this session."},
                status=status.HTTP_403_FORBIDDEN,
            )
        session_pk = session.pk
        try:
            decline_session(participant=participant)
        except RitualSessionError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        # If session was deleted by the decline, return 204.
        if not RitualSession.objects.filter(pk=session_pk).exists():
            return Response(status=status.HTTP_204_NO_CONTENT)
        session.refresh_from_db()
        out = RitualSessionDetailSerializer(session, context={"request": request, "view": self})
        return Response(out.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def contribute(self, request: Request, pk: int | None = None) -> Response:
        """Pay anima into the session's pool (#3001): channel, prick, gash, or sacrifice."""
        from world.magic.constants import AnimaContributionKind, ParticipantState  # noqa: PLC0415
        from world.magic.exceptions import RitualPoolError  # noqa: PLC0415
        from world.magic.serializers import (  # noqa: PLC0415
            RitualSessionContributeSerializer,
            RitualSessionDetailSerializer,
        )
        from world.magic.services import ritual_pool  # noqa: PLC0415

        session = self.get_object()
        my_sheet_ids = acting_sheet_ids(self)
        contributor_sheet = None
        if session.initiator_id in my_sheet_ids:
            contributor_sheet = session.initiator
        else:
            participant = RitualSessionParticipant.objects.filter(
                session=session,
                character_sheet_id__in=my_sheet_ids,
                state=ParticipantState.ACCEPTED,
            ).first()
            if participant is not None:
                contributor_sheet = participant.character_sheet
        if contributor_sheet is None:
            return Response(
                {"detail": "Only the initiator or an accepted participant may contribute."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = RitualSessionContributeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        kind = data["kind"]
        try:
            if kind == AnimaContributionKind.CHANNEL:
                ritual_pool.contribute_channel(
                    ritual=session.ritual,
                    contributor_sheet=contributor_sheet,
                    amount=data["amount"],
                    session=session,
                )
            elif kind == AnimaContributionKind.PRICK:
                ritual_pool.contribute_prick(
                    ritual=session.ritual, contributor_sheet=contributor_sheet, session=session
                )
            elif kind == AnimaContributionKind.GASH:
                ritual_pool.contribute_gash(
                    ritual=session.ritual, contributor_sheet=contributor_sheet, session=session
                )
            else:
                from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

                victim = data["victim_sheet"]
                # A character showing another face is not reached by their number (#5403).
                actor = contributor_sheet.character
                if character_for_web_ref(actor, object_id=victim.pk) is None:
                    raise serializers.ValidationError({"victim_sheet_id": ["No such character."]})
                ritual_pool.contribute_sacrifice(
                    ritual=session.ritual,
                    sacrificer_sheet=contributor_sheet,
                    victim_sheet=data["victim_sheet"],
                    lethal=data["lethal"],
                    session=session,
                )
        except RitualPoolError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        session.refresh_from_db()
        out = RitualSessionDetailSerializer(session, context={"request": request, "view": self})
        return Response(out.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def fire(self, request: Request, pk: int | None = None) -> Response:
        """Initiator-only fire. Returns {result_kind, result_id} envelope.

        ``result_id`` is null for a rite that answers with something other than one row: the
        Durance returns a receipt for each person it raised, its registration a report.
        """
        from django.db.models import Model  # noqa: PLC0415

        from world.magic.constants import ParticipationRule  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            SESSION_REFUSALS,
            fire_session,
        )

        session = self.get_object()
        rule = session.ritual.participation_rule
        try:
            result = fire_session(session=session)
        except SESSION_REFUSALS as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        if rule == ParticipationRule.FORMATION:
            result_kind = "covenant"
        elif rule == ParticipationRule.INDUCTION:
            result_kind = "membership"
        elif rule == ParticipationRule.BILATERAL:
            # Soul Tether returns a RelationshipCapstone.
            result_kind = "capstone"
        else:
            result_kind = "unknown"
        result_id = result.pk if isinstance(result, Model) else None
        return Response(
            {"result_kind": result_kind, "result_id": result_id},
            status=status.HTTP_200_OK,
        )


class ApplicablePullsView(ActingPersonaMixin, APIView):
    """POST /api/magic/applicable-pulls/ → per-thread applicability rows.

    Returns one row per active (non-retired) thread owned by the character the request
    acts as. Each row carries ``{thread_id, applicable, inapplicable_reason}``.
    ``inapplicable_reason`` is null when ``applicable`` is true.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=ApplicablePullsRequestSerializer,
        responses={200: ThreadApplicabilitySerializer(many=True)},
    )
    def post(self, request: Request) -> Response:
        """Compute and return per-thread applicability for the given action context."""
        serializer = ApplicablePullsRequestSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        sheet = acting_sheet(self)

        technique = None
        technique_id = data.get("technique_id")
        if technique_id:
            technique = Technique.objects.filter(pk=technique_id).first()

        context = PullActionContext(
            technique=technique,
            effect_type_id=data.get("effect_type_id"),
            target_persona_id=data.get("target_persona_id"),
            scene_id=data.get("scene_id"),
            excluded_kinds=SOCIAL_PULL_EXCLUDED_KINDS if data.get("exclude_gift") else None,
        )
        rows = compute_thread_applicability(sheet, context)
        return Response(ThreadApplicabilitySerializer(rows, many=True).data)


# =============================================================================
# Dramatic Moment Tagging — GM/staff endpoint (#1139)
# =============================================================================

# Error messages — module constants keep tests stable and satisfy STRING_LITERAL.
_ERR_DRAMATIC_MOMENT_PERMISSION = "Only the scene's GM, owner, or staff may tag dramatic moments."


class DramaticMomentTypeViewSet(mixins.ListModelMixin, GenericViewSet):
    """Read-only list of authored dramatic-moment types for the tag picker (#1139)."""

    queryset = DramaticMomentType.objects.all()
    serializer_class = DramaticMomentTypeSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # small authored catalog
    filter_backends = []


class DramaticMomentTagViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, GenericViewSet):
    """Create + list dramatic-moment tags, gated to scene GM/owner/staff (#1139, #5327).

    POST /api/magic/dramatic-moment-tags/ — tag a character's dramatic moment. The scene's GM
        and staff may name any resonance; a scene owner who is not its GM tags with the moment
        type's own resonance or one the character already has. Nobody tags a character she
        plays. The permission is checked before anything in the body is validated, so a stranger
        learns nothing about which ids exist, and the answer never names the real character.
    GET  /api/magic/dramatic-moment-tags/ — the tags of scenes the requester GMs or owns (staff
        read all), filterable by ``scene``; ``character_sheet`` is staff's alone.
    """

    queryset = DramaticMomentTag.objects.select_related(
        "moment_type", "character_sheet", "scene", "interaction"
    ).order_by("-tagged_at")
    serializer_class = DramaticMomentTagSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = DramaticMomentTagFilter

    def get_queryset(self):  # type: ignore[override]
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        own_scenes = SceneParticipation.objects.filter(account=user).filter(
            Q(is_gm=True) | Q(is_owner=True)
        )
        return qs.filter(scene__in=own_scenes.values("scene_id"))

    def _scenes_named_by(self, data: object) -> list[Scene | None]:
        """The scenes a tag request points at, from its raw ids: the named ``scene`` and the
        named pose's scene. An id that is not a number or finds nothing counts as no scene, so
        the permission check below answers the same for it as for a scene the user lacks."""
        scenes: list[Scene | None] = []
        if not isinstance(data, Mapping):
            return [None]
        scene_id, pose_id = data.get("scene"), data.get("interaction")
        try:
            if scene_id not in (None, ""):
                scenes.append(Scene.objects.filter(pk=int(scene_id)).first())
            if pose_id not in (None, ""):
                pose = Interaction.objects.filter(pk=int(pose_id)).select_related("scene").first()
                scenes.append(pose.scene if pose is not None else None)
        except (TypeError, ValueError):
            scenes.append(None)
        return scenes or [None]

    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        from world.scenes.permissions import IsSceneGMOrOwnerOrStaff  # noqa: PLC0415

        permission = IsSceneGMOrOwnerOrStaff()
        for scene in self._scenes_named_by(request.data):
            if scene is None or not permission.has_object_permission(request, self, scene):
                if request.user.is_staff:
                    continue
                raise PermissionDenied(_ERR_DRAMATIC_MOMENT_PERMISSION)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer: DramaticMomentTagSerializer) -> None:
        serializer.save(tagged_by=self.request.user)


# =============================================================================
# Prepared per-character Audere text (#4101)
# =============================================================================

_ERR_PREPARED_TEXT_ALREADY_USED = "That text was used by a crossing and is now a record."


class _BatchedCharacterNameListMixin:
    """Shared ``list()`` override for the two prepared-text ViewSets (#4101).

    ``CharacterSheet.primary_persona`` is a ``.get()``, which is NOT
    prefetch-cacheable — calling it once per row in a list response is an N+1.
    This batches the whole page's primary-persona names into one extra query
    (``primary_persona_names_for``) and hands it to the serializer via context,
    rather than a ``to_attr`` prefetch on the idmapper-cached ``CharacterSheet``/
    ``Persona`` models. Non-list actions (retrieve/create/update) are single-row
    and keep the serializer's own per-object fallback.
    """

    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        objs = page if page is not None else queryset
        names = primary_persona_names_for(obj.character_sheet_id for obj in objs)
        context = {**self.get_serializer_context(), "character_names": names}
        serializer = self.get_serializer(objs, many=True, context=context)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)


class PreparedCrossingTextViewSet(_BatchedCharacterNameListMixin, viewsets.ModelViewSet):
    """Staff or the character's table GM prepares a character's own Crossing text (#4101).

    Private to its author: a player never reads their own unused prepared text (it is
    a spoiler, resolved only at crossing time), and an unrelated GM never sees it either
    — ``get_queryset`` scopes non-staff to characters at one of their own active tables.
    """

    serializer_class = PreparedCrossingTextSerializer
    permission_classes = [IsAuthenticated, CanPrepareCharacterText]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PreparedCrossingTextFilter
    pagination_class = StandardResultsSetPagination
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        user = self.request.user
        if user.is_staff:
            return CharacterCrossingText.objects.select_related("prepared_by")
        return (
            CharacterCrossingText.objects.select_related("prepared_by")
            .filter(
                character_sheet__personas__gm_table_memberships__left_at__isnull=True,
                character_sheet__personas__gm_table_memberships__table__gm__account=user,
            )
            .distinct()
        )

    def perform_destroy(self, instance: CharacterCrossingText) -> None:
        if instance.crossing_id is not None:
            raise serializers.ValidationError({"detail": _ERR_PREPARED_TEXT_ALREADY_USED})
        instance.delete()


class PreparedSurgeTextViewSet(_BatchedCharacterNameListMixin, viewsets.ModelViewSet):
    """Staff or the character's table GM prepares a character's own surge line (#4101).

    No patron layer and nothing to "use up" — unlike Crossing text, a surge line is
    reusable (it fires on every surge), so there is no consumed-record refusal here.
    """

    serializer_class = PreparedSurgeTextSerializer
    permission_classes = [IsAuthenticated, CanPrepareCharacterText]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PreparedSurgeTextFilter
    pagination_class = StandardResultsSetPagination
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        user = self.request.user
        if user.is_staff:
            return CharacterSurgeText.objects.select_related("prepared_by")
        return (
            CharacterSurgeText.objects.select_related("prepared_by")
            .filter(
                character_sheet__personas__gm_table_memberships__left_at__isnull=True,
                character_sheet__personas__gm_table_memberships__table__gm__account=user,
            )
            .distinct()
        )


# =============================================================================
# Thread perks (#4458): buy, refund and rename a perk, and read what a thread holds
# =============================================================================


class ThreadPerkViewSet(GenericViewSet):
    """A thread's perk screen and what a player does on it (#4458, #5403).

    Every route names the character the screen is about with ``?character_sheet=<id>`` (the
    thread's owner on its page), and ``PlaysCatalogSheet`` refuses one the requester may not
    play. ``list`` reads one thread's points, held perks and offered perks (``?thread=<id>``,
    the character's own thread). ``held`` reads every held perk across that character's live
    threads. ``buy``, ``refund`` and ``rename`` dispatch the
    thread perk actions, and a refusal is a 400 carrying the error's own line. ``show`` switches a
    held perk on or off for a persona the same way, and ``preview`` reads how typed texts would
    look on the persona worn now.

    Neither read is paginated: ``list`` answers one object about one thread, and ``held`` answers
    the whole sheet at once in a constant number of queries.
    """

    # The schema generator reads the model here; ``get_queryset`` needs a named character.
    queryset = Thread.objects.none()
    permission_classes = [IsAuthenticated, PlaysCatalogSheet]
    pagination_class = None
    filter_backends = [DjangoFilterBackend]
    filterset_class = ThreadPerkFilter
    serializer_class = ThreadPerkListSerializer

    def get_queryset(self):
        """The live threads of the character ``?character_sheet=`` names."""
        return Thread.objects.filter(
            owner_id=query_character_sheet_id(self.request), retired_at__isnull=True
        ).select_related("owner__character", *THREAD_LABEL_RELATED)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        responses=forced_singular_serializer(ThreadPerkListSerializer),
    )
    def list(self, request: Request) -> Response:
        thread = self.filter_queryset(self.get_queryset()).first()
        if thread is None:
            raise NotFound
        listing = thread_perk_listing(thread)
        return Response(ThreadPerkListSerializer(listing).data)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        responses=HeldThreadPerksSerializer(many=True),
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="held",
        filter_backends=[],
        # Staff read any character's held perks (#4929); every other route is her player's.
        permission_classes=[IsAuthenticated, IsAdminUser | PlaysCatalogSheet],
    )
    def held(self, request: Request) -> Response:
        groups = held_perks_for_sheet(named_sheet(request))
        return Response(HeldThreadPerksSerializer(groups, many=True).data)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=ThreadPerkPreviewSerializer,
        responses={200: PerkPreviewSerializer},
    )
    @action(detail=False, methods=["post"], url_path="preview", filter_backends=[])
    def preview(self, request: Request) -> Response:
        """How typed texts would read on the persona worn now. Writes nothing."""
        body = ThreadPerkPreviewSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        thread = self.get_queryset().filter(pk=data["thread"]).first()
        perk = ThreadPerk.objects.filter(pk=data["perk"]).first()
        if thread is None or perk is None:
            return Response(
                {"detail": PerkDoesNotFit.user_message}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            preview = preview_perk_lines(
                thread, perk, data["custom_look_text"], data["custom_sight_text"]
            )
        except PerkDoesNotFit as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PerkPreviewSerializer(preview).data)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=ThreadPerkShowSerializer,
        responses={200: dict},
    )
    @action(detail=True, methods=["post"], url_path="show", filter_backends=[])
    def show(self, request: Request, pk: str) -> Response:
        body = ThreadPerkShowSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return self._dispatch(
            request,
            ShowThreadPerkAction,
            status.HTTP_200_OK,
            holding_id=_holding_id(pk),
            persona_id=body.validated_data["persona"],
            shown=body.validated_data["shown"],
        )

    def _dispatch(self, request: Request, action_class, success_status: int, **kwargs) -> Response:
        result = action_class().run(actor=named_sheet(request).character, **kwargs)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": result.message, **result.data}, status=success_status)

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=ThreadPerkBuySerializer,
        responses={201: dict},
    )
    @action(detail=False, methods=["post"], url_path="buy", filter_backends=[])
    def buy(self, request: Request) -> Response:
        body = ThreadPerkBuySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        return self._dispatch(
            request,
            BuyThreadPerkAction,
            status.HTTP_201_CREATED,
            thread_id=data["thread"],
            perk_id=data["perk"],
            **_sent_perk_text(request, data),
        )

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=None,
        responses={200: dict},
    )
    @action(detail=True, methods=["post"], url_path="refund", filter_backends=[])
    def refund(self, request: Request, pk: str) -> Response:
        return self._dispatch(
            request, RefundThreadPerkAction, status.HTTP_200_OK, holding_id=_holding_id(pk)
        )

    @extend_schema(
        parameters=[OpenApiParameter("character_sheet", int, required=True)],
        request=ThreadPerkRenameSerializer,
        responses={200: dict},
    )
    @action(detail=True, methods=["post"], url_path="rename", filter_backends=[])
    def rename(self, request: Request, pk: str) -> Response:
        body = ThreadPerkRenameSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        sent = _sent_perk_text(request, body.validated_data)
        return self._dispatch(
            request,
            RenameThreadPerkAction,
            status.HTTP_200_OK,
            holding_id=_holding_id(pk),
            **sent,
        )


_PERK_TEXT_FIELDS = (
    "custom_name",
    "custom_description",
    "custom_look_text",
    "custom_sight_text",
)


def _sent_perk_text(request: Request, data: dict) -> dict[str, str]:
    """The player's perk texts the request names. A field left out keeps what is saved."""
    return {name: data[name] for name in _PERK_TEXT_FIELDS if name in request.data}


def _holding_id(raw: str) -> int | None:
    """The holding id in the URL, or None when it is not digits (the action refuses it)."""
    return int(raw) if raw.isascii() and raw.isdigit() else None
