"""DRF viewsets for the societies membership API (#1511)."""

from __future__ import annotations

from http import HTTPMethod

from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from web.api.mixins import ActingPersonaMixin
from world.roster.selectors import played_by
from world.scenes.block_services import closed_waiting_ids
from world.societies.appeal_services import appeals_hidden_from_members, asks_hidden_from_members
from world.societies.constants import OrgAppealState
from world.societies.filters import (
    DeedFilter,
    LegendEventFilter,
    OrganizationFilter,
    OrganizationMembershipFilter,
    OrganizationMembershipOfferFilter,
    OrganizationRankFilter,
    OrgAppealFilter,
    StandingDeclarationFilter,
)
from world.societies.models import (
    LegendEntry,
    LegendEvent,
    LegendHonor,
    Organization,
    OrganizationMembership,
    OrganizationMembershipOffer,
    OrganizationRank,
    OrganizationReputation,
    OrgAppeal,
    StandingDeclaration,
)
from world.societies.permissions import IsOwnMembership
from world.societies.serializers import (
    DeedDetailSerializer,
    EstablishDeedInputSerializer,
    HonorDeedInputSerializer,
    LegendEventSummarySerializer,
    LegendHonorSerializer,
    OrganizationMembershipOfferSerializer,
    OrganizationMembershipSerializer,
    OrganizationRankSerializer,
    OrganizationReputationSerializer,
    OrganizationSerializer,
    OrgAppealCreateSerializer,
    OrgAppealResolveInputSerializer,
    OrgAppealSerializer,
    OrgAppealSignonInputSerializer,
    OrgDossierSerializer,
    StandingDeclarationSerializer,
)
from world.tidings.serializers import PublicFeedItemSerializer

_NO_ACTIVE_PERSONA_MESSAGE = "No active persona."
_OFFER_RESPONSE_ACCEPT = "accept"
_OFFER_RESPONSE_DECLINE = "decline"


class SocietiesPagination(PageNumberPagination):
    page_size = 50


class OrganizationViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """List/retrieve organizations the requester is an active member of.

    Covenants (organizations with a related ``covenant`` row) are excluded.
    Staff see all non-covenant organizations.
    """

    # Prefetch the house-payload relations (2026-07 audit): OrganizationSerializer
    # .get_house serializes titles/domains/aspects/features inline, which fired
    # ~6 queries per org with a family (~300 on a 50-org page). select_related
    # the family + prefetch the rest so the payload reads from cache.
    queryset = (
        Organization.objects.select_related(
            "family",
            "society",
            "org_type",
            "stature__band",
            "stature__previous_band",
            "patron__codex_entry",  # the patron line (#4205, #5110, get_house)
        )
        .prefetch_related(
            "ranks",  # noqa: PREFETCH_STRING
            "titles__holder",  # noqa: PREFETCH_STRING
            "domains__holdings",  # noqa: PREFETCH_STRING
            "facets__definition",  # noqa: PREFETCH_STRING
            "facets__option",  # noqa: PREFETCH_STRING
            "facets__option__being",  # noqa: PREFETCH_STRING - what a pick IS (#4205)
            "features__feature",  # noqa: PREFETCH_STRING
            "domains__crises__crisis_type__options",  # noqa: PREFETCH_STRING — crisis cards (#2238)
            "domains__crises__chosen_option",  # noqa: PREFETCH_STRING
            "org_crises__crisis_type__options",  # noqa: PREFETCH_STRING — org-leg cards (#2837)
            "org_crises__chosen_option",  # noqa: PREFETCH_STRING
            "fealty__liege",  # noqa: PREFETCH_STRING  — this org's liege edge (get_house)
            "vassal_edges__vassal",  # noqa: PREFETCH_STRING  — its direct vassals
            "vacancies",  # noqa: PREFETCH_STRING - open openings (#3648, get_house)
            "observances",  # noqa: PREFETCH_STRING - days of remembrance (#4206, get_house)
        )
        .order_by("id")
    )
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OrganizationFilter

    def get_queryset(self):
        qs = super().get_queryset().filter(covenant__isnull=True)
        if self.request.user.is_staff:
            return qs
        return qs.filter(
            played_by(self.request.user, "memberships__persona__character_sheet"),
            memberships__left_at__isnull=True,
            memberships__exiled_at__isnull=True,
        ).distinct()

    @action(detail=True, methods=[HTTPMethod.POST], url_path="crisis-option")
    def crisis_option(self, request, pk=None):
        """POST /api/societies/organizations/{id}/crisis-option/ (#2238).

        The administrator's judgment call on an open DomainCrisis. Body:
        ``{"crisis": <id>, "option": <id>}``. Acts as whichever of the
        requester's personas holds domain authority (leader rank or the
        domain-steward office) — a 400 with a safe message otherwise.
        """
        from world.scenes.interaction_permissions import get_account_personas  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.societies.houses.crisis_services import (  # noqa: PLC0415
            CrisisServiceError,
            can_judge_crisis,
            choose_crisis_option,
        )
        from world.societies.serializers import (  # noqa: PLC0415
            CrisisOptionInputSerializer,
            _house_open_crises,
        )

        organization = self.get_object()
        ser = CrisisOptionInputSerializer(data=request.data, context={"organization": organization})
        ser.is_valid(raise_exception=True)
        crisis = ser.validated_data["crisis"]
        option = ser.validated_data["option"]

        persona = None
        owned = Persona.objects.filter(pk__in=get_account_personas(request))
        for candidate in owned:
            if can_judge_crisis(candidate, crisis):
                persona = candidate
                break
        if persona is None:
            return Response(
                {"detail": "You do not have authority over this."},
                status=400,
            )
        try:
            choose_crisis_option(crisis, persona, option)
        except CrisisServiceError as exc:
            return Response({"detail": exc.user_message}, status=400)
        return Response({"open_crises": _house_open_crises(organization)})

    @extend_schema(responses=OrgDossierSerializer)
    @action(detail=True, methods=[HTTPMethod.GET])
    def dossier(self, request, pk=None):
        """GET /api/societies/organizations/{id}/dossier/ (#2999).

        The match-review dossier — deliberately readable by ANY authenticated
        player (weighing a match means reviewing RIVAL houses, so this action
        looks the org up directly rather than through the members-only
        queryset). Public facts + covert crises the viewer's org has paid
        spycraft (CrisisIntel) to know.
        """
        from django.shortcuts import get_object_or_404  # noqa: PLC0415

        from world.societies.dossier_services import build_dossier  # noqa: PLC0415
        from world.societies.serializers import OrgDossierSerializer  # noqa: PLC0415

        organization = get_object_or_404(
            Organization.objects.select_related(
                "family", "org_type", "stature__band", "stature__previous_band"
            ),
            pk=pk,
            covenant__isnull=True,
        )
        viewer = self.acting_persona
        payload = build_dossier(organization, viewer=viewer)
        return Response(OrgDossierSerializer(payload).data)

    @extend_schema(responses=PublicFeedItemSerializer(many=True))
    @action(detail=True, methods=[HTTPMethod.GET])
    def feed(self, request, pk=None):
        """The house feed (#1884): recent deeds + revealed scandals of the household."""
        from world.tidings.services import house_feed_for  # noqa: PLC0415

        organization = self.get_object()
        items = house_feed_for(organization)
        return Response(PublicFeedItemSerializer(items, many=True).data)


class ProclamationViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """Public record of proclamations (#2842) + the issue door.

    List/retrieve are public to authenticated players (proclamations are
    public speech by design). ``POST /proclaim/`` issues one as the
    requester's active persona — a plain stance, an org voice, or a domain
    edict enactment (domain + edict_kind).
    """

    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ("org", "stance", "issuer")

    def get_queryset(self):
        from world.societies.models import Proclamation  # noqa: PLC0415

        return Proclamation.objects.select_related(
            "issuer", "stance", "org", "check_outcome"
        ).order_by("-issued_at")

    def get_serializer_class(self):
        from world.societies.serializers import ProclamationSerializer  # noqa: PLC0415

        return ProclamationSerializer

    @action(detail=False, methods=[HTTPMethod.POST], url_path="proclaim")
    def proclaim(self, request):
        """Issue a proclamation (optionally enacting a domain edict).

        Dispatches through ``IssueProclamationAction.run()`` (#3412 slice 3)
        instead of calling the ``proclamations`` service functions directly —
        this is the choke point the offscreen-act gate consults, so a
        captured/unconscious/dead leader is now refused before the service
        layer's own leadership/domain-authority checks ever run.
        """
        from actions.definitions.organizations import IssueProclamationAction  # noqa: PLC0415
        from world.societies.serializers import (  # noqa: PLC0415
            ProclamationCreateSerializer,
            ProclamationSerializer,
        )

        payload = ProclamationCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)
        actor = persona.character_sheet.character
        result = IssueProclamationAction().run(
            actor=actor,
            persona_id=persona.pk,
            stance_id=data.get("stance"),
            prose=data.get("prose", ""),
            org_id=data.get("org"),
            domain_id=data.get("domain"),
            edict_kind_id=data.get("edict_kind"),
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)
        return Response(ProclamationSerializer(result.data["proclamation"]).data, status=201)


