"""
Character Creation API views.
"""

from collections import defaultdict
from http import HTTPMethod
import logging
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.roster.services.heredity import TraitOptions

from django.db.models import Case, IntegerField, Prefetch, QuerySet, Value, When
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404 as drf_get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer, Serializer
from rest_framework.views import APIView

from world.character_creation.coloring import reconcile_colorings, shade_swatches
from world.character_creation.constants import (
    LIFE_LOADED_FOR_KEY,
    ApplicationStatus,
    OfferChapter,
)
from world.character_creation.filters import (
    CGCombatStyleOptionFilter,
    CGGiftOptionFilter,
    CGTechniqueOptionFilter,
    DraftColoringFilter,
    DraftMarkingFilter,
    DraftStrikingFeatureFilter,
    GenderFilter,
    GlimpseTagFilter,
    PathFilter,
    PronounsFilter,
    SpeciesFilter,
    TraditionFilter,
)
from world.character_creation.holds import draft_for_account, held_against, record_activity
from world.character_creation.magic_training import reconcile_magic_training, taught_styles
from world.character_creation.models import (
    Beginnings,
    BeginningTradition,
    CGPointBudget,
    CharacterDraft,
    DistinctionOffer,
    DraftApplication,
    DraftColoring,
    DraftMarking,
    DraftStrikingFeature,
    OriginTemplate,
    OriginTemplateSlot,
    StartingArea,
    TraditionStateLine,
)
from world.character_creation.offers import (
    beats_for,
    clear_life,
    drop_unavailable_form_picks,
    drop_unoffered_striking_features,
    glimpse_cards,
    glimpse_effect_lines,
    load_default_life,
    offers_by_choice,
    offers_for,
    reconcile_offer_picks,
    terms_for,
)
from world.character_creation.permissions import DraftNotUnderReview
from world.character_creation.serializers import (
    BeatPoolEntrySerializer,
    BeginningsSerializer,
    CGCombatStyleOptionSerializer,
    CGExplanationsSerializer,
    CGGiftOptionSerializer,
    CGGlimpseTagSerializer,
    CGOriginTemplateSerializer,
    CGPointBudgetSerializer,
    CGTechniqueOptionSerializer,
    CGTechniquePersonalizationOptionsSerializer,
    CGVacancySerializer,
    CharacterDraftCreateSerializer,
    CharacterDraftSerializer,
    ClaimableTitleSerializer,
    DraftApplicationCommentSerializer,
    DraftApplicationDetailSerializer,
    DraftApplicationSerializer,
    DraftColoringSerializer,
    DraftMarkingSerializer,
    DraftStrikingFeatureSerializer,
    GenderSerializer,
    HouseClaimStatusSerializer,
    HouseClaimSubmitSerializer,
    OffersResponseSerializer,
    PathSerializer,
    PerspectiveEntrySerializer,
    PronounsSerializer,
    SpeciesSerializer,
    StartingAreaSerializer,
    TraditionSerializer,
    WaitingSheetSerializer,
    favored_affinity_names_by_tradition,
    favored_gift_names_by_tradition,
    schooling_rows,
    taught_skill_names_by_tradition,
)
from world.character_creation.services import (
    CharacterCreationError,
    DraftIncompleteError,
    HouseClaimPendingError,
    HouseNotBuiltError,
    add_application_comment,
    approve_application,
    can_create_character,
    claim_application,
    deny_application,
    finalize_character,
    get_accessible_starting_areas,
    request_revisions,
    require_draft_complete,
    restart_draft,
    resubmit_draft,
    submit_draft_for_review,
    unsubmit_draft,
    withdraw_draft,
)
from world.character_creation.staff_edit import (
    DraftStaffEditSerializer,
    can_staff_edit_draft,
    draft_staff_edit_fields,
    staff_edit_draft,
)
from world.character_sheets.models import Gender, Pronouns
from world.classes.models import Path, PathAspect, PathStage
from world.codex.models import (
    BeginningsCodexGrant,
    CodexEntry,
    PathCodexGrant,
    TraditionCodexGrant,
)
from world.codex.services import readable_texts
from world.codex.views import CodexLinksMixin
from world.covenants.models import CombatStyle, CombatStyleGear
from world.forms.constants import (
    COLOR_DESCRIBE_HINT_DEFAULT,
    COLOR_DESCRIBE_HINTS,
    COLOR_DESCRIPTION_MAX_LENGTH,
    COLOR_PATTERNS_BY_TRAIT,
    EYE_TRAIT_NAMES,
)
from world.forms.models import FormTrait, FormTraitOption, SpeciesFormTrait
from world.forms.services.coloring import offered_patterns
from world.magic.exceptions import GiftResonanceUnresolvable
from world.magic.models import (
    Gift,
    GlimpseTag,
    Technique,
    Tradition,
    TraditionGiftGrant,
)
from world.magic.services.cg_catalog import (
    cg_gift_offerings,
    get_gift_options,
    get_species_technique_options,
    get_technique_options,
)
from world.magic.services.tradition_teaching import traditions_offered_in_creation
from world.magic.types.cg_catalog import TechniqueOptions
from world.roster.models import FamilyKind
from world.societies.models import Vacancy
from world.species.models import Language, Species, SpeciesStatBonus
from world.stories.pagination import StandardResultsSetPagination

_NO_APPLICATION_DETAIL = "No application found."

logger = logging.getLogger(__name__)


def _with_patron_rows(context: dict[str, Any]) -> dict[str, Any]:
    """Add the gods each patron question offers to a serializer context (#5110): one
    query for the response, read by ``HouseCharterQuestionSerializer.get_options`` so a
    patron question on a realm's templates costs nothing per title or per template."""
    from world.societies.houses.creator import (  # noqa: PLC0415
        PATRON_ROWS_BY_TRADITION,
        patron_rows_by_tradition,
    )

    context[PATRON_ROWS_BY_TRADITION] = patron_rows_by_tradition()
    return context


def _claimable_kind_ids_by_template(templates: list[OriginTemplate]) -> dict[int, list[int]]:
    """One flat query for every ``claimable_kinds`` row across ``templates``.

    Grouped by ``OriginTemplate`` id in Python, mirroring the two-flat-queries
    pattern already used for slot choices (``validators.py:_get_prompt_errors``,
    ``CGOriginTemplateSerializer.get_slots``). Bounded to exactly one query
    regardless of how many templates are being listed - see
    ``CGOriginTemplateViewSet.list()``.
    """
    grouping: dict[int, list[int]] = defaultdict(list)
    if not templates:
        return grouping
    rows = FamilyKind.objects.filter(
        claimable_in_templates__in=[t.pk for t in templates]
    ).values_list("claimable_in_templates", "id")
    for template_id, kind_id in rows:
        grouping[template_id].append(kind_id)
    return grouping


class StartingAreaViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for listing starting areas."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    # Schema-introspection sentinel (drf-spectacular): with only a dynamic
    # get_queryset, the id path-param type is inferred differently per
    # environment (string locally vs integer in CI), so api-types-drift
    # flapped. Runtime always uses get_queryset below.
    queryset = StartingArea.objects.none()

    serializer_class = StartingAreaSerializer
    # Public shop-window read (#3305): landing page realm/Beginnings pitches.
    # Anonymous-safe by construction: get_queryset gates content (staff-only
    # areas, inactive rows), not this permission.
    permission_classes = [AllowAny]

    def get_queryset(self) -> QuerySet:
        """Return areas filtered by access level."""
        return get_accessible_starting_areas(self.request.user).select_related("realm")

    def get_serializer_context(self) -> dict[str, Any]:
        """Add the species each area's active Beginnings allow (#6210), in one query.

        Each comes with the names of the Beginnings that allow it. A subspecies counts as
        its parent: Khati stands for every kind of Khati.
        """
        context = super().get_serializer_context()
        rows = (
            Beginnings.objects.filter(is_active=True, allowed_species__isnull=False)
            .annotate(
                species_name=Coalesce("allowed_species__parent__name", "allowed_species__name")
            )
            .order_by("species_name", "sort_order", "name")
            .values_list("starting_area_id", "species_name", "name")
        )
        # Dicts, not lists: two kinds of Khati on one Beginning name it once.
        species_by_area: defaultdict[int, dict[str, dict[str, None]]] = defaultdict(dict)
        for area_id, species_name, beginning in rows:
            species_by_area[area_id].setdefault(species_name, {})[beginning] = None
        context["species_by_area"] = {
            area_id: [
                {"name": name, "beginnings": list(beginnings)}
                for name, beginnings in by_species.items()
            ]
            for area_id, by_species in species_by_area.items()
        }
        return context


class BeginningsViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for listing Beginnings options.

    Filter by starting_area to get options available for a specific starting area.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = BeginningsSerializer
    # Public shop-window read (#3305): landing page realm/Beginnings pitches.
    # Anonymous-safe by construction: get_queryset gates content (staff-only
    # areas, inactive rows), not this permission.
    permission_classes = [AllowAny]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["starting_area"]

    def get_serializer_context(self) -> dict[str, Any]:
        """Add the ids of the Beginnings a character can be finished in (#5197).

        One has an active route, for the Lineage stage, and allows a species. The serializer
        marks the others ``not_yet_implemented``. One query for the whole list.
        """
        context = super().get_serializer_context()
        context["finishable_beginning_ids"] = frozenset(
            OriginTemplate.objects.filter(
                is_active=True, beginning__allowed_species__isnull=False
            ).values_list("beginning_id", flat=True)
        )
        return context

    def get_queryset(self) -> QuerySet[Beginnings]:
        """Return every active Beginnings, with the list read's prefetches."""
        return (
            Beginnings.objects.filter(is_active=True)
            .select_related("starting_area")
            .prefetch_related(
                Prefetch(
                    "allowed_species",
                    queryset=Species.objects.all(),
                    to_attr="cached_allowed_species",
                ),
                Prefetch(
                    "starting_languages",
                    queryset=Language.objects.all(),
                    to_attr="cached_starting_languages",
                ),
                Prefetch(
                    "codex_grants",
                    queryset=BeginningsCodexGrant.objects.all(),
                    to_attr="cached_codex_grants",
                ),
            )
        )

    @extend_schema(responses=PerspectiveEntrySerializer(many=True))
    @action(
        detail=True,
        methods=[HTTPMethod.GET],
        # Keep this sub-action authenticated even though list/retrieve are now
        # public (#3305): pins the existing behavior in test_perspective_endpoints.py
        # (test_anonymous_gets_401_or_403) rather than widening it as a side effect
        # of the class-level AllowAny change.
        permission_classes=[IsAuthenticated],
    )
    def perspectives(self, request: Request, pk: int | None = None) -> Response:
        """This beginning's perspective entries.

        Knowledge-ungated within CG per ADR-0224; still requires an
        authenticated account (see #3305 review).
        """
        beginnings = self.get_object()
        entries = [
            grant.entry
            for grant in BeginningsCodexGrant.objects.filter(
                beginnings=beginnings, is_perspective=True
            )
            .select_related("entry__subject")
            .order_by("entry__subject__name", "entry__display_order")
        ]
        return _perspectives_response(request, entries)


class SpeciesViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for listing species.

    Returns all species with their parent hierarchy.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = Species.objects.select_related("parent", "codex_entry").prefetch_related(
        Prefetch(
            "stat_bonuses",
            queryset=SpeciesStatBonus.objects.all(),
            to_attr="cached_stat_bonuses",
        ),
    )
    serializer_class = SpeciesSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = SpeciesFilter


class GenderViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for listing gender options."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    # Only the rows offered in CG (#4022); NPC-only rows stay in the admin.
    queryset = Gender.objects.filter(is_cg_selectable=True)
    serializer_class = GenderSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = GenderFilter


class PronounsViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for listing pronoun sets."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    queryset = Pronouns.objects.all()
    serializer_class = PronounsSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PronounsFilter


class CGPointBudgetViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for CG point budget configuration.

    Returns the active budget configuration for character creation.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CGPointBudgetSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self) -> QuerySet[CGPointBudget]:
        """Return only active budgets."""
        return CGPointBudget.objects.filter(is_active=True)


class PathViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for listing paths available in CG.

    Only returns active Prospect-stage paths.
    Uses Prefetch with to_attr to avoid SharedMemoryModel cache pollution.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = PathSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PathFilter

    def get_queryset(self) -> QuerySet[Path]:
        """Return only active Prospect paths for CG."""
        # Use Prefetch with to_attr targeting the cached_property to avoid
        # polluting SharedMemoryModel's .all() cache. Single cache to invalidate.
        path_aspects_prefetch = Prefetch(
            "path_aspects",
            queryset=PathAspect.objects.select_related("aspect"),
            to_attr="cached_path_aspects",
        )
        codex_grants_prefetch = Prefetch(
            "codex_grants",
            queryset=PathCodexGrant.objects.all(),
            to_attr="cached_codex_grants",
        )
        # The card names the stats and the skill a magic check on the Path rolls (#5394).
        # The skill rides the style join. The stats are read from ``Path.cached_stats``
        # with no prefetch here: a Path is identity-mapped, so each Path's list is
        # queried once per process (until staff save the Path) and costs nothing after.
        return (
            Path.objects.filter(stage=PathStage.PROSPECT, is_active=True)
            .select_related("style__skill")
            .prefetch_related(path_aspects_prefetch, codex_grants_prefetch)
            .order_by("sort_order", "name")
        )

    def get_serializer_context(self) -> dict[str, Any]:
        """Add the ids of the Paths with no gift behind them yet (#5197).

        A Path is unfinished when no Tradition offers a new character a gift on it: the
        Traditions of the Beginning named by ``?beginning_id=``, or every active Tradition
        when none is named. One read of the catalog for the whole list.
        """
        context = super().get_serializer_context()
        offerings = cg_gift_offerings()
        beginning = _beginning_from_query(self)
        tradition_ids = (
            [row.tradition_id for row in beginning.cached_beginning_traditions]
            if beginning is not None
            else offerings.tradition_ids
        )
        context["unfinished_path_ids"] = frozenset(
            path_id
            for path_id, _name in offerings.paths
            if not offerings.path_offers_under(path_id, tradition_ids)
        )
        return context


def _view_request(view: viewsets.GenericViewSet) -> Request | None:
    """Return ``view.request``, or None during drf-spectacular schema generation.

    Shared by every CG ViewSet below that resolves its queryset from a query
    param — a single suppression site instead of one per call site.
    """
    return getattr(view, "request", None)  # noqa: GETATTR_LITERAL


def _query_int(view: viewsets.GenericViewSet, name: str) -> int | None:
    """An integer query param of the view's request, or None when absent or not a number."""
    request = _view_request(view)
    raw = (
        request.query_params.get(name)  # noqa: USE_FILTERSET
        if request is not None
        else None
    )
    if not raw:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _perspectives_response(request: Request, entries: list[CodexEntry]) -> Response:
    """Each entry in full, but a link to an entry this player cannot open hides its name (#5700)."""
    account = cast("AccountDB", request.user)
    summaries_then_lore = [(entry.summary, entry.subject) for entry in entries]
    summaries_then_lore += [(entry.lore_content, entry.subject) for entry in entries]
    texts = readable_texts(
        summaries_then_lore, account.get_available_roster_entries(), is_staff=account.is_staff
    )
    pairs = zip(texts[: len(entries)], texts[len(entries) :], strict=True)
    texts_by_entry = {entry.pk: pair for entry, pair in zip(entries, pairs, strict=True)}
    serializer = PerspectiveEntrySerializer(
        entries, many=True, context={"texts_by_entry": texts_by_entry}
    )
    return Response(serializer.data)


def _beginning_from_query(view: viewsets.GenericViewSet) -> Beginnings | None:
    """The Beginnings named by ``?beginning_id=``, through the identity map.

    After first load per process, ``Beginnings.objects.get(pk=N)`` is a cache hit (zero
    queries). The Beginning then owns its per-Beginning cached state, most importantly
    ``cached_beginning_traditions``, so nothing is cached on a viewset. ``query_params``
    gives the id as a string and Evennia's identity map keys instances by int pk, so the
    id is cast first.
    """
    beginning_id = _query_int(view, "beginning_id")
    if beginning_id is None:
        return None
    try:
        return Beginnings.objects.get(pk=beginning_id)
    except Beginnings.DoesNotExist:
        return None


class TraditionViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """
    Lists traditions available for a beginning during CG.

    Query params:
        beginning_id: Filter by beginning (required)
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = TraditionSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = TraditionFilter

    def _get_beginning(self) -> Beginnings | None:
        """Resolve the request's Beginnings (see ``_beginning_from_query``)."""
        return _beginning_from_query(self)

    def get_queryset(self) -> QuerySet[Tradition]:
        beginning = self._get_beginning()
        if beginning is None:
            return Tradition.objects.none()

        # ``cached_beginning_traditions`` lives on the SharedMemoryModel-cached
        # Beginning instance. The same data is returned to every caller asking
        # about this Beginning, so the SharedMemoryModel cache is the right
        # location: populated once per Beginning per process, then free.
        bts = beginning.cached_beginning_traditions
        ordered_ids = [bt.tradition_id for bt in bts]
        if not ordered_ids:
            return Tradition.objects.none()

        # Tradition rows are already loaded as ``bt.tradition`` via
        # select_related on the cached BT list. We return a real queryset
        # (so DRF pagination/filtering keeps working), but identity map
        # makes the underlying instances free — only the row enumeration
        # touches the DB.
        order_case = Case(
            *[When(id=tid, then=Value(idx)) for idx, tid in enumerate(ordered_ids)],
            default=Value(len(ordered_ids)),
            output_field=IntegerField(),
        )
        return (
            traditions_offered_in_creation()
            .filter(id__in=ordered_ids)
            .annotate(_bt_order=order_case)
            .order_by("_bt_order", "name")
        )

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        beginning = self._get_beginning()
        context["beginning_id"] = beginning.pk if beginning is not None else None
        # Build the per-Tradition BT lookup from the Beginning's cached list.
        # No new queries — the BT rows are already in memory via the cached_property.
        context["beginning_traditions_by_tradition"] = (
            {bt.tradition_id: bt for bt in beginning.cached_beginning_traditions}
            if beginning is not None
            else {}
        )
        # The three standard state lines and the standard schooling stances are
        # shared by every tradition row in this response (#3675), one query each,
        # not one per row.
        context["state_lines"] = {
            sl.state: sl for sl in TraditionStateLine.objects.select_related("carries")
        }
        context["schooling"] = schooling_rows()
        # What each Tradition teaches well (#4659): one query each for the whole list.
        tradition_ids = (
            [bt.tradition_id for bt in beginning.cached_beginning_traditions]
            if beginning is not None
            else []
        )
        context["favored_gift_names"] = favored_gift_names_by_tradition(tradition_ids)
        context["favored_affinity_names"] = favored_affinity_names_by_tradition(tradition_ids)
        context["taught_skill_names"] = taught_skill_names_by_tradition(tradition_ids)
        # Which of these Traditions has no gift behind it yet (#5197): on the Path the
        # caller names with ``?path_id=``, or on any Path when none is named.
        offerings = cg_gift_offerings()
        path_id = _query_int(self, "path_id")
        context["unfinished_tradition_ids"] = frozenset(
            tradition_id
            for tradition_id in tradition_ids
            if not (
                offerings.offers(tradition_id, path_id)
                if path_id is not None
                else offerings.tradition_offers_on_some_path(tradition_id)
            )
        )
        return context

    @extend_schema(responses=PerspectiveEntrySerializer(many=True))
    @action(detail=True, methods=[HTTPMethod.GET])
    def perspectives(self, request: Request, pk: str | None = None) -> Response:
        """This tradition's perspective entries.

        Knowledge-ungated within CG per ADR-0224; still requires an
        authenticated account (see #3305 review). Resolved directly:
        get_queryset is beginning_id-scoped and would 404 every detail route.
        """
        try:
            tradition = Tradition.objects.get(pk=pk, is_active=True)
        except (Tradition.DoesNotExist, ValueError):
            raise Http404 from None
        entries = [
            grant.entry
            for grant in TraditionCodexGrant.objects.filter(
                tradition=tradition, is_perspective=True
            )
            .select_related("entry__subject")
            .order_by("entry__subject__name", "entry__display_order")
        ]
        return _perspectives_response(request, entries)


class CGGiftOptionViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """
    List gifts pickable for a draft's chosen tradition + path during CG (#2426).

    Query params:
        draft_id: The caller's CharacterDraft (required — empty list without it).

    Empty list until the draft has both a selected tradition and a selected path.
    Delegates availability resolution to ``world.magic.services.cg_catalog
    .get_gift_options`` — a gift with zero combined (path pool ∪ tradition
    grant) techniques for this path is excluded.
    """

    serializer_class = CGGiftOptionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Small lookup table.
    filter_backends = [DjangoFilterBackend]
    filterset_class = CGGiftOptionFilter

    def filter_queryset(self, queryset: QuerySet[Gift]) -> QuerySet[Gift]:
        """Skip ``CGGiftOptionFilter``'s form validation — it exists only for OpenAPI
        schema/discoverability (see its docstring); real ``draft_id`` resolution
        (including malformed-value handling) already happened in ``get_queryset()``
        via ``_get_draft()``. Without this override, ``NumberFilter`` form validation
        would 400 a non-numeric ``draft_id`` instead of treating it as absent like
        every other malformed/missing param on this endpoint.
        """
        return queryset

    def _get_draft(self) -> CharacterDraft | None:
        """Resolve the request's own CharacterDraft from ``?draft_id=``."""
        request = _view_request(self)
        if request is None:
            return None
        raw = request.query_params.get("draft_id")  # noqa: USE_FILTERSET
        if not raw:
            return None
        try:
            draft_id = int(raw)
        except (TypeError, ValueError):
            return None
        return get_object_or_404(CharacterDraft, pk=draft_id, account=request.user)

    def get_queryset(self) -> QuerySet[Gift]:
        """Return gifts pickable under the draft's tradition, available to its path."""
        draft = self._get_draft()
        if draft is None:
            return Gift.objects.none()
        if draft.selected_tradition_id is None or draft.selected_path_id is None:
            return Gift.objects.none()

        gift_ids = [
            gift.id for gift in get_gift_options(draft.selected_tradition, draft.selected_path)
        ]
        return Gift.objects.filter(id__in=gift_ids).select_related("codex_entry").order_by("name")

    def get_serializer_context(self) -> dict[str, Any]:
        """Pass the Gift ids the draft's Tradition favors, for each row's ``favored`` (#4659).

        Resolves the draft again rather than holding it on the view (ADR-0260).
        """
        context = super().get_serializer_context()
        draft = self._get_draft()
        context["favored_gift_ids"] = (
            frozenset(
                TraditionGiftGrant.objects.filter(
                    tradition_id=draft.selected_tradition_id
                ).values_list("gift_id", flat=True)
            )
            if draft is not None and draft.selected_tradition_id is not None
            else frozenset()
        )
        return context


class CGCombatStyleOptionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    List the combat styles a draft's chosen Tradition teaches during CG (#4921).

    Query params:
        draft_id: The caller's CharacterDraft (required; empty list without it).

    Empty list until the draft has a selected Tradition, and for a Tradition that
    teaches no style (the Gift stage then skips its style step). Each row says how the
    style attacks and defends; nothing about vows (character creation never mentions
    covenant vows).
    """

    serializer_class = CGCombatStyleOptionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # A Tradition teaches a handful of styles.
    filter_backends = [DjangoFilterBackend]
    filterset_class = CGCombatStyleOptionFilter

    def filter_queryset(self, queryset: QuerySet[CombatStyle]) -> QuerySet[CombatStyle]:
        """Skip the filterset's form validation, as ``CGGiftOptionViewSet`` does."""
        return queryset

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """The styles, each with its gear kinds read in one query for the whole list."""
        styles = list(self.get_queryset())
        gear_by_style: dict[int, list[str]] = defaultdict(list)
        for style_id, kind in CombatStyleGear.objects.filter(style__in=styles).values_list(
            "style_id", "gear_archetype"
        ):
            gear_by_style[style_id].append(kind)
        context = {**self.get_serializer_context(), "gear_by_style": gear_by_style}
        return Response(self.get_serializer_class()(styles, many=True, context=context).data)

    def get_queryset(self) -> QuerySet[CombatStyle]:
        """The draft's Tradition's styles, with their hit stat."""
        request = _view_request(self)
        if request is None:
            return CombatStyle.objects.none()
        raw = request.query_params.get("draft_id")  # noqa: USE_FILTERSET
        try:
            draft_id = int(raw) if raw else None
        except (TypeError, ValueError):
            draft_id = None
        if draft_id is None:
            return CombatStyle.objects.none()
        draft = get_object_or_404(CharacterDraft, pk=draft_id, account=request.user)
        return taught_styles(draft).select_related("hit_stat")


