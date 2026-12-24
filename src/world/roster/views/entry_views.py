"""
RosterEntry views and related functionality.
"""

from http import HTTPMethod
from typing import cast

from django.db.models import Count, Exists, OuterRef, Prefetch, Q, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from evennia.accounts.models import AccountDB
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from world.combat.models import CombatOpponent
from world.roster.filters import RosterEntryFilterSet
from world.roster.models import RosterEntry, RosterTenure, TenureMedia
from world.roster.models.choices import RosterType
from world.roster.permissions import IsPlayerOrStaff
from world.roster.serializers import (
    DisconnectResultSerializer,
    MyRosterEntrySerializer,
    ReleasedEntryResultSerializer,
    RosterApplicationCreateSerializer,
    RosterApplicationSerializer,
    RosterEntrySerializer,
    SelectedEntryResultSerializer,
    SelectEntryRequestSerializer,
)
from world.roster.services.activity import (
    FreezeError,
    ReleaseError,
    freeze_character,
    release_tenure,
    unfreeze_character,
)
from world.roster.services.gallery import GalleryError, can_manage_gallery, wear_look
from world.roster.services.presence import disconnect_everywhere
from world.roster.services.selection import SelectionError, set_selected_entry
from world.scenes.cast_list_services import player_names


class RosterEntryPagination(PageNumberPagination):
    """Default pagination for roster entries."""

    page_size = 20


