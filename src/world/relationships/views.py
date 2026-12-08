"""API views for the relationships system (#3957)."""

from __future__ import annotations

from typing import Any

from django.db.models import Prefetch
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ReadOnlyModelViewSet

from world.mechanics.models import ModifierTarget
from world.relationships.constants import TieAudience
from world.relationships.faces import face_is_known
from world.relationships.filters import RelationshipCapstoneFilter
from world.relationships.models import (
    CharacterRelationship,
    RelationshipCapstone,
    RelationshipCondition,
    RelationshipLabel,
    RelationshipType,
)
from world.relationships.reads import (
    build_tie_page,
    entry_id_for,
    resolve_viewer_sheet,
    third_party_can_see,
    tie_audience,
    tie_stream,
)
from world.relationships.serializers import (
    AdvanceWriteSerializer,
    AllocationWriteSerializer,
    AwarenessWriteSerializer,
    DeclareWriteSerializer,
    LabelWriteSerializer,
    RelationshipCapstoneSerializer,
    RelationshipConditionSerializer,
    RelationshipTypeSerializer,
    ShiftWriteSerializer,
    SummaryWriteSerializer,
    TieSerializer,
    TieStreamItemSerializer,
    TieWriteResultSerializer,
)

NO_ACTIVE_CHARACTER_MESSAGE = "No active character."


def _ap_pools_for(sheet_ids: set[int]) -> dict[int, dict[str, int]]:
    """Each owner's weekly AP purse, keyed by CharacterSheet pk (#3957).

    ``total`` is the week's AP budget and ``remaining`` is what is left of it after EVERY
    standing weekly commitment the character has made — tie allocations and training
    allocations alike, because both are spent from the one ``ActionPointPool`` at the
    weekly turn (#3957 final review: the line used to read the pool's live balance against
    its maximum, which let "31 / 40" sit above allocations already promising 80).

    Keyed and batched rather than read off ``side.source`` per row: ``list`` pages over
    every side of every character the ACCOUNT plays, so the loop is over distinct owners
    (one, in practice) and never over ties. The pool row is still what makes a purse
    exist — a character with no pool has no AP economy to show — but its columns no
    longer answer the budget question.
    """
    from django.db.models import Sum  # noqa: PLC0415

    from world.action_points.models import ActionPointConfig, ActionPointPool  # noqa: PLC0415
    from world.relationships.models import RelationshipAllocation  # noqa: PLC0415
    from world.skills.models import TrainingAllocation  # noqa: PLC0415

    owner_ids = set(
        ActionPointPool.objects.filter(character_id__in=sheet_ids).values_list(
            "character_id", flat=True
        )
    )
    if not owner_ids:
        return {}
    budget = ActionPointConfig.get_weekly_regen()
    committed: dict[int, int] = dict.fromkeys(owner_ids, 0)
    tie_rows = (
        RelationshipAllocation.objects.filter(relationship__source_id__in=owner_ids)
        .values("relationship__source_id")
        .annotate(total=Sum("ap_amount"))
    )
    for row in tie_rows:
        committed[row["relationship__source_id"]] += row["total"] or 0
    training_rows = (
        TrainingAllocation.objects.filter(character_id__in=owner_ids)
        .values("character_id")
        .annotate(total=Sum("ap_amount"))
    )
    for row in training_rows:
        committed[row["character_id"]] += row["total"] or 0
    return {
        owner_id: {"remaining": max(budget - spoken_for, 0), "total": budget}
        for owner_id, spoken_for in committed.items()
    }


class RelationshipConditionViewSet(ReadOnlyModelViewSet):
    """List and retrieve relationship conditions."""

    queryset = RelationshipCondition.objects.prefetch_related(
        Prefetch(
            "gates_modifiers",
            queryset=ModifierTarget.objects.all(),
            to_attr="cached_gates_modifiers",
        ),
    )
    serializer_class = RelationshipConditionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


class RelationshipTypeViewSet(ReadOnlyModelViewSet):
    """List and retrieve the catalogue of tie types (#3957)."""

    queryset = RelationshipType.objects.select_related("counterpart")
    serializer_class = RelationshipTypeSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["family", "valence"]