class CGTechniqueOptionViewSet(CodexLinksMixin, viewsets.ReadOnlyModelViewSet):
    """
    List technique options (pool U tradition grant) for a draft's (path, gift, tradition)
    pick during CG (#2426).

    Query params:
        draft_id: The caller's CharacterDraft (required).
        gift_id: The Gift being picked techniques for (required).

    Empty list until both params resolve to a draft with tradition + path selected.
    Delegates to ``world.magic.services.cg_catalog.get_technique_options``; each
    returned row's ``is_tradition_technique`` reflects membership in the tradition's curated
    special technique set (as opposed to the path's starter pool).
    """

    serializer_class = CGTechniqueOptionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Small lookup table.
    filter_backends = [DjangoFilterBackend]
    filterset_class = CGTechniqueOptionFilter

    def filter_queryset(self, queryset: QuerySet[Technique]) -> QuerySet[Technique]:
        """Skip ``CGTechniqueOptionFilter``'s form validation — it exists only for
        OpenAPI schema/discoverability (see its docstring); real ``draft_id``/``gift_id``
        resolution (including malformed-value handling) already happened in
        ``get_queryset()`` via ``_resolve_options()``. Without this override,
        ``NumberFilter`` form validation would 400 a non-numeric id instead of treating
        it as absent like every other malformed/missing param on this endpoint.
        """
        return queryset

    def _resolve_options(self) -> TechniqueOptions | None:
        """Resolve pool/tradition techniques for ``?draft_id=&gift_id=``.

        Recomputed by each caller rather than cached on the ViewSet: state does not
        live on views (ADR-0260). ``get_queryset()`` and ``get_serializer_context()``
        therefore resolve once each per request, which costs one extra pass over a
        small authored catalog on the one request that opens the technique picker.
        """
        request = _view_request(self)
        raw_draft_id = None
        raw_gift_id = None
        if request is not None:
            raw_draft_id = request.query_params.get("draft_id")  # noqa: USE_FILTERSET
            raw_gift_id = request.query_params.get("gift_id")  # noqa: USE_FILTERSET
        options: TechniqueOptions | None = None
        if raw_draft_id and raw_gift_id:
            try:
                draft_id = int(raw_draft_id)
                gift_id = int(raw_gift_id)
            except (TypeError, ValueError):
                draft_id = None
                gift_id = None
            if draft_id is not None and gift_id is not None:
                draft = get_object_or_404(CharacterDraft, pk=draft_id, account=request.user)
                if draft.selected_tradition_id is not None and draft.selected_path_id is not None:
                    gift = get_object_or_404(Gift, pk=gift_id)
                    base_options = get_technique_options(
                        draft.selected_path,
                        gift,
                        draft.selected_tradition,
                        exclude_gated=True,
                    )
                    options = TechniqueOptions(
                        pool=base_options.pool,
                        tradition=base_options.tradition,
                        species=get_species_technique_options(
                            draft.selected_species, draft.layered_base_species
                        ),
                    )

        return options

    def get_queryset(self) -> QuerySet[Technique]:
        """Return the pool U tradition techniques for the resolved (path, gift, tradition)."""
        options = self._resolve_options()
        if options is None:
            return Technique.objects.none()

        technique_ids = {t.id for t in [*options.pool, *options.tradition, *options.species]}
        return Technique.objects.filter(id__in=technique_ids).select_related("effect_type")

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        options = self._resolve_options()
        context["tradition_technique_ids"] = (
            {t.id for t in options.tradition} if options is not None else set()
        )
        context["species_technique_ids"] = (
            {t.id for t in options.species} if options is not None else set()
        )
        return context


class CGGlimpseTagViewSet(viewsets.ReadOnlyModelViewSet):
    """
    List active glimpse tags for the CG guided glimpse flow (#2427).

    Global authored catalog — not draft-dependent, so it also serves the
    post-CG "finish your glimpse later" surface on the character sheet.
    """

    serializer_class = CGGlimpseTagSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # Small lookup table.
    filter_backends = [DjangoFilterBackend]
    filterset_class = GlimpseTagFilter

    def get_queryset(self) -> QuerySet[GlimpseTag]:
        """One batched offers query for the whole page, not one per row (ADR-0298).

        ``GlimpseTag.offers`` is a ``PrunedCachedProperty`` (ADR-0298): a ``Prefetch``
        targeting it by ``to_attr`` is sanctioned because write-side invalidation is
        wired explicitly (``DistinctionOffer.related_cache_fields``), unlike the bare
        wrapper this endpoint used until #3816 (``GlimpseTagOffersHandler.prime()``).
        No custom ``list()`` override is needed - the default pagination-free list
        already serializes this queryset directly.
        """
        return GlimpseTag.objects.filter(is_active=True).prefetch_related(
            Prefetch(
                "distinction_offers",
                queryset=DistinctionOffer.objects.filter(is_active=True)
                .select_related("distinction")
                .order_by("sort_order", "id"),
                to_attr="offers",
            )
        )

    def get_serializer_context(self) -> dict:
        """The cards' mechanics lines, read once for the response (#5292)."""
        context = super().get_serializer_context()
        context["glimpse_effect_lines"] = glimpse_effect_lines()
        return context


class CGOriginTemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """List active origin-story templates for the CG guided flow (#2478, #3617).

    Filter by ``beginning`` to get templates available for a specific beginning.
    """

    pagination_class = None  # ADR-0138: opt out of default paginator
    serializer_class = CGOriginTemplateSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["beginning"]

    def get_queryset(self) -> QuerySet[OriginTemplate]:
        """Return active templates with prefetched slots, ordered.

        ``claimable_kinds`` and slot choices are both resolved by ``list()``/the
        serializer via a flat query grouped in Python, never a per-instance
        ``.claimable_kinds.all()`` call in a loop and never a *new* prefetch here
        (ADR-0263). Verified empirically (2026-09, this review round): a bare,
        no-``to_attr`` ``prefetch_related("claimable_kinds")`` also goes stale
        across two GET-only requests against this identity-mapped model when no
        intervening ORM-level M2M write happens on the same cached instance -
        the same staleness class ADR-0263 documents for ``to_attr``, just via
        ``instance._prefetched_objects_cache`` instead of a bare attribute name.

        ``OriginTemplate.questions`` is a ``PrunedCachedProperty`` (ADR-0298): a
        ``Prefetch`` targeting it by ``to_attr`` is sanctioned because write-side
        invalidation is wired explicitly (``OriginTemplateSlot.related_cache_fields``),
        unlike the bare attribute this view used to reach past it with (a
        ``to_attr``-targeting ``Prefetch`` naming ``"cached_slots"``, which shipped a
        production bug: a plain attribute is not a data descriptor, so Django
        skipped a prefetch that already had one and the identity map handed the
        same instance to the next request, serving a first GET's questions -
        including ones deleted in between, with ``"id": null`` - to a second one,
        #3673, ADR-0263) and the bare wrapper this endpoint used until #3816
        (``UpbringingQuestionsHandler.prime()``).
        """
        return (
            OriginTemplate.objects.filter(is_active=True)
            .prefetch_related(
                # PREFETCH_STRING (see roster/services/kinship.py:913): plain-string
                # prefetch, no ``to_attr`` - the nested serializer reads
                # ``obj.family_templates.all()`` straight off the prefetch cache.
                "family_templates__charter_questions__options",  # noqa: PREFETCH_STRING
                "family_templates__features",  # noqa: PREFETCH_STRING
                "family_templates__kind",  # noqa: PREFETCH_STRING
                "family_templates__served_house_choices",  # noqa: PREFETCH_STRING
                # The definer's template option (#3983) also renders what the
                # seat produces and its succession law; one query each, not per row.
                "family_templates__holdings",  # noqa: PREFETCH_STRING
                "family_templates__default_succession_law",  # noqa: PREFETCH_STRING
                Prefetch(
                    "slots",
                    queryset=OriginTemplateSlot.objects.order_by("sort_order", "id"),
                    to_attr="questions",
                ),
            )
            .order_by("sort_order", "name")
        )

    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Serialize with one batched ``claimable_kind_ids`` + offers query, not one per row.

        Mirrors ``ListModelMixin.list()`` (this ViewSet opts out of pagination,
        so there is no ``page`` branch to preserve) but materializes the
        queryset once and passes a template-id -> kind-id grouping and a
        choice-id -> offers grouping into the serializer context (no per-request
        memo on ``self`` - ADR-0260; each grouping is a plain argument, not state
        stashed on the view or serializer instance).
        """
        templates = list(self.filter_queryset(self.get_queryset()))
        context = _with_patron_rows(
            {
                **self.get_serializer_context(),
                "claimable_kind_ids_by_template": _claimable_kind_ids_by_template(templates),
                "offers_by_choice": offers_by_choice(templates),
            }
        )
        serializer = self.get_serializer_class()(templates, many=True, context=context)
        return Response(serializer.data)


class CGVacancyViewSet(viewsets.ReadOnlyModelViewSet):
    """Openings the draft may take, priced for it (#3648). ``?draft=`` is required."""

    serializer_class = CGVacancySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None  # ADR-0138: opt out of default paginator
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["organization"]

    def get_queryset(self) -> QuerySet[Vacancy]:
        from world.societies.vacancy_services import reachable_vacancies  # noqa: PLC0415

        draft_id = self.request.query_params.get("draft")  # noqa: USE_FILTERSET
        if not draft_id:
            return Vacancy.objects.none()
        drafts = CharacterDraft.objects.filter(pk=draft_id)
        if not self.request.user.is_staff:
            drafts = drafts.filter(account=self.request.user)
        draft = drafts.first()
        if draft is None:
            return Vacancy.objects.none()
        return reachable_vacancies(draft)


class CanCreateCharacterView(APIView):
    """Check if current user can create a new character."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Return whether user can create and reason if not."""
        can_create, reason = can_create_character(request.user)
        return Response({"can_create": can_create, "reason": reason})


class CGExplanationsView(APIView):
    """Return all CG explanatory text as a flat JSON object."""

    permission_classes = [permissions.AllowAny]

    def get(self, request: Request) -> Response:
        """Return all CG explanation rows as {key: text, ...}."""
        return Response(CGExplanationsSerializer.to_dict())


class DraftMarkingViewSet(viewsets.ModelViewSet):
    """CRUD for the requester's own CG draft markings (#2985).

    Rows are scoped to the requesting account's draft; ``draft`` is never
    client-supplied — creation binds to the account's sole draft, mirroring
    the one-draft-per-account invariant of ``CharacterDraftViewSet``.
    """

    pagination_class = None  # CG stage data — small bounded list (ADR-0138 pattern)
    serializer_class = DraftMarkingSerializer
    permission_classes = [IsAuthenticated, DraftNotUnderReview]
    filter_backends = [DjangoFilterBackend]
    filterset_class = DraftMarkingFilter

    def get_queryset(self) -> QuerySet[DraftMarking]:
        """Return only markings on the current user's draft."""
        return DraftMarking.objects.filter(draft__account=self.request.user)

    def perform_create(self, serializer: BaseSerializer[Any]) -> None:
        """Bind the new marking to the requester's draft."""
        draft = CharacterDraft.objects.filter(account=self.request.user).first()
        if draft is None:
            raise ValidationError({"detail": "You have no character draft in progress."})
        serializer.save(draft=draft)


class DraftStrikingFeatureViewSet(viewsets.ModelViewSet):
    """CRUD for the requester's own draft's striking features (#5283).

    A row is a quality (Alluring, Menacing, Majestic) on one feature: a form trait or
    one of the draft's markings. Rows are scoped to the requesting account's draft and
    ``draft`` is never client-supplied, as with ``DraftMarkingViewSet``. A change of
    feature or quality is one PATCH. The description is not written here: a trait's is
    saved through the draft and a marking's through the marking.
    """

    pagination_class = None  # CG stage data: a small bounded list (ADR-0138 pattern)
    serializer_class = DraftStrikingFeatureSerializer
    permission_classes = [IsAuthenticated, DraftNotUnderReview]
    filter_backends = [DjangoFilterBackend]
    filterset_class = DraftStrikingFeatureFilter

    def get_queryset(self) -> QuerySet[DraftStrikingFeature]:
        """Return only the rows on the current user's draft."""
        return DraftStrikingFeature.objects.filter(draft__account=self.request.user).select_related(
            "trait", "marking"
        )

    def get_serializer_context(self) -> dict[str, Any]:
        """Hand the serializer the requester's draft, which every write is checked against."""
        context = super().get_serializer_context()
        context["draft"] = CharacterDraft.objects.filter(account=self.request.user).first()
        return context

    def perform_create(self, serializer: BaseSerializer[Any]) -> None:
        """Bind the new row to the requester's draft."""
        serializer.save(draft=serializer.context["draft"])

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Refuse a row when the account has no draft, before the serializer reads one."""
        if not CharacterDraft.objects.filter(account=request.user).exists():
            raise ValidationError({"detail": "You have no character draft in progress."})
        return super().create(request, *args, **kwargs)


class DraftColoringViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """The requester's own draft's customized colors (#5611).

    A row is one color feature's exact shade, pattern and second color. A POST names the
    feature and sends its whole coloring, and replaces what the feature held; there is
    no PATCH and no delete, because a feature whose pick is cleared loses its row when
    the draft is saved. Rows are scoped to the requesting account's draft and ``draft``
    is never client-supplied, as with ``DraftStrikingFeatureViewSet``.
    """

    pagination_class = None  # CG stage data: a small bounded list (ADR-0138 pattern)
    serializer_class = DraftColoringSerializer
    permission_classes = [IsAuthenticated, DraftNotUnderReview]
    filter_backends = [DjangoFilterBackend]
    filterset_class = DraftColoringFilter

    def get_queryset(self) -> QuerySet[DraftColoring]:
        """Return only the rows on the current user's draft."""
        return DraftColoring.objects.filter(draft__account=self.request.user).select_related(
            "trait", "option", "second_option"
        )

    def get_serializer_context(self) -> dict[str, Any]:
        """Hand the serializer the requester's draft, which every write is checked against."""
        context = super().get_serializer_context()
        context["draft"] = CharacterDraft.objects.filter(account=self.request.user).first()
        return context

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Refuse a row when the account has no draft, before the serializer reads one."""
        if not CharacterDraft.objects.filter(account=request.user).exists():
            raise ValidationError({"detail": "You have no character draft in progress."})
        return super().create(request, *args, **kwargs)


class CharacterDraftViewSet(CodexLinksMixin, viewsets.ModelViewSet):
    """
    ViewSet for managing character drafts.

    Each user can have at most one draft. The queryset is filtered
    to only return the current user's draft.
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = CharacterDraftSerializer
    permission_classes = [IsAuthenticated]
    # The actions that edit the draft, refused while staff review it (#5034). The rest read
    # it, move its application or, for a restart (#5203), withdraw it.
    draft_edit_actions = frozenset(
        {
            "update",
            "partial_update",
            "select_tradition",
            "load_default_life",
            "clear_life",
            "house_claim",
        }
    )

    def get_permissions(self) -> list:
        """Add the review lock to the actions that edit the draft."""
        if self.action in self.draft_edit_actions:
            return [*super().get_permissions(), DraftNotUnderReview()]
        return list(super().get_permissions())

    def get_queryset(self) -> QuerySet[CharacterDraft]:
        """Return only the current user's drafts."""
        return CharacterDraft.objects.filter(account=self.request.user).select_related(
            "selected_area__realm",
        )

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        """Every request a player makes here is activity that keeps their picks held (#6162).

        Recorded before the action runs, so its response reads the draft as live. Staff read
        applications through ``DraftApplicationViewSet``, which records nothing.
        """
        super().initial(request, *args, **kwargs)
        draft = draft_for_account(request.user)
        if draft is not None:
            record_activity(draft)

    def get_serializer_class(self) -> type[Serializer]:
        """Use different serializer for create action."""
        if self.action == "create":
            return CharacterDraftCreateSerializer
        return CharacterDraftSerializer

    def get_serializer_context(self) -> dict[str, Any]:
        """Every patron question's gods, once for the response (#5110): a draft's
        Upbringing nests its Family Templates, each with its charter questions."""
        return _with_patron_rows(super().get_serializer_context())

    def perform_destroy(self, instance: CharacterDraft) -> None:
        """Restart: withdraw a live application, then delete the draft (#5203)."""
        restart_draft(instance)

    def perform_update(self, serializer: BaseSerializer[Any]) -> None:
        """Save the draft, then reconcile which offers its new state carries or drops."""
        super().perform_update(serializer)
        draft = cast("CharacterDraft", serializer.instance)
        # A player back from a week away whose pick was taken records nothing until they
        # pick again (``record_activity``); this save may be that new pick.
        record_activity(draft)
        if draft.is_under_review:
            # Only a turn of the page reaches here (``DraftNotUnderReview``), and what
            # staff are reading does not change with it (#5773).
            return
        reconcile_offer_picks(draft)
        drop_unavailable_form_picks(draft)
        reconcile_colorings(draft)
        drop_unoffered_striking_features(draft)

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Create a new draft, checking eligibility first."""
        # Check if user already has a draft
        if CharacterDraft.objects.filter(account=request.user).exists():
            return Response(
                {"detail": "A draft already exists. Delete it first to start over."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check if user can create
        can_create, reason = can_create_character(request.user)
        if not can_create:
            return Response(
                {"detail": reason},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Use parent create, then return full draft data
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        draft = serializer.save()

        # Return full draft data using the detail serializer
        return Response(
            CharacterDraftSerializer(draft, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(responses=CGTechniquePersonalizationOptionsSerializer(many=True))
    @action(detail=True, methods=[HTTPMethod.GET], url_path="personalization-options")
    def personalization_options(self, request: Request, pk: int | None = None) -> Response:
        """The make-it-yours options for each technique this draft has chosen (#4099)."""
        from world.character_creation.resonance_weights import (  # noqa: PLC0415
            draft_lead_resonance_id,
        )
        from world.magic.models import Technique  # noqa: PLC0415
        from world.magic.services.creation_personalization import (  # noqa: PLC0415
            creation_personalization_options,
        )

        draft = self.get_object()
        ids = draft.draft_data.get("selected_technique_ids") or []
        by_id = Technique.objects.in_bulk(ids)
        techniques = [by_id[i] for i in ids if i in by_id]
        resonance_id = draft_lead_resonance_id(draft.draft_data)
        option_sets = creation_personalization_options(techniques, resonance_id=resonance_id)
        serializer = CGTechniquePersonalizationOptionsSerializer(
            option_sets, many=True, context={"resonance_id": resonance_id}
        )
        return Response(serializer.data)

    @extend_schema(responses={200: WaitingSheetSerializer})
    @action(detail=True, methods=[HTTPMethod.GET])
    def sheet(self, request: Request, pk: int | None = None) -> Response:
        """The waiting sheet (#5206): the submitted draft laid out as the in-game sheet.

        The draft's own account and staff may read it, and only while its application is
        submitted, in review, or sent back for revisions. Anyone else, and any other state,
        gets 404, so a draft's existence is not disclosed.
        """
        return self._waiting_sheet_response(request, self._waiting_draft(request, pk))

    def _waiting_draft(self, request: Request, pk: int | None) -> CharacterDraft:
        """The draft a waiting sheet shows: the caller's own, or anyone's for staff; 404
        unless its application is submitted, in review or sent back (#5206)."""
        from world.character_creation.sheet_preview import (  # noqa: PLC0415
            waiting_sheet_application,
        )

        drafts = CharacterDraft.objects.select_related(
            "selected_area__realm",
            "selected_beginnings",
            "selected_species",
            "selected_gender",
            "selected_path",
            "selected_tradition",
        )
        if not request.user.is_staff:
            drafts = drafts.filter(account=request.user)
        # DRF's lookup answers 404 for a missing or malformed id alike.
        draft = drf_get_object_or_404(drafts, pk=pk)
        if waiting_sheet_application(draft) is None:
            raise Http404
        return draft

    @staticmethod
    def _waiting_sheet_response(request: Request, draft: CharacterDraft) -> Response:
        """The waiting sheet, with the Edit switch's values for staff while in review."""
        staff_edit = (
            draft_staff_edit_fields(draft) if can_staff_edit_draft(request.user, draft) else None
        )
        return Response(WaitingSheetSerializer(draft, context={"staff_edit": staff_edit}).data)

    @extend_schema(request=DraftStaffEditSerializer, responses={200: WaitingSheetSerializer})
    @action(detail=True, methods=[HTTPMethod.PATCH], url_path="staff-edit")
    def staff_edit(self, request: Request, pk: int | None = None) -> Response:
        """Staff change the draft from its waiting sheet while they review it (#6198).

        The body uses the finished sheet's staff-edit keys, those a draft holds; the save
        passes the draft serializer's own validation. 404 for anyone but staff and for a
        draft whose application is not in review. Answers with the refreshed waiting sheet.
        """
        draft = self._waiting_draft(request, pk)
        if not can_staff_edit_draft(request.user, draft):
            raise Http404
        serializer = DraftStaffEditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        staff_edit_draft(draft, serializer.validated_data, request=request)
        return self._waiting_sheet_response(request, draft)

    @extend_schema(responses={200: WaitingSheetSerializer})
    @action(detail=True, methods=[HTTPMethod.GET])
    def review(self, request: Request, pk: int | None = None) -> Response:
        """The whole character for the Review stage (#5203), at any point in creation.

        The waiting sheet's payload (``build_waiting_sheet``), read by the draft's own
        account before it is submitted. The queryset holds only the caller's drafts, so
        anyone else gets 404.
        """
        return Response(WaitingSheetSerializer(self.get_object()).data)

    @action(detail=True, methods=[HTTPMethod.POST])
    def submit(self, request: Request, pk: int | None = None) -> Response:
        """Submit draft for staff review."""
        draft = self.get_object()
        notes = request.data.get("submission_notes", "")

        try:
            application = submit_draft_for_review(draft, submission_notes=notes)
            return Response(
                DraftApplicationSerializer(application).data,
                status=status.HTTP_201_CREATED,
            )
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=True, methods=[HTTPMethod.POST], url_path="add-to-roster")
    def add_to_roster(self, request: Request, pk: int | None = None) -> Response:
        """Add draft directly to roster (staff only)."""
        if not request.user.is_staff:
            return Response(
                {"detail": "Staff permission required."},
                status=status.HTTP_403_FORBIDDEN,
            )

        draft = self.get_object()

        try:
            character = finalize_character(
                draft,
                add_to_roster=True,
                created_by_account=cast("AccountDB", request.user),
            )
            return Response(
                {
                    "character_id": character.id,
                    "message": "Character added to roster.",
                }
            )
        except (HouseClaimPendingError, HouseNotBuiltError) as exc:
            return Response({"detail": exc.reason}, status=status.HTTP_400_BAD_REQUEST)
        except (CharacterCreationError, GiftResonanceUnresolvable):
            logger.exception("Character creation failed while adding to roster.")
            return Response(
                {"detail": "Character creation failed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        url_path="finalize-gm",
        permission_classes=[IsAuthenticated, DraftNotUnderReview],
    )
    def finalize_gm(self, request: Request, pk: int | None = None) -> Response:
        """Finalize a player-GM's character onto the Available roster for their table (#1506).

        The requesting account must own the target GM table. Creates the character + a
        Story tied to the table, and stamps the roster entry with GM_TABLE provenance — a
        viewable quality/trust signal (the GM vouches for it for their table; apping is
        never gated by it). Body: ``target_table`` (id, required), ``story_title``
        (required), optional ``story_description``, optional ``claim_as_npc`` (bool,
        #3426 — land the entry on the NPC shelf, tenure-bound to the requester, instead
        of tenure-less on Available; same JUNIOR+/cap authorization ``mint_story_npc``
        enforces).
        """
        from django.core.exceptions import ValidationError as DjangoValidationError  # noqa: PLC0415

        from world.character_creation.services import finalize_gm_character  # noqa: PLC0415
        from world.gm.models import GMTable  # noqa: PLC0415

        table_id = request.data.get("target_table")
        story_title = (request.data.get("story_title") or "").strip()
        if table_id is None or not story_title:
            return Response(
                {"detail": "Pick a table and give the story a title."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        table = GMTable.objects.filter(pk=table_id).first()
        if table is None:
            return Response(
                {"detail": "That GM table does not exist."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if table.gm.account_id != request.user.id:
            return Response(
                {"detail": "You do not own that GM table."},
                status=status.HTTP_403_FORBIDDEN,
            )

        draft = self.get_object()

        try:
            require_draft_complete(draft)
        except DraftIncompleteError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

        draft.is_gm_creation = True
        draft.target_table = table
        draft.story_title = story_title
        draft.story_description = request.data.get("story_description", "") or ""
        draft.save(
            update_fields=["is_gm_creation", "target_table", "story_title", "story_description"]
        )

        claim_as_npc = bool(request.data.get("claim_as_npc", False))

        try:
            entry, story = finalize_gm_character(draft, claim_as_npc=claim_as_npc)
        except (DjangoValidationError, GiftResonanceUnresolvable) as exc:
            if isinstance(exc, DjangoValidationError):
                detail = "; ".join(exc.messages)
            else:
                logger.exception("GM character finalize failed while resolving gift resonance.")
                detail = "Character creation failed."
            return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)
        message = (
            "Story NPC created and bound to your account."
            if claim_as_npc
            else "GM character created on the Available roster."
        )
        return Response(
            {
                "character_id": entry.character_sheet.pk,
                "roster_entry_id": entry.pk,
                "story_id": story.pk,
                "message": message,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=[HTTPMethod.GET], url_path="cg-points")
    def cg_points(self, request: Request, pk: int | None = None) -> Response:
        """
        Get detailed CG points breakdown for a draft.

        Returns:
            {
                "starting_budget": 100,
                "spent": 20,
                "remaining": 80,
                "breakdown": [
                    {"category": "heritage", "item": "Elf (Arx)", "cost": 20}
                ]
            }
        """
        draft = self.get_object()

        return Response(
            {
                "starting_budget": CGPointBudget.get_active_budget(),
                "spent": draft.calculate_cg_points_spent(),
                "remaining": draft.calculate_cg_points_remaining(),
                "breakdown": draft.calculate_cg_points_breakdown(),
                "xp_conversion_rate": CGPointBudget.get_active_conversion_rate(),
            }
        )

    @action(detail=True, methods=[HTTPMethod.POST], url_path="select-tradition")
    def select_tradition(self, request: Request, pk: int | None = None) -> Response:
        """Select (or clear) the draft's tradition; reconcile what the pick carries (#3675).

        There is no gate here: every tradition a Beginning's slate offers is
        selectable outright. What the pick carries is decided by the slate line's
        state (``BeginningTradition.state``): a ``TraditionStateLine`` row keyed
        to that state may name a drawback distinction the pick carries for free,
        applied by ``reconcile_offer_picks`` after the save. Clearing the tradition
        removes whatever it carried the same way. ``reconcile_magic_training`` then clears
        a combat style the new tradition does not teach (#4921).
        """
        draft = self.get_object()
        tradition_id = request.data.get("tradition_id")

        if tradition_id is None:
            draft.selected_tradition = None
            draft.save(update_fields=["selected_tradition"])
            reconcile_offer_picks(draft)
            reconcile_magic_training(draft)
            return Response({"status": "tradition cleared"})

        if not draft.selected_beginnings:
            raise ValidationError({"detail": "A beginning must be selected first."})

        bt = BeginningTradition.objects.filter(
            beginning=draft.selected_beginnings, tradition_id=tradition_id
        ).first()
        if bt is None:
            raise ValidationError(
                {"detail": "This tradition is not available for the selected beginning."}
            )

        tradition = get_object_or_404(Tradition, pk=tradition_id, is_active=True)
        draft.selected_tradition = tradition
        draft.save(update_fields=["selected_tradition"])
        reconcile_offer_picks(draft)
        # A style the new Tradition does not teach is cleared with its skill points (#4921).
        reconcile_magic_training(draft)

        serializer = self.get_serializer(draft)
        return Response(serializer.data)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="load-default-life")
    def load_default_life(self, request: Request, pk: int | None = None) -> Response:
        """Load the beginning's suggested life into the draft (#4865, slice 7 of #4813).

        The leaf calls it when the life first opens for a beginning the draft's
        ``life_loaded_for`` stamp does not name; the same beginning never loads again
        over a life the player has edited or cleared, and a draft with no beginning is
        left as it is. Answers with the draft.
        """
        draft = self.get_object()
        beginning_id = draft.selected_beginnings_id
        if beginning_id is not None and draft.draft_data.get(LIFE_LOADED_FOR_KEY) != beginning_id:
            load_default_life(draft)
        return Response(self.get_serializer(draft).data)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="clear-life")
    def clear_life(self, request: Request, pk: int | None = None) -> Response:
        """Start blank (#4865): drop the draft's Backgrounds picks and beat states, keep
        every other chapter's pick and the loaded stamp. Answers with the draft."""
        draft = self.get_object()
        clear_life(draft)
        return Response(self.get_serializer(draft).data)

    @extend_schema(
        parameters=[OpenApiParameter("chapter", str, required=True)],
        responses=OffersResponseSerializer,
    )
    @action(detail=True, methods=[HTTPMethod.GET])
    def offers(self, request: Request, pk: int | None = None) -> Response:
        """The distinctions this draft can pick in one chapter. A distinction the route
        closes is absent, never named (#4979)."""
        draft = self.get_object()
        raw = request.query_params.get("chapter", "")  # noqa: USE_FILTERSET
        try:
            chapter = OfferChapter(raw)
        except ValueError as exc:
            raise ValidationError({"chapter": "Unknown chapter."}) from exc
        offers = offers_for(draft, chapter)
        # The terms on the cards' mechanics lines with their definitions (#4872), read
        # once per response from the rows that own them.
        payload = {
            "offers": offers,
            "terms": terms_for(offers),
            # The Glimpse's lines arrive bundled, so its cards are not in ``offers``; the
            # Gift stage's panel lists them from here (#5292).
            "glimpse_cards": glimpse_cards(draft) if chapter == OfferChapter.GLIMPSE else [],
        }
        return Response(OffersResponseSerializer(payload).data)

    @extend_schema(responses=BeatPoolEntrySerializer(many=True))
    @action(detail=True, methods=[HTTPMethod.GET])
    def beats(self, request: Request, pk: int | None = None) -> Response:
        """The Backgrounds beat pool as this draft meets it, with its state on each (#4124)."""
        draft = self.get_object()
        return Response(BeatPoolEntrySerializer(beats_for(draft), many=True).data)

    @extend_schema(request=HouseClaimSubmitSerializer, responses=HouseClaimStatusSerializer)
    @action(detail=True, methods=[HTTPMethod.GET, HTTPMethod.POST], url_path="house-claim")
    def house_claim(self, request: Request, pk: int | None = None) -> Response:
        """GET the draft's house claim; POST to submit one (#1884 Phase D, #3983 Plan B)."""
        from world.societies.houses.creator import submit_house_claim  # noqa: PLC0415
        from world.societies.houses.models import HouseClaim  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        draft = self.get_object()
        if request.method == "GET":
            claim = HouseClaim.objects.filter(draft=draft).first()
            if claim is None:
                return Response({"detail": "No house claim."}, status=status.HTTP_404_NOT_FOUND)
            return Response(HouseClaimStatusSerializer(claim).data)

        serializer = HouseClaimSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            claim = submit_house_claim(draft=draft, **serializer.to_service_kwargs())
        except HousesServiceError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(HouseClaimStatusSerializer(claim).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=[HTTPMethod.POST])
    def unsubmit(self, request: Request, pk: int | None = None) -> Response:
        """Un-submit a draft to resume editing."""
        draft = self.get_object()
        try:
            application = draft.application
        except DraftApplication.DoesNotExist:
            return Response(
                {"detail": _NO_APPLICATION_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            unsubmit_draft(application)
            return Response({"detail": "Application un-submitted."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=True, methods=[HTTPMethod.POST])
    def resubmit(self, request: Request, pk: int | None = None) -> Response:
        """Resubmit draft after revisions."""
        draft = self.get_object()
        try:
            application = draft.application
        except DraftApplication.DoesNotExist:
            return Response(
                {"detail": _NO_APPLICATION_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        comment = request.data.get("comment", "")
        try:
            resubmit_draft(application, comment=comment)
            return Response({"detail": "Application resubmitted."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=True, methods=[HTTPMethod.POST])
    def withdraw(self, request: Request, pk: int | None = None) -> Response:
        """Withdraw the application."""
        draft = self.get_object()
        try:
            application = draft.application
        except DraftApplication.DoesNotExist:
            return Response(
                {"detail": _NO_APPLICATION_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            withdraw_draft(application)
            return Response({"detail": "Application withdrawn."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(
        detail=True,
        methods=[HTTPMethod.GET],
        url_path="application",
    )
    def get_application(self, request: Request, pk: int | None = None) -> Response:
        """Get the application for this draft with full thread."""
        draft = self.get_object()
        try:
            application = draft.application
        except DraftApplication.DoesNotExist:
            return Response(
                {"detail": _NO_APPLICATION_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = DraftApplicationDetailSerializer(application)
        return Response(serializer.data)

    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        url_path="application/comments",
    )
    def add_comment(self, request: Request, pk: int | None = None) -> Response:
        """Add a comment to the application thread."""
        draft = self.get_object()
        try:
            application = draft.application
        except DraftApplication.DoesNotExist:
            return Response(
                {"detail": _NO_APPLICATION_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        text = request.data.get("text", "")
        try:
            comment = add_application_comment(application, author=request.user, text=text)
            return Response(
                DraftApplicationCommentSerializer(comment).data,
                status=status.HTTP_201_CREATED,
            )
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )


class FormOptionsView(APIView):
    """Get form trait options available for a species in character creation."""

    permission_classes = [IsAuthenticated]

    @staticmethod
    def _trait_payload(trait: FormTrait, legal: dict[int, set[int]]) -> dict[str, object]:
        """One trait, with what its Customize panel offers (#5611).

        ``patterns`` are the places a second color may sit, each with the label of the
        base color's row and of the second's. The list is empty for a feature that
        takes one color and for a draft that may not mix colors on it.
        ``plain_pattern`` names the choice of no pattern.
        """
        offered = offered_patterns(trait, legal.get(trait.id, set()))
        plain, patterns = COLOR_PATTERNS_BY_TRAIT.get(trait.name, ("", ()))
        return {
            "id": trait.id,
            "name": trait.name,
            "display_name": trait.display_name,
            "trait_type": trait.trait_type,
            # Drawn as an eye, with a pupil.
            "eye": trait.name in EYE_TRAIT_NAMES,
            # The gray text the description box shows while it is empty.
            "describe_hint": COLOR_DESCRIBE_HINTS.get(trait.name, COLOR_DESCRIBE_HINT_DEFAULT),
            "describe_max_length": COLOR_DESCRIPTION_MAX_LENGTH,
            "plain_pattern": plain,
            "patterns": [
                {
                    "value": pattern.value,
                    "label": pattern.label,
                    "base_place": base_place,
                    "second_place": second_place,
                }
                for pattern, base_place, second_place in patterns
                if pattern in offered
            ],
        }

    @staticmethod
    def _option_payload(opt: FormTraitOption) -> dict[str, object]:
        return {
            "id": opt.id,
            "name": opt.name,
            "display_name": opt.display_name,
            "sort_order": opt.sort_order,
            # The colour to draw for a colour option (#5241); blank when it has none.
            "color_hex": opt.color_hex,
            # The five shades the Customize panel offers for it (#5611); none for an
            # option with no single color.
            "shades": [
                {"shade": swatch.shade, "label": swatch.label, "color_hex": swatch.color_hex}
                for swatch in shade_swatches(opt.color_hex)
            ],
            # The option that stands for a color the species does not normally have.
            "uncanny": opt.pk == opt.trait.unnatural_option_id,
        }

    def _inherited_payload(self, options: "TraitOptions", legal: dict[int, set[int]]) -> list[dict]:
        """The options the draft's parents add, each group named for its parent (#5605)."""
        return [
            {
                "trait": self._trait_payload(entry.trait, legal),
                "options": [self._option_payload(opt) for opt in entry.options],
                "source": entry.source,
            }
            for entry in options.inherited
        ]

    def get(self, request: Request, species_id: int) -> Response:
        """Return form traits and options available for the given species.

        ``?draft=<id>`` (the requester's own draft) appends the cross-line
        options that draft's parents unlock, tagged with their source line.
        """
        try:
            species = Species.objects.get(id=species_id)
        except Species.DoesNotExist:
            return Response(
                {"detail": "Species not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        draft = None
        raw_draft_id = request.query_params.get("draft")  # noqa: USE_FILTERSET
        if raw_draft_id:
            try:
                draft_id = int(raw_draft_id)
            except (TypeError, ValueError):
                draft_id = None
            if draft_id is not None:
                draft = get_object_or_404(CharacterDraft, pk=draft_id, account=request.user)

        from world.character_creation.validators import get_draft_parent_lines  # noqa: PLC0415
        from world.roster.services.heredity import allowed_trait_options  # noqa: PLC0415

        # The species list, plus what the draft's parents add (#5605). Without a draft
        # there are no parents, so only the species list.
        lines = get_draft_parent_lines(draft) if draft is not None else []
        base = draft.layered_base_species if draft is not None else None
        allowed = allowed_trait_options(species, lines, base)
        legal = allowed.legal_option_ids()
        form_options = allowed.own
        required_trait_ids = set(
            SpeciesFormTrait.objects.filter(
                species_id__in=[layer.pk for layer in (species, base) if layer is not None],
                is_available_in_cg=True,
                is_required=True,
            ).values_list("trait_id", flat=True)
        )

        result = []
        # The traits come out of an unordered query; the page lists them in the
        # traits' own order, then by name (Hair Color before Hair Style when both
        # share a place).
        ordered = sorted(
            form_options.items(), key=lambda item: (item[0].sort_order, item[0].display_name)
        )
        for trait, options in ordered:
            result.append(
                {
                    "trait": self._trait_payload(trait, legal),
                    "is_required": trait.id in required_trait_ids,
                    "options": [self._option_payload(opt) for opt in options],
                }
            )

        payload: dict[str, object] = {
            "traits": result,
            "inherited": self._inherited_payload(allowed, legal),
        }
        return Response(payload)


class IsStaffPermission(permissions.BasePermission):
    """Only allow staff users."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_staff)


class DraftApplicationViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Staff-only viewset for reviewing draft applications."""

    permission_classes = [IsAuthenticated, IsStaffPermission]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["status"]

    def get_serializer_class(self) -> type[Serializer]:
        if self.action == "retrieve":
            return DraftApplicationDetailSerializer
        return DraftApplicationSerializer

    def get_queryset(self) -> QuerySet[DraftApplication]:
        # No prefetch of comments: the detail serializer reads ``cached_comments``, and a
        # prefetch is skipped for a list the shared instance already holds (#5746).
        return DraftApplication.objects.select_related(
            "draft__account", "player_account", "reviewer"
        ).order_by("-submitted_at")

    @action(detail=True, methods=[HTTPMethod.POST])
    def claim(self, request: Request, pk: int | None = None) -> Response:
        """Claim an application for review."""
        application = self.get_object()
        try:
            claim_application(application, reviewer=request.user)
            return Response({"detail": "Application claimed."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=True, methods=[HTTPMethod.POST])
    def approve(self, request: Request, pk: int | None = None) -> Response:
        """Approve the application."""
        application = self.get_object()
        comment = request.data.get("comment", "")
        try:
            approve_application(application, reviewer=request.user, comment=comment)
            return Response({"detail": "Application approved."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        url_path="request-revisions",
    )
    def request_revisions_action(self, request: Request, pk: int | None = None) -> Response:
        """Request revisions on the application."""
        application = self.get_object()
        comment = request.data.get("comment", "")
        try:
            request_revisions(application, reviewer=request.user, comment=comment)
            return Response({"detail": "Revisions requested."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=True, methods=[HTTPMethod.POST])
    def deny(self, request: Request, pk: int | None = None) -> Response:
        """Deny the application."""
        application = self.get_object()
        comment = request.data.get("comment", "")
        try:
            deny_application(application, reviewer=request.user, comment=comment)
            return Response({"detail": "Application denied."})
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        url_path="comments",
    )
    def add_staff_comment(self, request: Request, pk: int | None = None) -> Response:
        """Add a comment to the application thread."""
        application = self.get_object()
        text = request.data.get("text", "")
        try:
            comment = add_application_comment(application, author=request.user, text=text)
            return Response(
                DraftApplicationCommentSerializer(comment).data,
                status=status.HTTP_201_CREATED,
            )
        except CharacterCreationError as exc:
            return Response(
                {"detail": exc.reason},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(
        detail=False,
        methods=[HTTPMethod.GET],
        url_path="pending-count",
    )
    def pending_count(self, request: Request) -> Response:
        """Get the count of pending applications."""
        count = DraftApplication.objects.filter(status=ApplicationStatus.SUBMITTED).count()
        return Response({"count": count})


class ClaimableTitleViewSet(viewsets.ReadOnlyModelViewSet):
    """Vacant set-aside titles open to CG house definition (#1884 Phase D)."""

    permission_classes = [IsAuthenticated]
    # Declared so the API schema does not depend on the database it is generated against:
    # without it the generator runs ``get_queryset`` to learn the id's type, which answers
    # integer where the query works (CI) and string where it does not (a dev database).
    lookup_value_regex = r"\d+"
    pagination_class = None
    filter_backends: list = []
    serializer_class = ClaimableTitleSerializer

    def get_serializer_context(self) -> dict[str, Any]:
        """Every patron question's gods, once for the response (#5110)."""
        return _with_patron_rows(super().get_serializer_context())

    def get_queryset(self) -> QuerySet:
        from world.societies.houses.creator import claimable_titles  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415

        # #4983: the one rule (``claimable_titles``): seated, below the crown, a chain
        # top, with a published liege. A flag forced by hand never lists a kingdom. A land
        # another live application holds is left out (#6162).
        held = held_against(self.request.user)
        return (
            Title.objects.filter(pk__in=[t.pk for t in claimable_titles(held=held)])
            .select_related("realm", "seat_domain")
            .order_by("realm", "tier", "name")
        )
