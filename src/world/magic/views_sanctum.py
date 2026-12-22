"""Sanctum API views (Plan 4 §F).

Lean MVP surface: list "my Sanctums" (sanctums I own + sanctums I've
woven into) and POST actions for Homecoming / Purging / Weave / Sever /
Install / Dissolve / Absorb.  All write endpoints converge on
``action.run()`` via the seven Actions in
``actions/definitions/sanctum.py`` (#1497).
"""

from __future__ import annotations

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from actions.definitions.sanctum import (
    SanctumAbsorbAction,
    SanctumDissolveAction,
    SanctumHomecomingAction,
    SanctumInstallAction,
    SanctumPurgingAction,
    SanctumSeverAction,
    SanctumWeaveAction,
)
from web.api.mixins import ActingPersonaMixin
from world.magic.constants import TargetKind
from world.magic.models import Resonance, SanctumDetails, Thread
from world.magic.serializers_sanctum import (
    HomecomingActionSerializer,
    PurgingActionSerializer,
    SanctifyActionSerializer,
    SanctumDetailsSerializer,
    SanctumThreadSerializer,
    WeaveActionSerializer,
)

#: Error detail returned when the request has no active character to act as.
NO_ACTIVE_CHARACTER_DETAIL = "No active character."


class SanctumViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """Read + action endpoints for the player's Sanctum surface.

    `list` returns Sanctums the user has standing in (owns or has woven
    into). `retrieve` is gated by the same standing check. POST actions
    delegate to the seven Actions in ``actions/definitions/sanctum.py``;
    ``ActionResult`` fields map 1:1 to the existing response bodies so the
    contract is preserved (#1497).
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = SanctumDetailsSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = "feature_instance_id"
    lookup_value_regex = r"\d+"

    def get_serializer_context(self):
        """Resolve the viewer's CharacterSheet once per request.

        Without this, every serialized row re-reads the selected character inside
        ``SanctumDetailsSerializer._viewer_character_sheet``. With this,
        the serializer reads it from context for free.
        """
        ctx = super().get_serializer_context()
        request = self.request
        if request is not None and request.user.is_authenticated:
            persona = self.acting_persona
            ctx["viewer_character_sheet"] = persona.character_sheet if persona else None
        return ctx

    def get_queryset(self):
        persona = self.acting_persona
        if persona is None:
            msg = "You must have an active roster entry to act on Sanctums."
            raise DRFValidationError(msg)
        woven_sanctum_ids = Thread.objects.filter(
            owner=persona.character_sheet,
            target_kind=TargetKind.SANCTUM,
            retired_at__isnull=True,
        ).values_list("target_sanctum_details_id", flat=True)
        # Owned Sanctums: traverse LocationOwnership for the room. Persona-scoped
        # so alt-persona separation holds (see feedback_account_fk_wrong_for_ic_items).
        from world.locations.models import LocationOwnership  # noqa: PLC0415

        owned_room_ids = LocationOwnership.objects.filter(
            holder_persona=persona,
            ended_at__isnull=True,
        ).values_list("room_profile_id", flat=True)
        return (
            SanctumDetails.objects.select_related(
                "feature_instance__room_profile",
                "resonance_type",
            )
            .filter(
                Q(feature_instance_id__in=woven_sanctum_ids)
                | Q(feature_instance__room_profile_id__in=owned_room_ids)
            )
            .filter(feature_instance__dissolved_at__isnull=True)
            .distinct()
        )

    # ------------------------------------------------------------------
    # Write endpoints — converge on action.run()
    # ------------------------------------------------------------------
    # The acting character is ``self.acting_persona`` (``ActingPersonaMixin``).

    @action(detail=True, methods=["post"], url_path="homecoming")
    def homecoming(self, request, feature_instance_id=None):
        sanctum = self.get_object()
        serializer = HomecomingActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        result = SanctumHomecomingAction().run(
            actor=actor,
            sanctum=sanctum,
            resonance_sacrificed=serializer.validated_data["resonance_sacrificed"],
            narrative_text=serializer.validated_data.get("narrative_text", ""),
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=True, methods=["post"], url_path="purging")
    def purging(self, request, feature_instance_id=None):
        sanctum = self.get_object()
        serializer = PurgingActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        new_resonance = get_object_or_404(
            Resonance, pk=serializer.validated_data["new_resonance_id"]
        )
        result = SanctumPurgingAction().run(
            actor=actor,
            sanctum=sanctum,
            new_resonance=new_resonance,
            resonance_sacrificed=serializer.validated_data["resonance_sacrificed"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=True, methods=["post"], url_path="weave")
    def weave(self, request, feature_instance_id=None):
        sanctum = self.get_object()
        serializer = WeaveActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        result = SanctumWeaveAction().run(
            actor=actor,
            sanctum=sanctum,
            slot_kind=serializer.validated_data["slot_kind"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        thread = Thread.objects.get(pk=result.data["thread_id"])
        return Response(SanctumThreadSerializer(thread).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="install")
    def install(self, request):
        """Sanctification entry point — ``POST /api/magic/sanctums/install/``.

        Body: ``{ room_profile_id, resonance_type_id, owner_mode, components }``.
        ``components`` is an optional list of the caller's own ``ItemInstance``
        pks (the Sanctification Ritual's touchstone/reagent
        ``RitualComponentRequirement`` rows, #707) — explicit selection.
        Ownership is checked here (against ``actor.sheet_data``, the same
        puppet-resolved actor every other check in this view trusts) rather
        than in the serializer, since the serializer has no reliable way to
        resolve "the actor for this specific request".
        Wraps :class:`actions.definitions.sanctum.SanctumInstallAction`
        — action does the heavy validation (room ownership, leader
        standing, physical presence, partial-unique race window). Returns
        the new SanctumDetails on success.
        """
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415

        serializer = SanctifyActionSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        components: list = serializer.validated_data.get("components", [])
        if components:
            not_owned = [
                inst.pk
                for inst in components
                if inst.holder_character_sheet_id != actor.sheet_data.pk
            ]
            if not_owned:
                return Response(
                    {"detail": f"ItemInstance(s) not in your inventory: {sorted(not_owned)}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        room_profile = get_object_or_404(
            RoomProfile, pk=serializer.validated_data["room_profile_id"]
        )
        resonance = get_object_or_404(Resonance, pk=serializer.validated_data["resonance_type_id"])
        result = SanctumInstallAction().run(
            actor=actor,
            room_profile=room_profile,
            resonance=resonance,
            owner_mode=serializer.validated_data["owner_mode"],
            components_provided=components,
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        if result.data["fizzled"]:
            return Response(result.data, status=status.HTTP_200_OK)
        sanctum = SanctumDetails.objects.get(pk=result.data["sanctum_id"])
        return Response(
            {
                **SanctumDetailsSerializer(sanctum, context=self.get_serializer_context()).data,
                "fizzled": False,
                "success_level": result.data["success_level"],
                "tier": result.data["tier"],
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="dissolve")
    def dissolve(self, request, feature_instance_id=None):
        """Ritual of Dissolution — ``POST /api/magic/sanctums/{id}/dissolve/``.

        Wraps :class:`actions.definitions.sanctum.SanctumDissolveAction`.
        Action enforces physical presence; tiered check determines
        recovery fraction. Returns the dissolution outcome.
        """
        sanctum = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        result = SanctumDissolveAction().run(actor=actor, sanctum=sanctum)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=True, methods=["post"], url_path="absorb")
    def absorb(self, request, feature_instance_id=None):
        sanctum = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        result = SanctumAbsorbAction().run(actor=actor, sanctum=sanctum)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result.data)

    @action(detail=True, methods=["post"], url_path="sever/(?P<thread_id>[0-9]+)")
    def sever(self, request, feature_instance_id=None, thread_id=None):
        sanctum = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )
        actor = persona.character_sheet.character
        thread = get_object_or_404(
            Thread,
            pk=thread_id,
            target_sanctum_details=sanctum,
            owner=actor.sheet_data,
            target_kind=TargetKind.SANCTUM,
        )
        result = SanctumSeverAction().run(actor=actor, thread=thread)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)
