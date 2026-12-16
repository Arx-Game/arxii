"""
API views for progression endpoints.

Note: This module uses a custom APIView rather than ViewSet because it aggregates
data from multiple models (XP, Kudos, transactions) into a single dashboard response.
Converting to ViewSet pattern would require going through Account with complex
nested serializers, which would be more complex without clear benefit for this
read-only dashboard endpoint.
"""

from http import HTTPMethod
from typing import Any, cast

from drf_spectacular.utils import extend_schema
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import BaseFilterBackend
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from actions.constants import ActionBackend
from actions.definitions.progression_rewards import (
    ClaimKudosAction,
    ClaimRandomSceneAction,
    ClearPathIntentAction,
    NominateAction,
    RerollRandomSceneAction,
    SelectPathAction,
    SetPathIntentAction,
    WithdrawNominationAction,
)
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from web.api.mixins import CharacterContextMixin
from world.character_sheets.models import CharacterSheet
from world.classes.serializers import PathListSerializer
from world.game_clock.week_services import get_current_game_week
from world.magic.services.threads import near_xp_lock_threads
from world.progression.models import (
    ExperiencePointsData,
    KudosClaimCategory,
    KudosPointsData,
    KudosTransaction,
    Nomination,
    PathIntent,
    RandomSceneTarget,
    XPTransaction,
)
from world.progression.selectors import current_path_for_character, next_path_options
from world.progression.serializers import (
    AccountProgressionSerializer,
    InitialPathOptionsSerializer,
    NominateSerializer,
    NominationSerializer,
    PathIntentDeclareSerializer,
    PathIntentSerializer,
    PathOptionsSerializer,
    RandomSceneTargetSerializer,
    SelectPathSerializer,
)
from world.progression.serializers.durance import (
    DuranceConveneResponseSerializer,
    DuranceStatusSerializer,
)
from world.progression.serializers.unlocks import (
    ProgressionUnlockItemSerializer,
    PurchaseUnlockResponseSerializer,
    PurchaseUnlockSerializer,
)
from world.progression.services.nominations import nominations_by_account
from world.progression.services.spends import get_available_unlocks_for_character
from world.roster.models import RosterEntry
from world.skills.services import skills_at_boundary
from world.species.language_progression import languages_at_lock
from world.stories.pagination import StandardResultsSetPagination

# Default and maximum transaction limit for pagination
DEFAULT_TRANSACTION_LIMIT = 50
MAX_TRANSACTION_LIMIT = 200

# Repeated 404 detail message, extracted to satisfy S1192.
NO_CHARACTER_FOUND_MESSAGE = "No character found."

# Repeated 400 detail message when no active character can act, extracted to satisfy S1192.
NO_ACTIVE_CHARACTER_MESSAGE = "No active character to act as."


class TransactionPagination(LimitOffsetPagination):
    """Pagination for progression transaction lists."""

    default_limit = DEFAULT_TRANSACTION_LIMIT
    max_limit = MAX_TRANSACTION_LIMIT


def _build_progression_response(request: Request) -> Response:
    """Build the standard account progression response."""
    account = request.user

    paginator = TransactionPagination()
    limit = paginator.get_limit(request) or DEFAULT_TRANSACTION_LIMIT
    offset = paginator.get_offset(request)

    xp_data = ExperiencePointsData.objects.filter(account=account).first()
    kudos_data = KudosPointsData.objects.filter(account=account).first()

    xp_transactions = (
        XPTransaction.objects.filter(account=account)
        .select_related("character")
        .order_by("-transaction_date")[offset : offset + limit]
    )

    kudos_transactions = (
        KudosTransaction.objects.filter(account=account)
        .select_related("source_category", "claim_category", "awarded_by")
        .order_by("-transaction_date")[offset : offset + limit]
    )

    claim_categories = KudosClaimCategory.objects.filter(is_active=True)

    data = {
        "xp": xp_data,
        "kudos": kudos_data,
        "xp_transactions": xp_transactions,
        "kudos_transactions": kudos_transactions,
        "claim_categories": claim_categories,
    }

    serializer = AccountProgressionSerializer(data)
    return Response(serializer.data)


def _actor_for_account(account: AccountDB) -> ObjectDB | None:
    """Resolve a representative actor character for an account-level reward action.

    The action resolves the account straight back via get_account_for_character,
    so any of the account's active characters yields the same account. Returns
    None when the account has no active character.
    """
    entry = RosterEntry.objects.for_account(account).first()
    return entry.character_sheet.character if entry else None


