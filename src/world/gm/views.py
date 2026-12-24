"""ViewSets for the GM system."""

from __future__ import annotations

from collections import defaultdict

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer
from rest_framework.views import APIView

from actions.definitions.communication import EmitAction, PemitAction
from actions.definitions.dramatic_moments import (
    ConfirmDramaticMomentSuggestionAction,
    DismissDramaticMomentSuggestionAction,
    DismissGMPromptAction,
)
from actions.definitions.gm_standoff import (
    GMStandoffConfirmAction,
    GMStandoffHoldAction,
    GMStandoffOverrideAction,
)
from actions.types import ActionResult
from web.api.mixins import ActingPersonaMixin
from web.api.permissions import account_may_play
from world.distinctions.models import CharacterDistinction, Distinction
from world.gm.constants import (
    GMApplicationStatus,
    GMPromptGroup,
    GMPromptKind,
    GMTableStatus,
    TableRequestKind,
)
from world.gm.filters import (
    CatalogSuggestionFilter,
    GMApplicationFilter,
    GMProfileFilter,
    GMPromptQueueFilter,
    GMTableFilter,
    GMTableMembershipFilter,
    GuideFilter,
    TableUpdateRequestFilter,
)
from world.gm.models import (
    CatalogSuggestion,
    GMApplication,
    GMProfile,
    GMPrompt,
    GMPromptFilter,
    GMRosterInvite,
    GMSummonOffer,
    GMTable,
    GMTableMembership,
    GuideProfile,
    TableUpdateRequest,
)
from world.gm.permissions import (
    CanViewGMPromptQueue,
    CanWriteGMTable,
    CanWriteGMTableMembership,
    IsGM,
    IsGMOrStaff,
)
from world.gm.prompt_services import (
    narration_location_for,
    prompt_visible_to,
    visible_prompts_for,
)
from world.gm.serializers import (
    CatalogSuggestionDetailSerializer,
    DemandRansomSerializer,
    DiscoveryQuerySerializer,
    DiscoveryResultSerializer,
    GMApplicationActionSerializer,
    GMApplicationCreateSerializer,
    GMApplicationDetailSerializer,
    GMApplicationQueueSerializer,
    GMAttentionSerializer,
    GMEvidenceSummarySerializer,
    GMInviteClaimSerializer,
    GMInviteRevokeSerializer,
    GMProfileMineSerializer,
    GMProfileSerializer,
    GMPromptFilterSerializer,
    GMPromptSerializer,
    GMRosterInviteSerializer,
    GMSummonOfferSerializer,
    GMTableMembershipSerializer,
    GMTableSerializer,
    GuideSerializer,
    MintGMCharacterRequestSerializer,
    MintGMCharacterResultSerializer,
    NarrateGMPromptSerializer,
    OverrideStandoffProposalSerializer,
    PromoteGMInputSerializer,
    StaffGMTableCreateSerializer,
    TableHookSerializer,
    TableHookWriteSerializer,
    TableUpdateRequestCreateSerializer,
    TableUpdateRequestSerializer,
    TableUpdateRequestSignoffSerializer,
)
from world.gm.services import (
    TableRequestError,
    agreed_seats,
    archive_table,
    create_table,
    find_situations,
    gm_application_queue,
    gm_attention,
    gm_evidence_summary,
    join_table,
    leave_table,
    played_sheet_ids,
    promote_gm,
    set_looking_for_table,
    signoff_table_update_request,
    submit_distinction_change_request,
    submit_profile_text_request,
    table_update_review_pool_q,
    transfer_ownership as transfer_ownership_service,
    user_breadth_index,
    withdraw_table_update_request,
)
from world.player_submissions.constants import SubmissionStatus
from world.roster.models.applications import RosterApplication
from world.scenes.models import Scene
from world.secrets.constants import SecretProvenance
from world.stories.pagination import StandardResultsSetPagination

#: What a table's GM is told while a character's player has not agreed to them (#5693).
HOOKS_NEED_AGREEMENT = (
    "This character's player has not agreed to play at this table yet. The hooks open when the "
    "player offers you the character's story, claims your invite to the character, or sends "
    "this table a request."
)


class GMApplicationViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """GM application management.

    Create: any authenticated player.
    List/Retrieve/Update: staff only.
    """

    queryset = GMApplication.objects.select_related("account", "reviewed_by").order_by(
        "-created_at"
    )
    filterset_class = GMApplicationFilter
    filter_backends = [DjangoFilterBackend]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self) -> type[serializers.Serializer]:
        if self.action == "create":
            return GMApplicationCreateSerializer
        return GMApplicationDetailSerializer

    def get_permissions(self) -> list:
        if self.action == "create":
            return [IsAuthenticated()]
        return [IsAdminUser()]

    def perform_update(self, serializer: serializers.Serializer) -> None:
        # Fetch the pre-update status from the DB to avoid relying on
        # DRF's internal timing of when instance mutation happens.
        previous_status = GMApplication.objects.values_list("status", flat=True).get(
            pk=serializer.instance.pk
        )
        instance = serializer.save(reviewed_by=self.request.user)
        if (
            instance.status == GMApplicationStatus.APPROVED
            and previous_status != GMApplicationStatus.APPROVED
        ):
            GMProfile.objects.get_or_create(
                account=instance.account,
                defaults={
                    "approved_at": timezone.now(),
                    "approved_by": self.request.user,
                },
            )