class RosterEntryViewSet(viewsets.ReadOnlyModelViewSet):
    """Expose roster entries and related actions."""

    serializer_class = RosterEntrySerializer
    permission_classes = [
        AllowAny,
    ]  # Read-only viewset, so AllowAny is fine for listing/viewing
    filter_backends = [DjangoFilterBackend]
    filterset_class = RosterEntryFilterSet
    pagination_class = RosterEntryPagination

    def get_queryset(self) -> QuerySet[RosterEntry]:
        """Return a queryset of roster entries.

        NPC-shelf entries are excluded from general visibility (#3426): staff
        always see every entry; a non-staff caller sees an NPC-shelf entry
        only when they hold an active tenure on it, or own it
        (``created_by_account``: a GM's story NPC, a template included, #4418).
        ``RosterViewSet`` already hides the NPC *shelf itself*
        (``Roster.is_public=False``) from anonymous/non-staff shelf listings
        (#2728) -- this closes the companion gap where individual
        ``RosterEntry`` rows on that shelf were still reachable regardless,
        via this AllowAny viewset, outing an unrevealed story's cast.
        """

        queryset = (
            RosterEntry.objects.select_related(
                "character_sheet",
                "character_sheet__character",
                "roster",
                "profile_picture__media",
                "profile_picture__tenure",
            )
            .prefetch_related(
                Prefetch(
                    "tenures",
                    queryset=RosterTenure.objects.all(),
                    to_attr="cached_tenures",
                ),
            )
            .order_by("character_sheet__character__db_key")
        )

        user = self.request.user
        if user.is_authenticated and user.is_staff:
            return queryset

        hidden_npc_entries = Q(roster__roster_type=RosterType.NPC)
        if user.is_authenticated:
            try:
                player_data = user.player_data
            except AttributeError:
                player_data = None
            if player_data is not None:
                own_npc_entry_ids = RosterTenure.objects.filter(
                    player_data=player_data,
                    start_date__isnull=False,
                    end_date__isnull=True,
                ).values_list("roster_entry_id", flat=True)
                hidden_npc_entries &= ~Q(pk__in=own_npc_entry_ids)
            hidden_npc_entries &= ~Q(created_by_account=user)
        return queryset.exclude(hidden_npc_entries)

    def get_serializer_class(self) -> type[BaseSerializer]:
        if self.action == "mine":
            return MyRosterEntrySerializer
        if self.action == "apply":
            return RosterApplicationSerializer
        return super().get_serializer_class()

    @action(
        detail=False,
        permission_classes=[IsAuthenticated],
        serializer_class=MyRosterEntrySerializer,
    )
    def mine(self, request: Request) -> Response:
        """Return roster entries for characters owned by the account.

        Annotates ``unread_narrative_count`` (#3412 — the Hall) — unacknowledged
        ``NarrativeMessageDelivery`` rows per character, via a single aggregated
        JOIN/GROUP BY rather than a per-row query. Also attaches cross-device
        attention (#3774) -- ``unread_direct``, ``has_ambient_unread``, and
        ``attention_as_of_id`` -- computed once for the whole list via
        ``account_attention()`` and handed to the serializer through context.
        """
        from world.scenes.attention_services import account_attention  # noqa: PLC0415

        # Get characters through PlayerData model
        try:
            player_data = request.user.player_data
            available_characters = player_data.get_available_characters()
        except AttributeError:
            player_data = None
            available_characters = []

        entries = (
            RosterEntry.objects.filter(
                character_sheet__character__in=available_characters,
            )
            .select_related(
                "roster",
                "character_sheet__character",
                "profile_picture__media",
                "profile_picture__tenure",
            )
            # #4321 -- ``room_name`` reads the character's location; one query, not one
            # per row. Never joined: a join writes the row it read onto the shared
            # character, undoing a move made meanwhile (#3771). No to_attr: it must fill
            # the relation itself, a forward FK with no list.
            .prefetch_related(
                Prefetch("character_sheet__character__db_location")  # noqa: PREFETCH_STRING - a move rewrites this key
            )
            .annotate(
                is_crowd_voice=Exists(
                    CombatOpponent.objects.filter(
                        voice_persona__character_sheet_id=OuterRef("character_sheet_id")
                    )
                ),
                unread_narrative_count=Count(
                    "character_sheet__narrative_message_deliveries",
                    filter=Q(
                        character_sheet__narrative_message_deliveries__acknowledged_at__isnull=True,
                    ),
                ),
            )
        )
        entry_list = list(entries)
        account = cast(AccountDB, request.user)
        attention = account_attention(account=account, entries=entry_list)
        # Who lent each NPC the requester borrows, named in one pass for the whole list.
        loans = player_data.cached_npc_loans if player_data is not None else []
        loan_offered_names = player_names(
            loan.offered_by_id for loan in loans if loan.borrower_id == account.pk
        )
        serializer = self.get_serializer(
            entry_list,
            many=True,
            context={
                **self.get_serializer_context(),
                "character_attention": attention,
                "crowd_voice_entry_ids": {e.pk for e in entry_list if e.is_crowd_voice},
                "loan_offered_names": loan_offered_names,
            },
        )
        return Response(serializer.data)

    @extend_schema(
        request=SelectEntryRequestSerializer,
        responses={200: SelectedEntryResultSerializer},
        tags=["roster"],
    )
    @action(
        detail=False,
        methods=[HTTPMethod.POST],
        permission_classes=[IsAuthenticated],
    )
    def select(self, request: Request) -> Response:
        """#3412 — set/clear the account's durable character selection (state 2.5).

        Selection is NOT presence: this triggers zero lifecycle, session, or
        puppeting side effects. The chosen entry must be one of the account's
        own current roster entries (mirrors ``mine``'s queryset); a foreign or
        unknown id is rejected uniformly, mirroring the persona set-active
        endpoint. ``entry_id: null`` always clears.
        """
        body = SelectEntryRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        entry_id = body.validated_data["entry_id"]
        try:
            player_data = request.user.player_data
        except AttributeError:
            msg = "Account has no player data."
            raise serializers.ValidationError(msg) from None

        entry = None
        if entry_id is not None:
            entry = RosterEntry.objects.filter(pk=entry_id).first()
            if entry is None:
                msg = "That isn't one of your characters."
                raise serializers.ValidationError(msg)

        try:
            set_selected_entry(player_data, entry)
        except SelectionError as exc:
            raise serializers.ValidationError(exc.user_message) from exc

        return Response(SelectedEntryResultSerializer(player_data).data)

    def _held_entry(self, request: Request, pk: int | None) -> RosterEntry:
        """The account's own current roster entry ``pk``, for the slot actions (#3996).

        Looked up directly, not through ``get_queryset``: a player's own Active-shelf
        entry is theirs whatever the public visibility rules say. A foreign or
        unknown id is rejected uniformly, mirroring ``select``.
        """
        try:
            player_data = request.user.player_data
        except AttributeError:
            msg = "Account has no player data."
            raise serializers.ValidationError(msg) from None
        entry = (
            RosterEntry.objects.filter(pk=pk)
            .select_related("roster", "character_sheet__character")
            .first()
        )
        tenure = entry.current_tenure if entry is not None else None
        if entry is None or tenure is None or tenure.player_data_id != player_data.pk:
            msg = "That isn't one of your characters."
            raise serializers.ValidationError(msg)
        return entry

    @extend_schema(request=None, responses={200: MyRosterEntrySerializer}, tags=["roster"])
    @action(detail=True, methods=[HTTPMethod.POST], permission_classes=[IsAuthenticated])
    def freeze(self, request: Request, pk: int | None = None) -> Response:
        """Freeze an original character, freeing its slot (#3996)."""
        entry = self._held_entry(request, pk)
        try:
            freeze_character(entry.character_sheet)
        except FreezeError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        return Response(MyRosterEntrySerializer(entry, context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses={200: MyRosterEntrySerializer}, tags=["roster"])
    @action(detail=True, methods=[HTTPMethod.POST], permission_classes=[IsAuthenticated])
    def thaw(self, request: Request, pk: int | None = None) -> Response:
        """Thaw a frozen original character once its cooldown has passed (#3996)."""
        entry = self._held_entry(request, pk)
        try:
            unfreeze_character(entry.character_sheet)
        except FreezeError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        return Response(MyRosterEntrySerializer(entry, context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses={200: ReleasedEntryResultSerializer}, tags=["roster"])
    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        permission_classes=[IsAuthenticated],
        url_path="give-up",
    )
    def give_up(self, request: Request, pk: int | None = None) -> Response:
        """Give up a roster character: end the tenure, return it to Available (#3996)."""
        entry = self._held_entry(request, pk)
        try:
            release_tenure(entry.character_sheet, player_data=request.user.player_data)
        except ReleaseError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        entry.refresh_from_db()
        return Response(ReleasedEntryResultSerializer(entry).data)

    @extend_schema(request=None, responses={200: DisconnectResultSerializer}, tags=["roster"])
    @action(detail=True, methods=[HTTPMethod.POST], permission_classes=[IsAuthenticated])
    def disconnect(self, request: Request, pk: int | None = None) -> Response:
        """Disconnect the character everywhere (#4321): close every session puppeting it.

        The web's way to take a character off the grid from a tab that holds no
        socket of its own (the character is in the world from another tab or
        device), and the "every connection" choice from a tab that does. Each
        session is closed with the ``quit`` reason, which every web tab already
        reads as leaving the world. The account stays signed in and the durable
        selection is untouched; a foreign or unknown id is refused like ``select``.
        """
        entry = self._held_entry(request, pk)
        closed = disconnect_everywhere(entry.character_sheet.character)
        return Response(DisconnectResultSerializer({"closed": closed}).data)

    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        permission_classes=[IsPlayerOrStaff],
    )
    def set_profile_picture(self, request: Request, pk: int | None = None) -> Response:
        """Set the profile picture for this roster entry."""
        roster_entry = self.get_object()
        if not can_manage_gallery(cast(AccountDB, request.user), roster_entry):
            msg = "You can't change this character's look."
            raise PermissionDenied(msg)
        link = TenureMedia.objects.filter(pk=request.data.get("tenure_media_id")).first()
        if link is None:
            raise serializers.ValidationError({"tenure_media_id": "No such picture."})
        # #4151: only a showable look of this character may be worn (see wear_look).
        try:
            wear_look(roster_entry, link)
        except GalleryError as exc:
            raise serializers.ValidationError({"tenure_media_id": exc.user_message}) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=True,
        methods=[HTTPMethod.POST],
        permission_classes=[IsAuthenticated],
        serializer_class=RosterApplicationSerializer,
    )
    def apply(self, request: Request, pk: int | None = None) -> Response:
        """Accept a play application for a roster entry's character."""

        # Check if user's email is verified
        try:
            player_data = request.user.player_data
            if not player_data.can_apply_for_characters():
                return Response(
                    {
                        "detail": ("Email verification required before applying for characters."),
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
        except AttributeError:
            return Response(
                {"detail": "Player data not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        roster_entry = self.get_object()
        message_serializer = self.get_serializer(data=request.data)
        message_serializer.is_valid(raise_exception=True)

        create_data = {
            "character_id": roster_entry.character_sheet.character.id,
            "application_text": message_serializer.validated_data["message"],
        }
        create_serializer = RosterApplicationCreateSerializer(
            data=create_data,
            context=self.get_serializer_context(),
        )
        create_serializer.is_valid(raise_exception=True)
        create_serializer.save()
        return Response(status=status.HTTP_204_NO_CONTENT)