class RelationshipCapstoneViewSet(ReadOnlyModelViewSet):
    """Read-only ViewSet exposing the caller's RelationshipCapstone rows (#3957).

    Used by the frontend to populate the Soul Tether ritual perform form's
    capstone picker. The ``?other_character_sheet_id=`` filter narrows to
    capstones whose parent relationship involves a specific target character.
    """

    serializer_class = RelationshipCapstoneSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = PageNumberPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = RelationshipCapstoneFilter

    def get_queryset(self):  # type: ignore[override]
        """Return capstones authored on relationships the caller's sheets source.

        Numeric relationship state is author-private: scoped to rows whose parent
        side's ``source`` belongs to one of the caller's own characters, via a
        current (``end_date__isnull=True``) ``RosterTenure`` join (mirrors
        ``CharacterRelationshipViewSet.get_queryset``).
        """
        user = self.request.user
        return (
            RelationshipCapstone.objects.filter(
                relationship__source__roster_entry__tenures__player_data__account=user,
                relationship__source__roster_entry__tenures__end_date__isnull=True,
            )
            .select_related("journal_entry", "relationship")
            .distinct()
        )


class CharacterRelationshipViewSet(GenericViewSet):
    """One tie per audience: list is the caller's own sides; retrieve shapes by viewer (#3957).

    ``list`` and ``retrieve`` both emit ``TieSerializer`` rows built by
    ``reads.build_tie_page`` (batched even for ``retrieve``'s one-row page — same query cost,
    one shared implementation), but from different starting points: ``list`` scopes to the
    caller's own outbound sides (always audience OWNER — it's only ever the caller's own
    data), while ``retrieve`` accepts any pk and computes the viewer's actual audience,
    404ing for a third party with no public label, and for anyone but the owner/staff on a
    companion-target side (no second player to name on a public card). The seven POST
    actions converge on ``actions.definitions.relationships`` — the one seam telnet and the
    web share (``action.run()``).
    """

    permission_classes = [IsAuthenticated]
    serializer_class = TieSerializer
    filter_backends = [DjangoFilterBackend]
    # By face, never by character: ``?target=<sheet>`` would say who a mask is (#5403).
    # ``source`` is safe: the list holds only the caller's own sides.
    filterset_fields = ["source", "is_soul_tether", "target_persona", "target_companion"]

    # drf-spectacular sets this to True on the view instance while generating the
    # schema. Declaring the default here keeps get_queryset's guard a plain attribute
    # read rather than a getattr with a literal name (see the same guard on
    # ConsequenceOutcomeViewSet / GiftViewSet).
    swagger_fake_view = False

    def get_queryset(self):
        """Own sides only: a tenure join on ``source``, mirroring the capstone viewset.

        drf-spectacular introspects the filterset by calling ``get_queryset()`` with an
        anonymous dummy request; without this guard the user-filter would explode
        during schema generation. select_related/prefetch here is what makes ``list``'s
        page a fixed query count rather than one label/allocation/thread lookup per row.
        """
        if self.swagger_fake_view:
            return CharacterRelationship.objects.none()
        user = self.request.user
        return (
            CharacterRelationship.objects.filter(
                source__roster_entry__tenures__player_data__account=user,
                source__roster_entry__tenures__end_date__isnull=True,
            )
            .distinct()
            .select_related(
                "source",
                "source_persona",
                "target",
                "target_persona",
                "target__roster_entry",
                "target_companion",
                "allocation",
            )
            .prefetch_related(
                # Why this is suppressed (#3957 review): a Prefetch without to_attr writes
                # _prefetched_objects_cache["labels"] onto an idmapper-shared side exactly
                # as a bare string does. Contained because every reader re-prefetches on
                # the queryset it reads from; never read .labels.all() off a side this
                # queryset did not load.
                Prefetch(  # noqa: PREFETCH_STRING - re-prefetched on every queryset that reads it
                    "labels",
                    queryset=RelationshipLabel.objects.select_related(
                        "type", "type__counterpart", "replaced__type", "declared_by_tenure"
                    ).order_by("since"),
                )
            )
        )

    @extend_schema(responses=TieSerializer)
    def list(self, request):
        """The caller's own outbound sides, always shaped as their OWNER view."""
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        sides = list(page if page is not None else queryset)
        rows = build_tie_page(
            sides, viewer_sheet=None, is_staff=False, force_audience=TieAudience.OWNER
        )
        # Every row here came through ``get_queryset``'s tenure join on ``source``, so
        # each one is by construction a side of the caller's own.
        pools = _ap_pools_for({side.source_id for side in sides})
        data = [
            self._row_to_payload(
                row,
                viewer_sheet=row["side"].source,
                is_own_side=True,
                ap_pool=pools.get(row["side"].source_id),
            )
            for row in rows
        ]
        serializer = TieSerializer(data, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    @extend_schema(responses=TieSerializer)
    def retrieve(self, request, pk=None):
        """One side of a tie, shaped for whoever is asking.

        Bypasses ``get_queryset()`` (own-sides-only) deliberately: any authenticated
        viewer may look up any side by pk, and ``tie_audience`` + ``third_party_can_see``
        decide what comes back — a third party with no open Public label gets a 404, not
        a 403, so a tie's mere existence is never leaked. A companion-target side 404s for
        anyone but the owner or staff, regardless of label visibility.
        """
        side = (
            CharacterRelationship.objects.select_related(
                "source",
                "source_persona",
                "target",
                "target_persona",
                "target_companion",
                "allocation",
            )
            .prefetch_related(
                # Why this is suppressed (#3957 review): a Prefetch without to_attr writes
                # _prefetched_objects_cache["labels"] onto an idmapper-shared side exactly
                # as a bare string does. Contained because every reader re-prefetches on
                # the queryset it reads from; never read .labels.all() off a side this
                # queryset did not load.
                Prefetch(  # noqa: PREFETCH_STRING - re-prefetched on every queryset that reads it
                    "labels",
                    queryset=RelationshipLabel.objects.select_related(
                        "type", "type__counterpart", "replaced__type", "declared_by_tenure"
                    ).order_by("since"),
                )
            )
            .filter(pk=pk)
            .first()
        )
        if side is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        viewer_sheet = resolve_viewer_sheet(request)
        is_staff = bool(request.user.is_staff)
        audience = tie_audience(side, viewer_sheet, is_staff)
        if audience == TieAudience.THIRD_PARTY and not third_party_can_see(side):
            return Response(status=status.HTTP_404_NOT_FOUND)
        if side.target_companion_id is not None and audience not in (
            TieAudience.OWNER,
            TieAudience.STAFF,
        ):
            return Response(status=status.HTTP_404_NOT_FOUND)
        row = build_tie_page(
            [side], viewer_sheet=viewer_sheet, is_staff=is_staff, force_audience=audience
        )[0]
        is_own_side = viewer_sheet is not None and side.source_id == viewer_sheet.pk
        pools = _ap_pools_for({side.source_id}) if is_own_side else {}
        payload = self._row_to_payload(
            row,
            viewer_sheet=viewer_sheet,
            is_staff=is_staff,
            is_own_side=is_own_side,
            ap_pool=pools.get(side.source_id),
        )
        return Response(TieSerializer(payload).data)

    @extend_schema(responses=TieStreamItemSerializer(many=True))
    @action(detail=True, methods=["get"], pagination_class=None)
    def stream(self, request, pk=None):
        """Journal entries and shared scenes between the two sides, viewer-filtered."""
        side = (
            CharacterRelationship.objects.select_related(
                "source", "source_persona", "target", "target_persona"
            )
            .filter(pk=pk)
            .first()
        )
        if side is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        viewer_sheet = resolve_viewer_sheet(request)
        is_staff = bool(request.user.is_staff)
        audience = tie_audience(side, viewer_sheet, is_staff)
        if audience == TieAudience.THIRD_PARTY and not third_party_can_see(side):
            return Response(status=status.HTTP_404_NOT_FOUND)
        if side.target_companion_id is not None and audience not in (
            TieAudience.OWNER,
            TieAudience.STAFF,
        ):
            return Response(status=status.HTTP_404_NOT_FOUND)
        items = tie_stream(side, viewer_sheet, is_staff, account=request.user)
        return Response(TieStreamItemSerializer(items, many=True).data)

    # -- shared read-side plumbing ------------------------------------------------

    def _row_to_payload(
        self,
        row: dict[str, Any],
        *,
        viewer_sheet: Any,
        is_own_side: bool,
        is_staff: bool = False,
        ap_pool: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """A ``build_tie_page`` row plus the side's own scalars, in ``TieSerializer``'s shape.

        ``is_own_side`` is passed rather than derived here: ``list`` already knows it is
        True for every row it builds (its queryset is a tenure join on ``source``) and
        would otherwise have to resolve a viewer sheet it never needs.

        ``ap_pool`` is passed in for the same reason and for one more: it is fetched once
        per request by the caller (ADR-0260 leaves a view nowhere to memoise it), so a
        page of ties costs one pool lookup rather than one per row. A caller that passes
        nothing sends null, which is the right answer for anyone but the side's owner.
        """
        side = row["side"]
        holder_known = is_own_side or face_is_known(
            side.source_persona, viewer_sheet=viewer_sheet, is_staff=is_staff
        )
        target_known = face_is_known(
            side.target_persona, viewer_sheet=viewer_sheet, is_staff=is_staff
        )
        return {
            "id": side.pk,
            "source": side.source_id if holder_known else None,
            "target": side.target_id if target_known else None,
            "target_persona": side.target_persona_id,
            "target_companion": side.target_companion_id,
            "target_name": side.target_name,
            "other_sheet_id": side.target_id if target_known else None,
            "other_entry_id": entry_id_for(side.target) if target_known else None,
            "audience": row["audience"],
            "is_own_side": is_own_side,
            "labels": row["labels"],
            "depth": row["depth"],
            "next_tier_threshold": row["next_tier_threshold"],
            "breakdown": row["breakdown"],
            "summary": side.summary,
            "ap_this_week": row["ap_this_week"],
            "ap_pool": ap_pool if is_own_side else None,
            "thread": row["thread"],
            "is_soul_tether": side.is_soul_tether,
        }

    # -- write plumbing -------------------------------------------------------------

    def _resolve_actor(self, request):
        """Return the caller's selected character if they own its sheet."""
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from web.api.permissions import account_may_play  # noqa: PLC0415
        from world.roster.services.selection import character_for_request  # noqa: PLC0415

        actor = character_for_request(request, entry_id=None)
        if actor is None:
            return None, NO_ACTIVE_CHARACTER_MESSAGE
        try:
            sheet = actor.sheet_data
        except ObjectDoesNotExist:
            return None, NO_ACTIVE_CHARACTER_MESSAGE
        # The current tenure, not a live login: ``db_account`` is None when logged out (#5288).
        if not account_may_play(request.user, sheet.pk):
            return None, NO_ACTIVE_CHARACTER_MESSAGE
        return actor, ""

    def _resolve_target_companion(self, target_companion_id: int):
        """Resolve a bonded, unreleased Companion by pk, or None (#3575)."""
        from world.companions.models import Companion  # noqa: PLC0415

        return (
            Companion.objects.filter(pk=target_companion_id, released_at__isnull=True)
            .select_related("owner")
            .first()
        )

    def _resolve_target(self, actor: Any, data: dict) -> tuple[dict[str, Any], Response | None]:
        """The action's target kwargs for a write, or ``({}, error_response)``."""
        from world.scenes.known_faces import known_persona  # noqa: PLC0415

        if data.get("relationship_id") is not None:
            side = CharacterRelationship.objects.filter(
                pk=data["relationship_id"], source_id=actor.sheet_data.pk
            ).first()
            if side is None:
                return {}, self._error_response("Target persona not found.")
            return {"side": side}, None
        if data.get("target_persona_id") is not None:
            persona = known_persona(data["target_persona_id"])
            if persona is None:
                return {}, self._error_response("Target persona not found.")
            return {"target_persona": persona}, None
        companion = self._resolve_target_companion(data["target_companion_id"])
        if companion is None:
            return {}, self._error_response("Target companion not found.")
        return {"target_companion": companion}, None

    def _resolve_label(self, label_id: int):
        return (
            RelationshipLabel.objects.select_related("relationship", "type")
            .filter(pk=label_id)
            .first()
        )

    def _error_response(self, message: str) -> Response:
        return Response(
            {"success": False, "message": message, "data": {}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    def _result_response(self, result) -> Response:
        if not result.success:
            return self._error_response(result.message)
        return Response(
            {"success": True, "message": result.message, "data": result.data or {}},
            status=status.HTTP_200_OK,
        )

    def _validation_error_response(self, serializer) -> Response:
        """Wrap DRF's field-dict validation errors into the same honest write shape (#3957
        review) — a caller reads one ``message``, not a per-field error tree.
        """
        first_field_errors = next(iter(serializer.errors.values()))
        return self._error_response(str(first_field_errors[0]))

    @extend_schema(request=DeclareWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def declare(self, request):
        """Name a type on the caller's side of a tie (#3957)."""
        from actions.definitions.relationships import DeclareLabelAction  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = DeclareWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        target, err = self._resolve_target(actor, data)
        if err is not None:
            return err
        rel_type = RelationshipType.objects.filter(pk=data["type_id"]).first()
        if rel_type is None:
            return self._error_response("Unknown type.")
        result = DeclareLabelAction().run(
            actor=actor,
            **target,
            type=rel_type,
            awareness=data["awareness"],
        )
        return self._result_response(result)

    @extend_schema(request=ShiftWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def shift(self, request):
        """Change one label into another (#3957)."""
        from actions.definitions.relationships import ShiftLabelAction  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = ShiftWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        label = self._resolve_label(data["label_id"])
        if label is None:
            return self._error_response("Label not found.")
        new_type = RelationshipType.objects.filter(pk=data["new_type_id"]).first()
        if new_type is None:
            return self._error_response("Unknown type.")
        result = ShiftLabelAction().run(
            actor=actor, label=label, new_type=new_type, note=data.get("note", "")
        )
        return self._result_response(result)

    @extend_schema(request=LabelWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def end(self, request):
        """End an open label; it shows as former from then on (#3957)."""
        from actions.definitions.relationships import EndLabelAction  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = LabelWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        label = self._resolve_label(data["label_id"])
        if label is None:
            return self._error_response("Label not found.")
        result = EndLabelAction().run(actor=actor, label=label)
        return self._result_response(result)

    @extend_schema(request=AwarenessWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def awareness(self, request):
        """Move a label's awareness forward (#3957)."""
        from actions.definitions.relationships import AdvanceLabelAwarenessAction  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = AwarenessWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        label = self._resolve_label(data["label_id"])
        if label is None:
            return self._error_response("Label not found.")
        result = AdvanceLabelAwarenessAction().run(
            actor=actor, label=label, awareness=data["awareness"]
        )
        return self._result_response(result)

    @extend_schema(request=AllocationWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def allocation(self, request):
        """Set this week's AP toward one side of a tie (#3957)."""
        from actions.definitions.relationships import SetTieAllocationAction  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = AllocationWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        target, err = self._resolve_target(actor, data)
        if err is not None:
            return err
        result = SetTieAllocationAction().run(
            actor=actor,
            **target,
            ap_amount=data["ap_amount"],
        )
        return self._result_response(result)

    @extend_schema(request=AdvanceWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def advance(self, request):
        """Claim the next tier with a capstone journal entry and XP (#3957)."""
        from actions.definitions.relationships import AdvanceRelationshipTierAction  # noqa: PLC0415
        from world.journals.models import JournalEntry  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = AdvanceWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        target, err = self._resolve_target(actor, data)
        if err is not None:
            return err
        entry = JournalEntry.objects.filter(pk=data["journal_entry_id"]).first()
        if entry is None:
            return self._error_response("Entry not found.")
        target.pop("target_companion", None)
        result = AdvanceRelationshipTierAction().run(actor=actor, **target, journal_entry=entry)
        return self._result_response(result)

    @extend_schema(request=SummaryWriteSerializer, responses=TieWriteResultSerializer)
    @action(detail=False, methods=["post"])
    def summary(self, request):
        """Set the player's own paragraph on one side of a tie (#3957)."""
        from actions.definitions.relationships import SetTieSummaryAction  # noqa: PLC0415

        actor, error = self._resolve_actor(request)
        if actor is None:
            return self._error_response(error)
        serializer = SummaryWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return self._validation_error_response(serializer)
        data = serializer.validated_data
        target, err = self._resolve_target(actor, data)
        if err is not None:
            return err
        result = SetTieSummaryAction().run(
            actor=actor,
            **target,
            summary=data["summary"],
        )
        return self._result_response(result)