class CatalogSuggestionViewSet(
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """Staff triage of GM scenario-catalog suggestions (#2127).

    No create action — a suggestion is only ever created through
    ``SubmitCatalogSuggestionAction`` (the generic REGISTRY dispatch seam both
    telnet's ``gm suggest`` and web already use), mirroring
    ``SystemErrorReportViewSet``'s system-authored shape. List/retrieve/update
    are staff-only.
    """

    queryset = CatalogSuggestion.objects.select_related(
        "submitted_by", "situation_kind", "reviewer"
    ).order_by("-created_at")
    filterset_class = CatalogSuggestionFilter
    filter_backends = [DjangoFilterBackend]
    pagination_class = StandardResultsSetPagination
    serializer_class = CatalogSuggestionDetailSerializer
    permission_classes = [IsAdminUser]

    def perform_update(self, serializer: serializers.Serializer) -> None:
        previous_status = CatalogSuggestion.objects.values_list("status", flat=True).get(
            pk=serializer.instance.pk
        )
        instance = serializer.save(reviewer=self.request.user)
        if instance.status != SubmissionStatus.OPEN and previous_status == SubmissionStatus.OPEN:
            instance.resolved_at = timezone.now()
            instance.save(update_fields=["resolved_at"])


class GMProfileViewSet(
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """Read-only list of approved GM profiles.

    Accessible by any authenticated user so players can pick a GM when
    offering their story. Supports ``?search=<username>`` for autocomplete.
    """

    queryset = GMProfile.objects.select_related("account").order_by("account__username")
    serializer_class = GMProfileSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = GMProfileFilter
    pagination_class = StandardResultsSetPagination

    @extend_schema(request=PromoteGMInputSerializer, responses=GMProfileSerializer)
    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def promote(self, request: Request, pk: str | None = None) -> Response:
        """Staff changes a GM's trust level (promotion or demotion), with an audit row.

        Same-level and unknown-level input is rejected in
        ``PromoteGMInputSerializer.validate`` so ``promote_gm``'s ``ValueError``
        guard never fires from user input.
        """
        profile = self.get_object()
        serializer = PromoteGMInputSerializer(data=request.data, context={"profile": profile})
        serializer.is_valid(raise_exception=True)
        promote_gm(
            profile,
            serializer.validated_data["new_level"],
            changed_by=request.user,
            reason=serializer.validated_data["reason"],
        )
        return Response(GMProfileSerializer(profile).data)

    @extend_schema(responses=GMEvidenceSummarySerializer)
    @action(detail=True, methods=["get"], permission_classes=[IsAdminUser])
    def evidence(self, request: Request, pk: str | None = None) -> Response:
        """Staff-only aggregate track record backing a level-change decision."""
        profile = self.get_object()
        summary = gm_evidence_summary(profile)
        return Response(GMEvidenceSummarySerializer(summary).data)

    @extend_schema(request=GMProfileMineSerializer, responses={200: GMProfileMineSerializer})
    @action(detail=False, methods=["get", "patch"], url_path="mine")
    def mine(self, request: Request) -> Response:
        """GET/PATCH the requesting account's own GM profile (#3478)."""
        profile = GMProfile.objects.filter(account=request.user).first()
        if profile is None:
            return Response(status=404)
        context = {"request": request}
        if request.method == "PATCH":
            body = GMProfileMineSerializer(
                profile, data=request.data, partial=True, context=context
            )
            body.is_valid(raise_exception=True)
            body.save()
        return Response(GMProfileMineSerializer(profile, context=context).data)

    @extend_schema(
        request=MintGMCharacterRequestSerializer,
        responses={201: MintGMCharacterResultSerializer},
    )
    @action(detail=False, methods=["post"], url_path="character")
    def character(self, request: Request) -> Response:
        """POST /api/gm/profiles/character/ — mint the account's GM character (#3478)."""
        from world.roster.services.staff_characters import (  # noqa: PLC0415
            StaffMintError,
            mint_gm_character,
        )

        body = MintGMCharacterRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            character = mint_gm_character(request.user, body.validated_data["name"])
        except StaffMintError as exc:
            return Response({"detail": exc.user_message}, status=400)
        return Response(
            MintGMCharacterResultSerializer(
                {"character_id": character.pk, "name": character.db_key}
            ).data,
            status=201,
        )


class GuideViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Active Guides, for a GM choosing who to lend an NPC to (#4418).

    GMs and staff only. Each row is ``{account_id, display_name}``: a Guide is
    shown by the name staff gave them, never an account or character name.
    """

    queryset = GuideProfile.objects.filter(is_active=True).order_by("display_name", "pk")
    serializer_class = GuideSerializer
    permission_classes = [IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = GuideFilter
    pagination_class = StandardResultsSetPagination


class GMTableViewSet(viewsets.ModelViewSet):
    """GM table management.

    Staff sees all tables. GMs see their own tables. Players see tables where any
    of their personas has an active GMTableMembership (left_at__isnull=True).

    Persona-to-account chain: GMTableMembership.persona → Persona.character_sheet
    → the roster tenure the account holds on that sheet (not ``db_account``, which Evennia
    clears when nobody is logged in as the character, #5288).

    A GM opens tables of their own, staff open one for the GM they name, and a table's GM and
    staff change it (``CanWriteGMTable``).
    Delete, archive and transfer ownership are staff-only lifecycle actions.
    """

    queryset = GMTable.objects.select_related("gm__account").order_by("-created_at")
    serializer_class = GMTableSerializer
    filterset_class = GMTableFilter
    filter_backends = [DjangoFilterBackend]
    pagination_class = StandardResultsSetPagination
    permission_classes = [CanWriteGMTable]

    def _annotate_counts(self, qs: QuerySet[GMTable]) -> QuerySet[GMTable]:
        """Annotate ``member_count`` and ``story_count`` once per queryset.

        Replaces per-row ``.count()`` calls in
        ``GMTableSerializer.get_member_count`` / ``get_story_count`` with a
        single grouped query.
        """
        return qs.annotate(
            member_count=Count(
                "memberships",
                filter=Q(memberships__left_at__isnull=True),
                distinct=True,
            ),
            story_count=Count("primary_stories", distinct=True),
        )

    def get_queryset(self) -> QuerySet[GMTable]:
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return self._annotate_counts(qs)
        # GM owner of the table OR has an active membership via any persona.
        return self._annotate_counts(
            qs.filter(
                Q(gm__account=user)
                | Q(
                    memberships__persona__character_sheet_id__in=played_sheet_ids(user),
                    memberships__left_at__isnull=True,
                )
            ).distinct()
        )

    def _get_viewer_memberships(self) -> dict[int, list[GMTableMembership]]:
        """The requesting user's own active memberships, by GMTable id.

        One query per request — used by ``GMTableSerializer`` for ``viewer_role`` and
        ``viewer_memberships`` to avoid a query per row.
        """
        user = self.request.user
        own: dict[int, list[GMTableMembership]] = defaultdict(list)
        if user.is_authenticated:
            for membership in (
                GMTableMembership.objects.filter(
                    persona__character_sheet_id__in=played_sheet_ids(user),
                    left_at__isnull=True,
                )
                .select_related("persona")
                .order_by("pk")
            ):
                own[membership.table_id].append(membership)
        return own

    def _get_viewer_story_participant_table_ids(self) -> set[int]:
        """Return GMTable ids where the requesting user participates in a story.

        Used to derive the ``guest`` viewer-role without a per-row query.
        """
        from world.stories.models import StoryParticipation  # noqa: PLC0415

        user = self.request.user
        if not user.is_authenticated:
            return set()
        return set(
            StoryParticipation.objects.filter(
                story__primary_table__isnull=False,
                character_id__in=played_sheet_ids(user),
                is_active=True,
            )
            .values_list("story__primary_table_id", flat=True)
            .distinct()
        )

    def get_serializer_context(self) -> dict:
        context = super().get_serializer_context()
        context["viewer_memberships"] = self._get_viewer_memberships()
        context["viewer_member_table_ids"] = set(context["viewer_memberships"])
        context["viewer_story_participant_table_ids"] = (
            self._get_viewer_story_participant_table_ids()
        )
        return context

    def get_serializer_class(self) -> type[BaseSerializer]:
        """Only the body staff open a table with can name its GM."""
        if self.action == "create" and self.request.user.is_staff:
            return StaffGMTableCreateSerializer
        return super().get_serializer_class()

    def perform_create(self, serializer: BaseSerializer) -> None:
        """Open the table for the caller, or for the GM staff name (#5693, #5764)."""
        data = dict(serializer.validated_data)
        gm = data.pop("gm", None) or self.request.user.gm_profile
        serializer.instance = create_table(gm, **data)

    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def archive(self, request: Request, pk: str | None = None) -> Response:
        table = self.get_object()
        archive_table(table)
        return Response(GMTableSerializer(table, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def transfer_ownership(self, request: Request, pk: str | None = None) -> Response:
        new_gm_id = request.data.get("new_gm")
        if not new_gm_id:
            return Response(
                {"new_gm": "This field is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        table = self.get_object()
        new_gm = get_object_or_404(GMProfile, pk=new_gm_id)
        transfer_ownership_service(table, new_gm)
        return Response(GMTableSerializer(table, context=self.get_serializer_context()).data)

    @extend_schema(
        request=TableHookWriteSerializer,
        responses={200: TableHookSerializer(many=True), 201: TableHookSerializer},
    )
    @action(
        detail=True,
        methods=["get", "post"],
        url_path=r"players/(?P<sheet_pk>[0-9]+)/hooks",
        url_name="player-hooks",
    )
    def player_hooks(self, request: Request, pk: str | None = None, sheet_pk: str = "") -> Response:
        """A player's hooks at this table, and the GM's additions to them (#4397).

        GET lists every hook the character carries with the truths under each; POST adds a
        hook (``hook`` null) or a truth under one (``hook`` set), through ``author_secret`` /
        ``author_truth``. Only staff or the GM who runs the table read this (a member does not:
        it shows what a subject does not know), and only for a character seated at the table
        (any face of theirs with an active membership); anyone else is refused and a stranger
        to the table is not found. The GM is refused until the character's player has agreed
        to the table (``agreed_seats``, #5693), and a character with no seat gets that same
        refusal, so it never says who is behind a masked member.
        """
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.gm.services import (  # noqa: PLC0415
            may_read_table_hooks,
            seats_of_sheet,
        )
        from world.secrets.models import Secret, SecretCategory  # noqa: PLC0415
        from world.secrets.services import (  # noqa: PLC0415
            SecretError,
            author_secret,
            author_truth,
            hooks_for_subject,
            truths_by_hook,
        )

        table = self.get_object()
        if not may_read_table_hooks(request.user, table):
            return Response(
                {"detail": "Only the GM running this table reads its players' hooks."},
                status=status.HTTP_403_FORBIDDEN,
            )
        sheet = get_object_or_404(CharacterSheet, pk=int(sheet_pk))
        seats = seats_of_sheet(table, sheet)
        if request.user.is_staff:
            if not seats.exists():
                raise Http404
        elif not agreed_seats(seats).exists():
            return Response({"detail": HOOKS_NEED_AGREEMENT}, status=status.HTTP_403_FORBIDDEN)
        if request.method == "GET":
            context = {"truths_by_hook": truths_by_hook(sheet)}
            return Response(
                TableHookSerializer(hooks_for_subject(sheet), many=True, context=context).data
            )

        body = TableHookWriteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        category = None
        if data["category"] is not None:
            category = get_object_or_404(SecretCategory, pk=data["category"], is_active=True)
        try:
            if data["hook"] is None:
                written = author_secret(
                    subject_sheet=sheet,
                    provenance=SecretProvenance.GM_AUTHORED,
                    level=data["level"],
                    content=data["content"],
                    category=category,
                    consequences=data["consequences"],
                )
            else:
                hook = get_object_or_404(Secret, pk=data["hook"], subject_sheet=sheet)
                written = author_truth(
                    hook,
                    content=data["content"],
                    level=data["level"],
                    category=category,
                    consequences=data["consequences"],
                )
        except SecretError as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc
        top = written if written.hook_id is None else written.hook
        context = {"truths_by_hook": truths_by_hook(sheet)}
        return Response(
            TableHookSerializer(top, context=context).data, status=status.HTTP_201_CREATED
        )


class GMTableMembershipViewSet(
    ActingPersonaMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """GM table membership management.

    Staff sees all memberships. GMs (table owners) see all memberships at their
    tables. Authenticated players see all memberships at tables where any of
    their personas has an active membership — this gives them the member roster
    for tables they belong to.

    Persona-to-account chain: GMTableMembership.persona → Persona.character_sheet
    → the roster tenure the account holds on that sheet (#5288).

    Creation uses the join_table service to apply temporary-persona validation.
    Destroy is a soft-leave — the record remains with left_at set. A membership is never
    changed: who may start and end one is ``CanWriteGMTableMembership`` (#5693).
    """

    queryset = GMTableMembership.objects.select_related("table__gm", "persona").order_by("-pk")
    serializer_class = GMTableMembershipSerializer
    filterset_class = GMTableMembershipFilter
    filter_backends = [DjangoFilterBackend]
    pagination_class = StandardResultsSetPagination
    permission_classes = [CanWriteGMTableMembership]

    def get_queryset(self) -> QuerySet[GMTableMembership]:
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        # GM owns the table OR the user has an active membership at the table.
        # The second branch gives members access to the full membership roster
        # for any table they actively belong to (needed for Wave 4 Members tab).
        return qs.filter(
            Q(table__gm__account=user)
            | Q(
                table__memberships__persona__character_sheet_id__in=played_sheet_ids(user),
                table__memberships__left_at__isnull=True,
            )
        ).distinct()

    def get_serializer_context(self) -> dict:
        """Read once which seats at the caller's own tables have their player's agreement."""
        context = super().get_serializer_context()
        user = self.request.user
        if user.is_authenticated:
            context["agreed_seat_ids"] = set(
                agreed_seats(GMTableMembership.objects.filter(table__gm__account=user)).values_list(
                    "pk", flat=True
                )
            )
        return context

    def perform_create(self, serializer: serializers.Serializer) -> None:
        """Create membership via service to enforce TEMPORARY rejection.

        Idempotent: if an active membership already exists, ``join_table``
        returns it rather than creating a duplicate. The HTTP response
        will still be 201 in either case — DRF's CreateModelMixin does
        not distinguish create-vs-already-exists, and semantic correctness
        here is minor compared to keeping a single code path.
        """
        table = serializer.validated_data["table"]
        persona = serializer.validated_data["persona"]
        try:
            membership = join_table(table, persona)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        serializer.instance = membership

    def perform_destroy(self, instance: GMTableMembership) -> None:
        leave_table(instance)


class GMRosterInviteViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """GM invites for specific roster characters.

    - create: GM only, must oversee the character (validated in serializer)
    - list/retrieve: scoped to GM's invites (staff sees all)
    - destroy: revokes unclaimed invites (validated in serializer)
    """

    serializer_class = GMRosterInviteSerializer
    pagination_class = StandardResultsSetPagination
    permission_classes = [IsGMOrStaff]

    def get_queryset(self) -> QuerySet[GMRosterInvite]:
        qs = GMRosterInvite.objects.select_related(
            "roster_entry", "created_by__account", "claimed_by"
        ).order_by("-created_at")
        user = self.request.user
        if user.is_staff:
            return qs
        return qs.filter(created_by__account=user)

    def destroy(self, request: Request, *args: object, **kwargs: object) -> Response:
        instance = self.get_object()
        serializer = GMInviteRevokeSerializer(
            instance,
            data={},
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GMApplicationQueueView(generics.ListAPIView):
    """Read-only list of pending applications for this GM's characters."""

    serializer_class = GMApplicationQueueSerializer
    pagination_class = StandardResultsSetPagination
    permission_classes = [IsGMOrStaff]

    def get_queryset(self) -> QuerySet[RosterApplication]:
        from world.roster.models.choices import ApplicationStatus  # noqa: PLC0415

        user = self.request.user
        if user.is_staff:
            # Staff see all pending apps across all GM tables.
            return (
                RosterApplication.objects.filter(
                    status=ApplicationStatus.PENDING,
                    character__story_participations__is_active=True,
                    character__story_participations__story__primary_table__isnull=False,
                    character__story_participations__story__primary_table__status=(
                        GMTableStatus.ACTIVE
                    ),
                )
                .select_related("character", "player_data__account")
                .distinct()
            )
        return gm_application_queue(user.gm_profile)


class GMApplicationActionView(APIView):
    """GM approves or denies a pending application in their queue.

    URL path: /api/gm/queue/<id>/<action>/ where action is 'approve' or 'deny'.
    """

    permission_classes = [IsGM]

    @transaction.atomic
    def post(self, request: Request, pk: int, action: str) -> Response:
        application = get_object_or_404(RosterApplication, pk=pk)
        serializer = GMApplicationActionSerializer(
            data={
                "action": action,
                "review_notes": request.data.get("review_notes", ""),
            },
            context={"request": request, "application": application},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"status": "ok"})


class GMInviteClaimView(APIView):
    """Logged-in user claims an invite by code."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        serializer = GMInviteClaimSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        application = serializer.save()
        return Response(
            {"application_id": application.pk},
            status=status.HTTP_201_CREATED,
        )


class DemandRansomView(APIView):
    """Staff/GM raises a crowdfundable ransom for a held captive (#1500).

    POST ``/api/gm/demand-ransom/`` with ``{captivity_id, amount?}``. Creates a
    RANSOM project standing in the captive's cell that anyone may donate toward;
    the captive is freed the instant it is fully funded. The same
    ``demand_ransom_project`` service backs the telnet ``gm ransom`` command.
    """

    permission_classes = [IsGMOrStaff]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        serializer = DemandRansomSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        project = serializer.save()
        return Response(
            {"project_id": project.pk, "threshold_target": project.threshold_target},
            status=status.HTTP_201_CREATED,
        )


class GMAttentionView(APIView):
    """GET /api/gm/attention/ (#4188): everything waiting on this GM, as counts.

    One payload feeds the header's GMing badge (``total``) and the Dashboard's
    "Waiting on you" strip (the rows), so the two can never disagree
    (ADR-4188). Read-only, one row, scoped to ``request.user``; ``IsGM``
    refuses an account with no GMProfile.
    """

    permission_classes = [IsGM]

    @extend_schema(responses=GMAttentionSerializer)
    def get(self, request: Request) -> Response:
        """Return the counts and their total."""
        return Response(GMAttentionSerializer(gm_attention(request.user)).data)


class GMDashboardView(APIView):
    """GET /api/gm/dashboard/ — the GM's story-shaped dashboard (#2004).

    Composes the existing gm-queue (episodes ready, pending AGM claims,
    assigned sessions, waiting-for-GM) with the GM's tables, pending story
    offers, and evidence summary. Role-gated via IsGM.
    """

    permission_classes = [IsGM]

    def get(self, request: Request) -> Response:
        """Return the GM's dashboard aggregation."""
        from world.gm.services import gm_evidence_summary  # noqa: PLC0415
        from world.stories.constants import (  # noqa: PLC0415
            StoryGMOfferStatus,
        )
        from world.stories.models import (  # noqa: PLC0415
            StoryGMOffer,
        )
        from world.stories.views import _collect_gm_queue  # noqa: PLC0415

        gm_profile = request.user.gm_profile

        # Reuse the existing gm-queue aggregation.
        buckets = _collect_gm_queue(gm_profile)

        # My tables with basic counts.
        my_tables = list(
            GMTable.objects.filter(gm=gm_profile, status=GMTableStatus.ACTIVE)
            .annotate(
                membership_count=Count("memberships", filter=Q(memberships__left_at__isnull=True)),
            )
            .values("id", "name", "membership_count")
        )

        # Pending story offers addressed to this GM.
        pending_offers = list(
            StoryGMOffer.objects.filter(
                offered_to=gm_profile, status=StoryGMOfferStatus.PENDING
            ).values("id", "story__title", "created_at")
        )

        # Evidence summary (self-view of what staff sees).
        evidence = gm_evidence_summary(gm_profile)

        # Pending applications at this GM's tables (#3268 — GM-owned roster creation
        # dashboard surface).
        pending_applications = gm_application_queue(gm_profile).count()

        # This GM's roster invites that haven't been claimed and haven't expired yet.
        open_invites = GMRosterInvite.objects.filter(
            created_by=gm_profile,
            claimed_at__isnull=True,
            expires_at__gt=timezone.now(),
        ).count()

        return Response(
            {
                "episodes_ready_to_run": buckets.episodes_ready,
                "pending_agm_claims": buckets.pending_claims,
                "assigned_session_requests": buckets.assigned_requests,
                "waiting_for_gm": buckets.waiting_for_gm,
                "open_group_requests": buckets.open_group_requests,
                "my_tables": my_tables,
                "pending_story_offers": pending_offers,
                "evidence_summary": {
                    "level": evidence.level,
                    "stories_running": evidence.stories_running,
                    "beats_completed_by_risk": evidence.beats_completed_by_risk,
                    "last_active_at": evidence.last_active_at,
                },
                "pending_applications": pending_applications,
                "open_invites": open_invites,
            }
        )


# --- Looking-for-table (#2431) -----------------------------------------------


class LookingForTableToggleView(APIView):
    """Player toggles their own looking-for-table flag.

    POST /api/roster/looking-for-table/ with body {"looking": true/false}.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        """Set or clear the looking-for-table flag on the requesting user's PlayerData."""
        looking = request.data.get("looking")
        if looking is None:
            return Response(
                {"detail": "looking field is required (true or false)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(looking, bool):
            return Response(
                {"detail": "looking must be a boolean."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            player_data = request.user.player_data
        except AttributeError:
            return Response(
                {"detail": "Player data not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        set_looking_for_table(player_data, looking=looking)
        return Response(
            {"looking_for_table": player_data.looking_for_table},
            status=status.HTTP_200_OK,
        )


class LookingForTableEntrySerializer(serializers.Serializer):
    """One entry in the GM's looking-for-table browse list."""

    character_name = serializers.SerializerMethodField()
    player_display = serializers.SerializerMethodField()
    path_name = serializers.SerializerMethodField()
    character_level = serializers.SerializerMethodField()
    glimpse_story = serializers.SerializerMethodField()
    flagged_at = serializers.SerializerMethodField()

    def get_character_name(self, obj) -> str:
        try:
            return obj.character_sheet.character.name
        except AttributeError:
            return ""

    def get_player_display(self, obj) -> str:
        tenure = obj.current_tenure
        if tenure and tenure.player_data:
            return tenure.player_data.display_name
        return ""

    def get_path_name(self, obj) -> str:
        try:
            levels = obj.character_sheet.cached_character_class_levels
            if levels:
                path = levels[0].character_class.path
                return path.name if path else ""
        except Exception:  # noqa: BLE001, S110
            pass
        return ""

    def get_character_level(self, obj) -> int:
        try:
            levels = obj.character_sheet.cached_character_class_levels
            if levels:
                return max(ccl.level for ccl in levels)
        except Exception:  # noqa: BLE001, S110
            pass
        return 0

    def get_glimpse_story(self, obj) -> str:
        try:
            aura = obj.character_sheet.character.aura
            return aura.glimpse_story or ""
        except Exception:  # noqa: BLE001
            return ""

    def get_flagged_at(self, obj):
        tenure = obj.current_tenure
        if tenure and tenure.player_data:
            return tenure.player_data.looking_for_table_set_at
        return None


class LookingForTableBrowseView(APIView):
    """GM browses players looking for tables.

    GET /api/gm/looking-for-table/ — returns a list of characters whose
    PlayerData.looking_for_table is True, with rich context (path, level,
    glimpse story) for tailoring invitations.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Return looking-for-table players, sorted by most recently flagged."""
        # Only GMs (accounts with a GMProfile) can browse
        if not hasattr(request.user, "gm_profile"):
            return Response(
                {"detail": "Only GMs can browse the looking-for-table list."},
                status=status.HTTP_403_FORBIDDEN,
            )

        from world.roster.models import RosterEntry  # noqa: PLC0415

        entries = (
            RosterEntry.objects.currently_played(player_data__looking_for_table=True)
            .select_related("character_sheet__character")
            .prefetch_related("tenures__player_data")  # noqa: PREFETCH_STRING
            .distinct()
            .order_by("-tenures__player_data__looking_for_table_set_at")
        )
        serializer = LookingForTableEntrySerializer(entries, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class TableUpdateRequestViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """Player-submitted sheet-update requests (#2631).

    Players see their own requests; table GMs additionally see requests on
    their tables; staff sees all. Creation validates the membership belongs to
    the caller. ``signoff`` (GM) and ``withdraw`` (player) drive the state
    machine through the service layer.
    """

    queryset = TableUpdateRequest.objects.select_related(
        "membership__table__gm__account",
        "membership__persona__character_sheet",
        "resolved_by",
    ).order_by("-created_at")
    serializer_class = TableUpdateRequestSerializer
    filterset_class = TableUpdateRequestFilter
    filter_backends = [DjangoFilterBackend]
    pagination_class = StandardResultsSetPagination
    permission_classes = [IsAuthenticated]

    def get_queryset(self) -> QuerySet[TableUpdateRequest]:
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        # The player's own requests, plus the review pool (#2631 ruling) the
        # attention count (#4188) also reads: `table_update_review_pool_q`.
        return qs.filter(
            Q(membership__persona__character_sheet_id__in=played_sheet_ids(user))
            | table_update_review_pool_q(user)
        ).distinct()

    @extend_schema(
        request=TableUpdateRequestCreateSerializer,
        responses={201: TableUpdateRequestSerializer},
    )
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Submit a request on one of the caller's own active memberships."""
        input_serializer = TableUpdateRequestCreateSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data

        membership = data["membership"]
        if not account_may_play(request.user, membership.persona.character_sheet_id):
            msg = "That table membership is not yours."
            raise serializers.ValidationError(msg)

        try:
            if data["kind"] == TableRequestKind.PROFILE_TEXT:
                update_request = submit_profile_text_request(
                    membership,
                    field=data["field"],
                    proposed_text=data["proposed_text"],
                    reasoning=data["reasoning"],
                )
            else:
                distinction = (
                    Distinction.objects.filter(pk=data["distinction"]).first()
                    if data.get("distinction")
                    else None
                )
                character_distinction = (
                    CharacterDistinction.objects.filter(pk=data["character_distinction"]).first()
                    if data.get("character_distinction")
                    else None
                )
                update_request = submit_distinction_change_request(
                    membership,
                    action=data["action"],
                    distinction=distinction,
                    character_distinction=character_distinction,
                    reasoning=data["reasoning"],
                )
        except TableRequestError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

        output = TableUpdateRequestSerializer(update_request)
        return Response(output.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=TableUpdateRequestSignoffSerializer,
        responses={200: TableUpdateRequestSerializer},
    )
    @action(detail=True, methods=["post"])
    def signoff(self, request: Request, pk: str | None = None) -> Response:
        """Approve or reject a pending request (table GM or staff)."""
        update_request = self.get_object()
        input_serializer = TableUpdateRequestSignoffSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        gm_profile = GMProfile.objects.filter(account=request.user).first()
        if gm_profile is None:
            msg = "You are not a GM."
            raise serializers.ValidationError(msg)

        try:
            update_request = signoff_table_update_request(
                update_request,
                gm_profile,
                approve=input_serializer.validated_data["approve"],
                notes=input_serializer.validated_data.get("notes", ""),
            )
        except TableRequestError as exc:
            raise serializers.ValidationError(exc.user_message) from exc

        return Response(TableUpdateRequestSerializer(update_request).data)

    @extend_schema(request=None, responses={200: TableUpdateRequestSerializer})
    @action(detail=True, methods=["post"])
    def withdraw(self, request: Request, pk: str | None = None) -> Response:
        """Withdraw the caller's own pending request."""
        update_request = self.get_object()
        owned = account_may_play(request.user, update_request.membership.persona.character_sheet_id)
        if not owned and not request.user.is_staff:
            msg = "You may only withdraw your own requests."
            raise serializers.ValidationError(msg)

        try:
            withdraw_table_update_request(update_request)
        except TableRequestError as exc:
            raise serializers.ValidationError(exc.user_message) from exc

        return Response(TableUpdateRequestSerializer(update_request).data)


class GMSummonOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only inbox of the requesting player's pending GM summon offer(s) (#3071).

    Mirrors ``DuelChallengeViewSet``'s shape: accept/decline are NOT DRF actions
    here — they dispatch through the generic REGISTRY action-dispatch endpoint
    (``accept_gm_summon``/``decline_gm_summon``), the same seam telnet's
    ``accept summon``/``decline summon`` reaches via ``GMSummonPendingHandler``.
    """

    serializer_class = GMSummonOfferSerializer
    queryset = GMSummonOffer.objects.none()
    permission_classes = [IsAuthenticated]
    pagination_class = None  # At most one pending offer per played character.

    def get_queryset(self) -> QuerySet[GMSummonOffer]:
        user = self.request.user
        played_ids = user.played_character_sheet_ids
        if not played_ids:
            return GMSummonOffer.objects.none()
        return (
            GMSummonOffer.objects.filter(target_sheet_id__in=played_ids)
            .select_related("scene")
            .order_by("-created_at")
        )


class DiscoveryView(APIView):
    """GET /api/gm/discovery/?q=&risk=: the catalog browse the web GM panel
    and the beat form use (#3564). Same search as telnet ``stage situation find``;
    kinds above the caller's tier never appear. Read-only, never writes a pool.
    """

    permission_classes = [IsAuthenticated, IsGMOrStaff]

    @extend_schema(parameters=[DiscoveryQuerySerializer], responses=DiscoveryResultSerializer)
    def get(self, request: Request) -> Response:
        params = DiscoveryQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        found = find_situations(
            query=params.validated_data.get("q", ""),
            risk=params.validated_data.get("risk") or None,
            actor_level_index=user_breadth_index(request.user),
        )
        return Response(DiscoveryResultSerializer(found).data)


class _GMPromptSceneQuerySerializer(serializers.Serializer):
    """Validates ``?scene=`` for ``GMPromptViewSet`` (#4101 fix round 3, finding M1) --
    a plain integer field so a missing/non-numeric value 400s through ordinary
    serializer validation, not a hand-rolled ``request.query_params`` read."""

    scene = serializers.IntegerField()


class GMPromptViewSet(ActingPersonaMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """The one GM prompt queue (#4101; was the #2183 suggestion inbox).

    List is scoped to a single ``?scene=`` (a scene-less narration prompt, e.g.
    a stake outcome, still surfaces for the GM it's addressed to via
    ``visible_prompts_for``). ``get_queryset()`` is the one source: it resolves
    the validated scene (``get_scene()``) and returns ``visible_prompts_for``
    directly; ``GMPromptQueueFilter`` only narrows that by ``kind``, and
    ``CanViewGMPromptQueue`` (``world/gm/permissions.py``) owns the "only the
    scene's GM may view an empty queue" 403 -- authorization lives in a
    permission class, not inline in the view or the FilterSet (#4101 fix round
    3, finding M1). ``confirm``/``dismiss``/``narrate`` dispatch the REGISTRY
    actions that own the real authorization/validation -- this view is
    dispatch plumbing only.
    """

    serializer_class = GMPromptSerializer
    permission_classes = [IsAuthenticated, CanViewGMPromptQueue]
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = GMPromptQueueFilter
    queryset = GMPrompt.objects.none()

    def get_scene(self) -> Scene:
        """The validated ``?scene=`` -- required (400 if missing/non-numeric), 404 if
        unknown. Shared by ``get_queryset()`` and ``CanViewGMPromptQueue``."""
        params = _GMPromptSceneQuerySerializer(data=self.request.query_params)
        params.is_valid(raise_exception=True)
        return get_object_or_404(Scene, pk=params.validated_data["scene"])

    def get_queryset(self) -> QuerySet[GMPrompt]:
        return visible_prompts_for(self.request.user, scene=self.get_scene())

    def _own_prompt(self, pk: str | None) -> GMPrompt:
        """The prompt, scoped to what ``request.user`` may see (#4101 fix round 2,
        finding 6) -- an id outside their visible queue 404s regardless of kind,
        same as it never appearing in ``GET .../prompts/?scene=``. Staff bypass
        lives in ``prompt_visible_to`` itself (#4101 fix round 3, finding M2) --
        the one place that decision is made, not duplicated here.
        """
        prompt = get_object_or_404(GMPrompt, pk=pk)
        if not prompt_visible_to(self.request.user, prompt):
            raise Http404
        return prompt

    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        prompt = self._own_prompt(pk)
        if prompt.kind == GMPromptKind.STANDOFF_CAUSE:
            # A standoff proposal (#4354): confirming starts the fight.
            result = GMStandoffConfirmAction().run(
                actor=None, account=request.user, prompt_id=prompt.pk
            )
            return self._result(result, prompt)
        # The kind gate lives in the action itself (ConfirmDramaticMomentSuggestionAction
        # only ever resolves a DRAMATIC_MOMENT-kind suggestion id) -- #4101 fix round 2,
        # finding 6: no duplicate check here.
        result = ConfirmDramaticMomentSuggestionAction().run(
            actor=None, account=request.user, suggestion_id=prompt.pk
        )
        return self._result(result, prompt)

    @action(detail=True, methods=["post"])
    def hold(self, request: Request, pk: str | None = None) -> Response:
        """Hold a standoff proposal for one action (#4354)."""
        prompt = self._own_prompt(pk)
        result = GMStandoffHoldAction().run(actor=None, account=request.user, prompt_id=prompt.pk)
        return self._result(result, prompt)

    @action(detail=True, methods=["post"])
    def override(self, request: Request, pk: str | None = None) -> Response:
        """Override a standoff proposal; the body's ``reason`` is required (#4354)."""
        prompt = self._own_prompt(pk)
        body = OverrideStandoffProposalSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        result = GMStandoffOverrideAction().run(
            actor=None,
            account=request.user,
            prompt_id=prompt.pk,
            reason=body.validated_data["reason"],
        )
        return self._result(result, prompt)

    @action(detail=True, methods=["post"])
    def dismiss(self, request: Request, pk: str | None = None) -> Response:
        prompt = self._own_prompt(pk)
        if prompt.kind == GMPromptKind.DRAMATIC_MOMENT:
            result = DismissDramaticMomentSuggestionAction().run(
                actor=None, account=request.user, suggestion_id=prompt.pk
            )
        else:
            result = DismissGMPromptAction().run(
                actor=None, account=request.user, prompt_id=prompt.pk
            )
        return self._result(result, prompt)

    @action(detail=True, methods=["post"])
    def narrate(self, request: Request, pk: str | None = None) -> Response:
        prompt = self._own_prompt(pk)
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": "Play a character to narrate."}, status=400)
        actor = persona.character_sheet.character
        # The receiver-presence check (audience="chosen") needs a room to test
        # against -- ``narration_location_for`` (#4101 fix round 1) is the one
        # place this resolves, shared with telnet's `gm prompt send`. May
        # still end up None -- the serializer refuses "chosen" outright rather
        # than treating "nowhere" as a room.
        location = narration_location_for(prompt, actor)
        body = NarrateGMPromptSerializer(data=request.data, context={"location": location})
        body.is_valid(raise_exception=True)
        data = body.validated_data
        if data["audience"] == NarrateGMPromptSerializer.AUDIENCE_ROOM:
            result = EmitAction().run(actor=actor, text=data["text"], prompt=prompt.pk)
        else:
            result = PemitAction().run(
                actor=actor,
                text=data["text"],
                receivers=data["receivers"],
                prompt=prompt.pk,
            )
        return self._result(result, prompt)

    def _result(self, result: ActionResult, prompt: GMPrompt) -> Response:
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        prompt.refresh_from_db()
        data = dict(GMPromptSerializer(prompt, context=self.get_serializer_context()).data)
        # A successful narrate still carries a message when the dispatched
        # EmitAction/PemitAction has one to report -- e.g. the prompt closed
        # (a sibling dismiss, scene-end expiry) between resolve and link, so
        # the line went out in full but unlinked (#4101 Task 10; previously
        # dropped here, see `_MSG_PROMPT_CLOSED_MEANWHILE`,
        # `actions/definitions/communication.py`). Confirm/dismiss results
        # carry no message today, so this is a no-op for them.
        if result.message:
            data["message"] = result.message
        return Response(data)


class GMPromptFilterViewSet(viewsets.GenericViewSet):
    """A GM's per-group prompt switches (#4101; demo Screen 5).

    Always exactly five rows (one per ``GMPromptGroup``) -- a missing row is
    synthesized as enabled (no row = prompted, see ``GMPromptFilter``'s
    docstring), so there is nothing to paginate or filter.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = GMPromptFilterSerializer
    pagination_class = None
    filter_backends = []
    queryset = GMPromptFilter.objects.none()

    def list(self, request: Request) -> Response:
        muted = set(
            GMPromptFilter.objects.filter(account=request.user, enabled=False).values_list(
                "group", flat=True
            )
        )
        rows = [
            {"group": value, "label": label, "enabled": value not in muted}
            for value, label in GMPromptGroup.choices
        ]
        return Response(GMPromptFilterSerializer(rows, many=True).data)

    @action(detail=False, methods=["post"])
    def set(self, request: Request) -> Response:
        body = GMPromptFilterSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        GMPromptFilter.objects.update_or_create(
            account=request.user,
            group=body.validated_data["group"],
            defaults={"enabled": body.validated_data["enabled"]},
        )
        return self.list(request)