class OrganizationMembershipViewSet(viewsets.ReadOnlyModelViewSet):
    """List/retrieve memberships for personas the requester currently plays.

    Covenants (organizations with a related ``covenant`` row) are excluded.
    """

    queryset = (
        OrganizationMembership.objects.select_related("organization", "persona", "rank")
        .filter(organization__covenant__isnull=True)
        .order_by("-joined_date")
    )
    serializer_class = OrganizationMembershipSerializer
    permission_classes = [IsAuthenticated, IsOwnMembership]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OrganizationMembershipFilter

    def get_queryset(self):
        qs = super().get_queryset().filter(organization__covenant__isnull=True)
        if self.request.user.is_staff:
            return qs
        return qs.filter(played_by(self.request.user, "persona__character_sheet"))


class OrganizationReputationViewSet(viewsets.ReadOnlyModelViewSet):
    """List/retrieve org reputations (standing) for personas the requester currently plays.

    Self-only: rows are scoped to personas the requester currently plays.
    """

    queryset = OrganizationReputation.objects.select_related("organization").order_by(
        "organization__name"
    )
    serializer_class = OrganizationReputationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ("organization",)

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.filter(played_by(self.request.user, "persona__character_sheet"))


class OrganizationRankViewSet(viewsets.ReadOnlyModelViewSet):
    """List/retrieve rank ladders for organizations the requester belongs to.

    Covenants (organizations with a related ``covenant`` row) are excluded.
    Staff see all non-covenant rank ladders.
    """

    queryset = OrganizationRank.objects.select_related("organization").order_by("tier")
    serializer_class = OrganizationRankSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OrganizationRankFilter

    def get_queryset(self):
        qs = super().get_queryset().filter(organization__covenant__isnull=True)
        if self.request.user.is_staff:
            return qs
        return qs.filter(
            played_by(self.request.user, "organization__memberships__persona__character_sheet"),
            organization__memberships__left_at__isnull=True,
            organization__memberships__exiled_at__isnull=True,
        ).distinct()