class AccountProgressionView(APIView):
    """
    Get the current user's progression data (XP and Kudos).

    Returns XP balance, Kudos balance, recent transactions, and claim options.

    Query Parameters:
        limit (int): Maximum number of transactions to return per type.
                     Default: 50, Max: 200
        offset (int): Number of transactions to skip (for pagination).
                      Default: 0
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Return current user's XP and Kudos data (read-only)."""
        return _build_progression_response(request)


class ClaimKudosView(APIView):
    """
    Claim kudos and convert to XP.

    POST body: { "claim_category_id": int, "amount": int }
    Returns: Updated account progression data.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        """Claim kudos for XP conversion."""
        claim_category_id = request.data.get("claim_category_id")
        amount = request.data.get("amount")

        if claim_category_id is None or amount is None:
            return Response(
                {"detail": "claim_category_id and amount are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            amount = int(amount)
        except (TypeError, ValueError):
            return Response(
                {"detail": "amount must be an integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            claim_category = KudosClaimCategory.objects.get(
                id=claim_category_id,
                is_active=True,
            )
        except KudosClaimCategory.DoesNotExist:
            return Response(
                {"detail": "Invalid or inactive claim category."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        account = cast(AccountDB, request.user)
        actor = _actor_for_account(account)
        if actor is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = ClaimKudosAction().run(
            actor=actor, claim_category_id=claim_category.pk, amount=amount
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return _build_progression_response(request)


# --- Voting views ---


class NominationViewSet(
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Nominations for good RP (#3738): the nominator's own side only.

    POST /nominations/ — nominate the writer of a pose or journal entry
    DELETE /nominations/<id>/ — withdraw this week's citation
    GET /nominations/ — the requesting account's own nominations this week

    There is deliberately no read of nominations received, no count and no
    budget: a nominee learns only the settled XP at week's end.
    """

    pagination_class = None  # a week's own nominations: a short list (ADR-0138)

    serializer_class = NominationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self) -> Any:
        """The requesting account's unprocessed nominations this week."""
        return nominations_by_account(cast(AccountDB, self.request.user))

    def create(self, request: Request) -> Response:
        """Nominate the writer of a piece of this week's prose."""
        serializer = NominateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_type = serializer.validated_data["target_type"]
        target_id = serializer.validated_data["target_id"]
        nominator = cast(AccountDB, request.user)

        actor = _actor_for_account(nominator)
        if actor is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = NominateAction().run(actor=actor, target_type=target_type, target_id=target_id)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)

        Nomination.flush_instance_cache()
        row = Nomination.objects.select_related("nominee_persona").get(
            pk=result.data["nomination_id"]
        )
        return Response(NominationSerializer(row).data, status=status.HTTP_201_CREATED)

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Withdraw one of the requesting account's own nominations."""
        instance = self.get_object()
        nominator = cast(AccountDB, request.user)
        actor = _actor_for_account(nominator)
        if actor is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = WithdrawNominationAction().run(
            actor=actor,
            target_type=instance.target_type,
            target_id=instance.target_id,
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RandomSceneViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """ViewSet for listing, claiming, and rerolling weekly random scene targets.

    GET /random-scenes/ — List current week's targets for the requesting user
    POST /random-scenes/<id>/claim/ — Claim a target
    POST /random-scenes/<id>/reroll/ — Reroll a target
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = RandomSceneTargetSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self) -> Any:
        """Return current week's random scene targets for the requesting user."""
        account = cast(AccountDB, self.request.user)
        game_week = get_current_game_week()
        return (
            RandomSceneTarget.objects.filter(
                account=account,
                game_week=game_week,
            )
            .select_related("target_persona")
            .order_by("slot_number")
        )

    @action(detail=True, methods=[HTTPMethod.POST])
    def claim(self, request: Request, pk: Any = None) -> Response:
        """Claim a random scene target, awarding XP."""
        account = cast(AccountDB, request.user)
        actor = _actor_for_account(account)
        if actor is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = ClaimRandomSceneAction().run(actor=actor, target_id=pk)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        RandomSceneTarget.flush_instance_cache()
        target = RandomSceneTarget.objects.select_related("target_persona").get(pk=pk)
        serializer = RandomSceneTargetSerializer(target)
        return Response(serializer.data)

    @action(detail=True, methods=[HTTPMethod.POST])
    def reroll(self, request: Request, pk: Any = None) -> Response:
        """Reroll a random scene target slot."""
        account = cast(AccountDB, request.user)
        game_week = get_current_game_week()

        # Pre-check for 404: the target must belong to this account/week.
        target = RandomSceneTarget.objects.filter(
            pk=pk,
            account=account,
            game_week=game_week,
        ).first()
        if target is None:
            return Response(
                {"detail": "Random scene target not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        actor = _actor_for_account(account)
        if actor is None:
            return Response(
                {"detail": NO_ACTIVE_CHARACTER_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = RerollRandomSceneAction().run(actor=actor, target_id=pk)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        RandomSceneTarget.flush_instance_cache()
        updated_target = RandomSceneTarget.objects.select_related("target_persona").get(pk=pk)
        serializer = RandomSceneTargetSerializer(updated_target)
        return Response(serializer.data)


# --- PathOptions view ---


class PathOptionsView(CharacterContextMixin, APIView):
    """GET /path-options/ — the calling character's current path + selectable next paths.

    Transition-generic (not Audere-specific): the same options drive the level-3
    pick and future path switches. Character resolved via the X-Character-ID header.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses=PathOptionsSerializer)
    def get(self, request: Request) -> Response:
        character = self._get_character(request)
        if character is None:
            return Response(
                {"detail": NO_CHARACTER_FOUND_MESSAGE}, status=status.HTTP_404_NOT_FOUND
            )
        payload = {
            "current_path": current_path_for_character(character),
            "options": next_path_options(character),
        }
        return Response(PathOptionsSerializer(payload).data)


# --- PathIntent view ---


class PathIntentViewSet(CharacterContextMixin, viewsets.ViewSet):
    """Single-resource endpoint for a character's declared path intent.

    GET  path-intent/ — current intent or {"intent": null}
    PUT  path-intent/ — declare/replace intent; body: {"path_id": <int>}
    DELETE path-intent/ — clear intent (idempotent, 204)

    Ownership enforced via CharacterContextMixin: the X-Character-ID header
    must refer to a character in the requesting account's available roster.
    """

    permission_classes = [IsAuthenticated]

    def _get_sheet(self, request: Request) -> CharacterSheet | None:
        """Resolve the CharacterSheet for the requesting character, or None."""
        character = self._get_character(request)
        if character is None:
            return None
        # Reverse OneToOne may be absent for sheet-less characters.
        return character.character_sheet

    def list(self, request: Request) -> Response:
        """GET — return current intent or {"intent": null}."""
        sheet = self._get_sheet(request)
        if sheet is None:
            return Response(
                {"detail": NO_CHARACTER_FOUND_MESSAGE}, status=status.HTTP_404_NOT_FOUND
            )

        try:
            intent = PathIntent.objects.select_related("intended_path").get(character_sheet=sheet)
        except PathIntent.DoesNotExist:
            return Response({"intent": None})

        return Response({"intent": PathIntentSerializer(intent).data})

    def update(self, request: Request, pk: Any = None) -> Response:
        """PUT — declare or replace the intent for this character."""
        character = self._get_character(request)
        if character is None:
            return Response(
                {"detail": NO_CHARACTER_FOUND_MESSAGE}, status=status.HTTP_404_NOT_FOUND
            )

        serializer = PathIntentDeclareSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        path = serializer.validated_data["path"]

        result = SetPathIntentAction().run(actor=character, path_id=path.pk)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        PathIntent.flush_instance_cache()
        sheet = character.sheet_data
        intent = PathIntent.objects.select_related("intended_path").get(character_sheet=sheet)
        return Response({"intent": PathIntentSerializer(intent).data})

    def destroy(self, request: Request, pk: Any = None) -> Response:
        """DELETE — clear the intent (idempotent)."""
        character = self._get_character(request)
        if character is None:
            return Response(
                {"detail": NO_CHARACTER_FOUND_MESSAGE}, status=status.HTTP_404_NOT_FOUND
            )

        result = ClearPathIntentAction().run(actor=character)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        PathIntent.flush_instance_cache()
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- SelectPath (late-selection recovery) view (#2121) ---------------------


class SelectPathViewSet(CharacterContextMixin, viewsets.ViewSet):
    """Late-selection Path recovery for CG-bypassing characters (#2121).

    For characters created via GM-finalize quickstart or NPCAsset -> PC
    promotion — paths that never write a ``CharacterPathHistory`` row — so
    ``current_path_for_character`` stays permanently ``None`` and the Ritual
    of the Durance is unreachable with no in-play recourse.

    GET  select-path/  — current path (should be null for a character that
        needs this) + the 5 selectable PROSPECT paths.
    POST select-path/  — body {"path_id": <int>}; fails when the character
        already has a path on record (this is a one-time recovery, not a
        general path-change tool — ``PathIntentViewSet``/path advancement
        cover the "already on a path" case).

    Ownership enforced via CharacterContextMixin: the X-Character-ID header
    must refer to a character in the requesting account's available roster.
    """

    permission_classes = [IsAuthenticated]

    def list(self, request: Request) -> Response:
        """GET — current path (usually null) + selectable PROSPECT paths."""
        from world.classes.models import Path, PathStage  # noqa: PLC0415

        character = self._get_character(request)
        if character is None:
            return Response(
                {"detail": NO_CHARACTER_FOUND_MESSAGE}, status=status.HTTP_404_NOT_FOUND
            )
        payload = {
            "current_path": current_path_for_character(character),
            "options": Path.objects.filter(stage=PathStage.PROSPECT, is_active=True),
        }
        return Response(InitialPathOptionsSerializer(payload).data)

    def create(self, request: Request) -> Response:
        """POST — select a starting path; only succeeds with no path on record."""
        character = self._get_character(request)
        if character is None:
            return Response(
                {"detail": NO_CHARACTER_FOUND_MESSAGE}, status=status.HTTP_404_NOT_FOUND
            )

        serializer = SelectPathSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        path = serializer.validated_data["path"]

        result = SelectPathAction().run(actor=character, path_id=path.pk)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"current_path": PathListSerializer(path).data}, status=status.HTTP_201_CREATED
        )


# --- Unlock shop views ---


def _resolve_puppet_sheet(request: Request) -> tuple[Any, CharacterSheet]:
    """Return the selected character and its sheet, or raise ValidationError."""
    from world.roster.services.selection import character_for_request  # noqa: PLC0415

    puppet = character_for_request(request, entry_id=None)
    sheet = puppet.character_sheet if puppet is not None else None
    if puppet is None or sheet is None:
        msg = "You must be playing a character to view or purchase unlocks."
        raise serializers.ValidationError(msg)
    return puppet, sheet


class UnlockTypeFilterBackend(BaseFilterBackend):
    """Filter ``ProgressionUnlockViewSet.list`` by ``unlock_type``.

    The list is assembled in Python, so this backend performs plain list
    filtering rather than queryset mutation.
    """

    def filter_queryset(self, request: Request, queryset: Any, view: Any) -> Any:
        """Return items matching the requested ``unlock_type``, if any."""
        unlock_type = request.query_params.get("unlock_type")
        if unlock_type is None:
            return queryset
        return [item for item in queryset if item.get("unlock_type") == unlock_type]


class ProgressionUnlockViewSet(viewsets.GenericViewSet):
    """Unlock shop: list available unlocks and purchase them with XP.

    GET /api/progression/unlocks/ — list class-level, thread XP-lock, skill-breakthrough,
    and language-breakthrough items.
    POST /api/progression/unlocks/purchase/ — buy an unlock via PurchaseUnlockAction.
    """

    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    filter_backends = [UnlockTypeFilterBackend]
    serializer_class = ProgressionUnlockItemSerializer
    queryset = []

    @extend_schema(
        responses={200: ProgressionUnlockItemSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        """Return a paginated list of purchasable progression unlocks."""
        puppet, sheet = _resolve_puppet_sheet(request)
        character = puppet

        available_unlocks = get_available_unlocks_for_character(character)
        items: list[dict[str, Any]] = []

        for entry in available_unlocks["available"] + available_unlocks["locked"]:
            unlock = entry["unlock"]
            failed = entry.get("failed_requirements", [])
            items.append(
                {
                    "unlock_type": "class_level",
                    "display_name": str(unlock),
                    "xp_cost": entry["xp_cost"],
                    "requirements_met": entry["requirements_met"],
                    "locked_reason": "; ".join(failed) if failed else None,
                    "class_level_unlock_id": unlock.pk,
                    "class_name": unlock.character_class.name,
                    "target_level": unlock.target_level,
                    "thread_id": None,
                    "boundary_level": None,
                    "thread_name": None,
                    "thread_level": None,
                    "thread_resonance_id": None,
                    "thread_resonance_name": None,
                    "thread_target_kind": None,
                    "dev_points_to_boundary": None,
                    "skill_id": None,
                    "language_id": None,
                },
            )

        for prospect in near_xp_lock_threads(sheet):
            thread = prospect.thread
            resonance = thread.resonance
            items.append(
                {
                    "unlock_type": "thread_xp_lock",
                    "display_name": (
                        f"{thread.name or 'Unnamed Thread'} Level {prospect.boundary_level}"
                    ),
                    "xp_cost": prospect.xp_cost,
                    "requirements_met": True,
                    "locked_reason": None,
                    "class_level_unlock_id": None,
                    "class_name": None,
                    "target_level": None,
                    "thread_id": thread.pk,
                    "boundary_level": prospect.boundary_level,
                    "thread_name": thread.name or None,
                    "thread_level": thread.level,
                    "thread_resonance_id": resonance.pk if resonance is not None else None,
                    "thread_resonance_name": resonance.name if resonance is not None else None,
                    "thread_target_kind": thread.target_kind,
                    "dev_points_to_boundary": prospect.dev_points_to_boundary,
                    "skill_id": None,
                    "language_id": None,
                },
            )

        for skill_prospect in skills_at_boundary(character):
            skill = skill_prospect.skill
            items.append(
                {
                    "unlock_type": "skill_breakthrough",
                    "display_name": f"{skill.name} Breakthrough to {skill_prospect.next_rating}",
                    "xp_cost": skill_prospect.xp_cost or 0,
                    "requirements_met": skill_prospect.authored,
                    "locked_reason": None if skill_prospect.authored else "Not yet authored",
                    "class_level_unlock_id": None,
                    "class_name": None,
                    "target_level": None,
                    "thread_id": None,
                    "boundary_level": None,
                    "thread_name": None,
                    "thread_level": None,
                    "thread_resonance_id": None,
                    "thread_resonance_name": None,
                    "thread_target_kind": None,
                    "dev_points_to_boundary": None,
                    "skill_id": skill.pk,
                    "language_id": None,
                },
            )

        for language_prospect in languages_at_lock(sheet):
            language = language_prospect.language
            items.append(
                {
                    "unlock_type": "language_breakthrough",
                    "display_name": (
                        f"{language.name} Breakthrough to {language_prospect.next_rating}"
                    ),
                    "xp_cost": language_prospect.xp_cost,
                    "requirements_met": True,
                    "locked_reason": None,
                    "class_level_unlock_id": None,
                    "class_name": None,
                    "target_level": None,
                    "thread_id": None,
                    "boundary_level": None,
                    "thread_name": None,
                    "thread_level": None,
                    "thread_resonance_id": None,
                    "thread_resonance_name": None,
                    "thread_target_kind": None,
                    "dev_points_to_boundary": None,
                    "skill_id": None,
                    "language_id": language.pk,
                },
            )

        items = cast(list[dict[str, Any]], self.filter_queryset(cast(Any, items)))
        page = self.paginate_queryset(items)
        serializer = ProgressionUnlockItemSerializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @extend_schema(
        request=PurchaseUnlockSerializer,
        responses={200: PurchaseUnlockResponseSerializer},
    )
    @action(detail=False, methods=[HTTPMethod.POST])
    def purchase(self, request: Request) -> Response:
        """Purchase an unlock by dispatching PurchaseUnlockAction."""
        puppet, _sheet = _resolve_puppet_sheet(request)

        input_serializer = PurchaseUnlockSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data

        action_kwargs: dict[str, Any] = {"unlock_type": data["unlock_type"]}
        if data["unlock_type"] == PurchaseUnlockSerializer.UNLOCK_TYPE_CLASS_LEVEL:
            action_kwargs["class_level_unlock_id"] = data["class_level_unlock_id"]
        elif data["unlock_type"] == PurchaseUnlockSerializer.UNLOCK_TYPE_SKILL_BREAKTHROUGH:
            action_kwargs["skill_id"] = data["skill_id"]
        elif data["unlock_type"] == PurchaseUnlockSerializer.UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH:
            action_kwargs["language_id"] = data["language_id"]
        else:
            action_kwargs["thread_id"] = data["thread_id"]
            action_kwargs["boundary_level"] = data["boundary_level"]

        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key="purchase_unlock")
        result = dispatch_player_action(puppet, ref, action_kwargs)
        detail = result.detail
        if not detail.success:
            raise serializers.ValidationError(detail.message)

        return Response(detail.data)


class DuranceStatusView(APIView):
    """GET /api/progression/durance/status/ — the Durance readiness hub (#3045).

    The web face of telnet ``durance status`` (``CmdDurance._status``) — reuses the
    exact same selectors/services and returns the exact same shape of information;
    no wider serializer than what the player already sees at the telnet prompt
    (per the #3045 spec's "Verified leak analysis").
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: DuranceStatusSerializer})
    def get(self, request: Request) -> Response:
        """Build the readiness hub for the requester's puppeted character."""
        from world.areas.services import get_room_profile  # noqa: PLC0415
        from world.magic.audere_majora import AudereMajoraThreshold  # noqa: PLC0415
        from world.progression.models import (  # noqa: PLC0415
            CharacterUnlock,
            ClassLevelUnlock,
            DuranceTrainingSite,
        )
        from world.progression.selectors import eligible_advanced_paths_for  # noqa: PLC0415
        from world.progression.services.advancement import primary_class_level  # noqa: PLC0415
        from world.progression.services.spends import (  # noqa: PLC0415
            check_requirements_for_unlock,
        )

        puppet, sheet = _resolve_puppet_sheet(request)
        level = sheet.current_level
        target = level + 1
        is_tier_boundary = AudereMajoraThreshold.objects.filter(boundary_level=level).exists()

        unlock_gate: dict[str, Any] | None = None
        if not is_tier_boundary:
            cl = primary_class_level(sheet.character)
            if cl is None:
                unlock_gate = {
                    "has_class_level": False,
                    "advancement_authored": False,
                    "requirements_met": False,
                    "failed_requirements": [],
                    "purchased": False,
                    "xp_cost": None,
                    "class_level_unlock_id": None,
                    "ready": False,
                }
            else:
                unlock = ClassLevelUnlock.objects.filter(
                    character_class=cl.character_class,
                    target_level=target,
                ).first()
                if unlock is None:
                    unlock_gate = {
                        "has_class_level": True,
                        "advancement_authored": False,
                        "requirements_met": False,
                        "failed_requirements": [],
                        "purchased": False,
                        "xp_cost": None,
                        "class_level_unlock_id": None,
                        "ready": False,
                    }
                else:
                    met, failed = check_requirements_for_unlock(sheet.character, unlock)
                    purchased = CharacterUnlock.objects.filter(
                        character=sheet,
                        character_class=unlock.character_class,
                        target_level=unlock.target_level,
                    ).exists()
                    cost = None if purchased else unlock.get_xp_cost_for_character(sheet.character)
                    unlock_gate = {
                        "has_class_level": True,
                        "advancement_authored": True,
                        "requirements_met": met,
                        "failed_requirements": failed,
                        "purchased": purchased,
                        "xp_cost": cost,
                        "class_level_unlock_id": unlock.pk,
                        "ready": met and purchased,
                    }

        eligible_paths = [
            {"id": path.pk, "name": path.name} for path in eligible_advanced_paths_for(sheet)
        ]

        intent_row = (
            PathIntent.objects.filter(character_sheet=sheet).select_related("intended_path").first()
        )
        intent = (
            {"path_id": intent_row.intended_path.pk, "path_name": intent_row.intended_path.name}
            if intent_row is not None
            else None
        )

        site_present = False
        if puppet.location is not None:
            profile = get_room_profile(puppet.location)
            site_present = DuranceTrainingSite.objects.filter(
                room_profile=profile,
                is_active=True,
            ).exists()

        data = {
            "level": level,
            "target_level": target,
            "is_tier_boundary": is_tier_boundary,
            "unlock_gate": unlock_gate,
            "eligible_paths": eligible_paths,
            "intent": intent,
            "site_present": site_present,
        }
        serializer = DuranceStatusSerializer(data)
        return Response(serializer.data)


class DuranceConveneView(APIView):
    """POST /api/progression/durance/convene/ — open a site-convened Durance session (#3045).

    The web face of telnet ``durance convene``. ``convene_durance_at_site`` is a plain
    service call (not a registered Action), so this calls it directly — mirroring
    ``CmdDurance._convene`` — rather than routing through the generic dispatch seam.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: DuranceConveneResponseSerializer})
    def post(self, request: Request) -> Response:
        """Open a site-convened session at the puppet's current room."""
        from world.progression.exceptions import ClassLevelAdvancementError  # noqa: PLC0415
        from world.progression.services.advancement import convene_durance_at_site  # noqa: PLC0415

        puppet, sheet = _resolve_puppet_sheet(request)
        if puppet.location is None:
            return Response(
                {"detail": NOT_IN_ROOM_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            session = convene_durance_at_site(inductee_sheet=sheet, room=puppet.location)
        except ClassLevelAdvancementError as exc:
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)

        response_serializer = DuranceConveneResponseSerializer({"session_id": session.pk})
        return Response(response_serializer.data)