class OrganizationMembershipOfferViewSet(viewsets.ReadOnlyModelViewSet):
    """List/retrieve membership offers visible to the requester.

    Covenants (organizations with a related ``covenant`` row) are excluded.
    """

    queryset = OrganizationMembershipOffer.objects.select_related(
        "organization", "from_persona", "to_persona"
    ).order_by("-created_at")
    serializer_class = OrganizationMembershipOfferSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OrganizationMembershipOfferFilter

    def get_queryset(self):
        qs = super().get_queryset().filter(organization__covenant__isnull=True)
        if self.request.user.is_staff:
            return qs
        user = self.request.user
        owned = qs.filter(played_by(user, "from_persona__character_sheet"))
        received = qs.filter(played_by(user, "to_persona__character_sheet"))
        org_visible = qs.filter(
            played_by(user, "organization__memberships__persona__character_sheet"),
            organization__memberships__left_at__isnull=True,
            organization__memberships__exiled_at__isnull=True,
        )
        visible = (owned | received | org_visible).distinct()
        if self.action != "list":
            return visible
        # Neither an invitation nor an application from across a block or mute is listed for
        # the player who would answer it (#5846).
        pending = OrganizationMembershipOffer.Status.PENDING
        kinds = OrganizationMembershipOffer.Kind
        hidden = closed_waiting_ids(
            (offer.pk, offer.from_persona, offer.to_persona)
            for offer in received.filter(kind=kinds.INVITE, status=pending)
        ) | asks_hidden_from_members(
            (
                (offer.pk, offer.organization_id, offer.from_persona)
                for offer in org_visible.filter(kind=kinds.APPLICATION, status=pending)
            ),
            OrganizationMembership.objects.active()
            .filter(played_by(user, "persona__character_sheet"))
            .select_related("persona"),
        )
        return visible.exclude(pk__in=hidden)

    @action(detail=True, methods=[HTTPMethod.POST])
    def respond(self, request, pk=None) -> Response:
        """Accept or decline a membership offer (#3412 — the Hall).

        Body: ``{"response": "accept"|"decline"}``.

        INVITE offers are directed at a specific persona (``to_persona``): the
        responder must own that persona — mirrors ``OrgInviteHandler`` (telnet
        `accept org`/`decline org`, `offer_handlers.py`), which resolves the
        responding persona from the caller's own identity, not a dispatch-time
        argument. APPLICATION offers have no invitee (the applicant is
        ``from_persona``); the responder must own a persona holding an active,
        invite-authorized membership in the offer's organization — this mirrors
        ``accept_application``/``decline_application``'s own authority check
        (``actor_membership.rank.can_invite``), performed here up front so an
        unauthorized member gets a 403 rather than the service's 400.

        Returns the updated offer (mirrors ``OrgAppealViewSet``'s
        signon/resolve/withdraw actions, which return the updated resource
        rather than an Action-result envelope — there is no ``Action`` here,
        only the raw ``membership_services`` functions per the #3412 brief).
        """
        response_str = request.data.get("response", "")
        response_str = response_str.strip().lower() if isinstance(response_str, str) else ""
        if response_str not in {_OFFER_RESPONSE_ACCEPT, _OFFER_RESPONSE_DECLINE}:
            return Response(
                {"detail": "response must be 'accept' or 'decline'."},
                status=400,
            )

        from world.scenes.interaction_permissions import get_account_personas  # noqa: PLC0415
        from world.societies.exceptions import OrganizationMembershipError  # noqa: PLC0415
        from world.societies.membership_services import (  # noqa: PLC0415
            accept_application,
            accept_invitation,
            decline_application,
            decline_invitation,
        )

        offer = self.get_object()
        owned_persona_ids = get_account_personas(request)

        if offer.kind == OrganizationMembershipOffer.Kind.INVITE:
            if offer.to_persona_id not in owned_persona_ids:
                return Response({"detail": "That offer is not for you."}, status=403)
            actor_persona = offer.to_persona
            handler = (
                accept_invitation if response_str == _OFFER_RESPONSE_ACCEPT else decline_invitation
            )
        else:
            membership = (
                OrganizationMembership.objects.filter(
                    organization_id=offer.organization_id,
                    persona_id__in=owned_persona_ids,
                    left_at__isnull=True,
                    exiled_at__isnull=True,
                    rank__can_invite=True,
                )
                .select_related("persona")
                .first()
            )
            if membership is None:
                return Response(
                    {"detail": "You are not authorized to respond to this offer."},
                    status=403,
                )
            actor_persona = membership.persona
            handler = (
                accept_application
                if response_str == _OFFER_RESPONSE_ACCEPT
                else decline_application
            )

        try:
            handler(offer, actor_persona)
        except OrganizationMembershipError as exc:
            return Response({"detail": exc.user_message}, status=400)

        offer.refresh_from_db()
        return Response(self.get_serializer(offer).data)


class StandingDeclarationViewSet(viewsets.ReadOnlyModelViewSet):
    """List/retrieve leader favor/disfavor declarations (#3290).

    Public read to any authenticated player (spec decision 4) — org politics
    played through declarations are meant to be legible to bystanders, unlike
    the raw ``OrganizationReputation`` value they move (which stays self-only,
    see ``OrganizationReputationViewSet``). Writes never happen here — a
    declaration is minted by ``DeclareStandingAction`` (web + telnet), which
    calls ``world.societies.standing_services.declare_standing``.
    """

    queryset = StandingDeclaration.objects.select_related(
        "organization", "target_persona", "declared_by_persona"
    ).order_by("-created_at")
    serializer_class = StandingDeclarationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = StandingDeclarationFilter

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.filter(organization__covenant__isnull=True)


class OrgAppealViewSet(
    ActingPersonaMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Appeals to organizations (#3293) — list/read + lodge/signon/resolve/withdraw.

    Read is member-gated (mirrors `tasking/views.py`'s `OrgTaskViewSet`):
    visible rows are the organization's active members' + the petitioner's
    own appeals — an org's inbound asks are its own business, not public.
    Lodging, signing on, resolving, and withdrawing all dispatch through the
    matching REGISTRY Action (ADR-0001) — the same seam telnet's `CmdAppeal`
    uses.
    """

    queryset = (
        OrgAppeal.objects.select_related(
            "organization", "petitioner_persona", "resolved_by_persona"
        )
        .prefetch_related("signons__member_persona")  # noqa: PREFETCH_STRING
        .order_by("-created_at")
    )
    serializer_class = OrgAppealSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OrgAppealFilter

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        owned = qs.filter(played_by(user, "petitioner_persona__character_sheet"))
        org_visible = qs.filter(
            played_by(user, "organization__memberships__persona__character_sheet"),
            organization__memberships__left_at__isnull=True,
            organization__memberships__exiled_at__isnull=True,
        )
        visible = (owned | org_visible).distinct()
        if self.action != "list":
            return visible
        # An open appeal from across a block or mute is not listed for that member (#5846).
        memberships = (
            OrganizationMembership.objects.active()
            .filter(played_by(user, "persona__character_sheet"))
            .select_related("persona")
        )
        waiting = OrgAppeal.objects.filter(
            organization_id__in={row.organization_id for row in memberships},
            state=OrgAppealState.OPEN,
        ).select_related("petitioner_persona")
        return visible.exclude(pk__in=appeals_hidden_from_members(waiting, memberships))

    def _refetch(self, appeal: OrgAppeal) -> OrgAppeal:
        """Re-fetch *appeal* dropping any stale ``signons`` prefetch cache.

        ``self.get_object()`` may have prefetched ``signons`` before a mutating
        action created/changed related rows; a plain ``refresh_from_db()``
        would leave that stale cache in place (SharedMemoryModel instances are
        shared — see the idmapper caching notes in `world/CLAUDE.md`), so drop
        it explicitly before re-serializing.
        """
        appeal.refresh_from_db()
        # `_prefetched_objects_cache` is a Django-internal instance attribute only
        # set when prefetch_related actually ran (e.g. never on the `create()`
        # return path, which fetches directly) — read it via __dict__ instead of
        # getattr() so a never-prefetched appeal doesn't need a literal-default
        # fallback (tools/lint_getattr_literal.py).
        cache = appeal.__dict__.get("_prefetched_objects_cache")
        if cache is not None:
            cache.pop("signons", None)
        return appeal

    def create(self, request, *args, **kwargs):
        """Lodge an appeal — dispatched through LodgeAppealAction (ADR-0001)."""
        from actions.registry import get_action  # noqa: PLC0415

        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)

        payload = OrgAppealCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        result = get_action("org_appeal_lodge").run(
            persona.character_sheet.character,
            organization_id=data["organization"].pk,
            title=data["title"],
            body=data["body"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)
        appeal = OrgAppeal.objects.get(pk=result.data["appeal_id"])
        return Response(self.get_serializer(appeal).data, status=201)

    @action(detail=True, methods=[HTTPMethod.POST])
    def signon(self, request, pk=None):
        """A member signs onto this open appeal — SignonAppealAction."""
        from actions.registry import get_action  # noqa: PLC0415

        appeal = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)

        payload = OrgAppealSignonInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        result = get_action("org_appeal_signon").run(
            persona.character_sheet.character,
            appeal_id=appeal.pk,
            note=payload.validated_data["note"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)
        return Response(self.get_serializer(self._refetch(appeal)).data)

    @action(detail=True, methods=[HTTPMethod.POST])
    def resolve(self, request, pk=None):
        """Leadership (or staff) grants/declines this open appeal — ResolveAppealAction."""
        from actions.registry import get_action  # noqa: PLC0415

        appeal = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)

        payload = OrgAppealResolveInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        result = get_action("org_appeal_resolve").run(
            persona.character_sheet.character,
            appeal_id=appeal.pk,
            verdict=data["verdict"],
            answer=data["answer"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)
        return Response(self.get_serializer(self._refetch(appeal)).data)

    @action(detail=True, methods=[HTTPMethod.POST])
    def withdraw(self, request, pk=None):
        """The petitioner withdraws their own open appeal — WithdrawAppealAction."""
        from actions.registry import get_action  # noqa: PLC0415

        appeal = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)

        result = get_action("org_appeal_withdraw").run(
            persona.character_sheet.character,
            appeal_id=appeal.pk,
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)
        return Response(self.get_serializer(self._refetch(appeal)).data)


def _dispatch_rite_of_honors(actor, **kwargs):
    """Dispatch the Rite of Honors ritual through ``PerformRitualAction`` (#3466 Task 9).

    Both telnet (``commands.ritual.CmdRitual``) and web converge on
    ``actions.definitions.ritual.PerformRitualAction`` — this view never calls
    ``world.societies.honors.honor_deed`` directly, mirroring
    ``world.magic.views.RitualPerformView``. Returns the ``ActionResult``; the
    caller maps a failure's ``message`` (already a ``HonorRefused.user_message``,
    per the action's own catch) to HTTP 400. With no rite made it refuses in the words the
    deed page already shows (#5662).
    """
    from actions.definitions.ritual import PerformRitualAction  # noqa: PLC0415
    from actions.types import ActionResult  # noqa: PLC0415
    from world.societies.honors import HONORS_NOT_CONFIGURED, rite_of_honors  # noqa: PLC0415

    ritual = rite_of_honors()
    if ritual is None:
        return ActionResult(success=False, message=HONORS_NOT_CONFIGURED)
    return PerformRitualAction().run(actor, ritual=ritual, **kwargs)


class DeedViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """List/retrieve deeds (``LegendEntry``) + the ``honor`` action (#3466 Task 9).

    Deeds are public legend, like ``ProclamationViewSet`` — any authenticated
    player may read any deed, including one belonging to a persona they do not
    play. ``can_honor`` is scoped to the requester's own active persona via
    ``get_serializer_context``.
    """

    queryset = (
        LegendEntry.objects.filter(is_active=True)
        .select_related("persona", "event")
        .prefetch_related(
            "honors__honorer",  # noqa: PREFETCH_STRING
            "honors__journal_entry",  # noqa: PREFETCH_STRING
        )
        .order_by("-created_at")
    )
    serializer_class = DeedDetailSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = DeedFilter

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["viewer_persona"] = self.acting_persona
        return context

    @action(detail=True, methods=[HTTPMethod.POST])
    def honor(self, request, pk=None):
        """``POST /api/societies/deeds/{id}/honor/`` — amplify this deed.

        Body: ``{journal_title, journal_body}``. The honoree is always this
        deed's own persona — never chosen by the caller, so there is no implicit
        "pick one" selection here.
        """
        deed = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)

        payload = HonorDeedInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        result = _dispatch_rite_of_honors(
            persona.character_sheet.character,
            honoree_persona=deed.persona,
            deed=deed,
            journal_title=data["journal_title"],
            journal_body=data["journal_body"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)

        honor = LegendHonor.objects.select_related("honorer", "journal_entry").get(
            deed_id=deed.pk, honorer=persona
        )
        return Response(LegendHonorSerializer(honor).data, status=201)


class LegendEventViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """List/retrieve legend events + the ``establish`` action (#3466 Task 9).

    Public read, like ``DeedViewSet`` — an event is the shared anchor a deed's
    honor ceiling is measured against, and browsing it is how the React deed page
    finds an event to establish a new deed under.
    """

    queryset = LegendEvent.objects.select_related("source_type", "scene", "story").order_by(
        "-created_at"
    )
    serializer_class = LegendEventSummarySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SocietiesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = LegendEventFilter

    @action(detail=True, methods=[HTTPMethod.POST])
    def establish(self, request, pk=None):
        """``POST /api/societies/events/{id}/establish/`` — mint a fresh deed.

        Body: ``{honoree_persona, deed_title, journal_title, journal_body}``.
        ``honoree_persona`` must be given explicitly — establishing never picks
        a default participant.
        """
        event = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _NO_ACTIVE_PERSONA_MESSAGE}, status=400)

        payload = EstablishDeedInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        result = _dispatch_rite_of_honors(
            persona.character_sheet.character,
            honoree_persona=data["honoree_persona"],
            event=event,
            deed_title=data["deed_title"],
            journal_title=data["journal_title"],
            journal_body=data["journal_body"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=400)

        honor = (
            LegendHonor.objects.select_related("honorer", "journal_entry")
            .filter(deed__event_id=event.pk, honorer=persona, established_deed=True)
            .order_by("-created_at")
            .first()
        )
        return Response(LegendHonorSerializer(honor).data, status=201)
