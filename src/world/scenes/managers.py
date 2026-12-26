from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, cast

from django.db import models
from django.utils import timezone

from core.managers import ArxSharedMemoryQuerySet, GuardedSharedMemoryManager
from world.scenes.constants import InteractionMode, InteractionVisibility, ScenePrivacyMode
from world.scenes.exceptions import SceneHoldsLinesError

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB


class SceneQuerySet(ArxSharedMemoryQuerySet):
    """Queryset helpers for Scene visibility."""

    def active_for_room(self, location: ObjectDB | None) -> SceneQuerySet:
        """Active, room-scoped RP scenes at *location* — excludes battle-backed scenes.

        *location* is the Evennia room object; ``Scene.location`` is its
        ``RoomProfile``, which shares the room's pk, so the filter is on the id.

        A staged ``Battle``'s backing Scene (``Battle`` is a 1:1 Scene extension, #2010)
        is active + located + PUBLIC and typically the newest scene at the room too, so
        an unfiltered ``Scene.objects.filter(location=room, is_active=True)`` lookup
        would let it hijack every room-scoped active-scene resolver — the battle map is
        not the room's RP scene. Every such resolver (``get_active_scene``,
        ``ensure_scene_for_location``, the create-scene collision check, ``scene status``)
        must go through this method rather than hand-rolling the filter (#2010 review).
        """
        location_id = location.pk if location is not None else None
        return self.filter(location_id=location_id, is_active=True, battle__isnull=True)

    def active_in_rooms(self) -> SceneQuerySet:
        """What ``active_for_room`` finds for every room in the game, with the rooms loaded.

        Oldest first, so where a room has two, the one it answers with comes last.
        """
        scenes = self.filter(location__isnull=False, is_active=True, battle__isnull=True)
        return scenes.select_related("location__objectdb").order_by("date_started")

    def viewable_by(self, account: AccountDB | None) -> SceneQuerySet:
        """Scenes ``account`` may view.

        staff -> all; authenticated non-staff -> public OR participant;
        anonymous/None -> public only. This is the single source of truth
        for scene read-visibility (was inlined in SceneViewSet.get_queryset).
        """
        if account is not None and account.is_authenticated:
            if account.is_staff:
                return self
            return self.filter(
                models.Q(privacy_mode=ScenePrivacyMode.PUBLIC) | models.Q(participants=account)
            ).distinct()
        return self.filter(privacy_mode=ScenePrivacyMode.PUBLIC)

    def holding_private_lines(self) -> SceneQuerySet:
        """The scenes that may not be deleted: not public, with at least one line (#5741).

        A line outlives its scene (``Interaction.scene`` is SET_NULL) and a line in no scene
        is public, so the scene is what keeps these lines from other readers.
        """
        from world.scenes.models import Interaction  # noqa: PLC0415

        return self.exclude(privacy_mode=ScenePrivacyMode.PUBLIC).filter(
            models.Exists(Interaction.objects.filter(scene_id=models.OuterRef("pk")))
        )

    def delete(self) -> tuple[int, dict[str, int]]:
        """Delete the scenes, or none of them if one is ``holding_private_lines``.

        ``Scene.delete`` asks the same question, so every ORM delete of a scene is refused
        with ``SceneHoldsLinesError``. No foreign key on ``Scene`` cascades into it.
        """
        if self.holding_private_lines().exists():
            raise SceneHoldsLinesError
        return super().delete()

    # Django's own flags on QuerySet.delete, which an override has to repeat.
    delete.alters_data = True
    delete.queryset_only = True


# Preserve the idmapper-cached .get() by subclassing SharedMemoryManager.
SceneManager = GuardedSharedMemoryManager.from_queryset(SceneQuerySet)


def room_heard_q() -> models.Q:
    """Broadcast content everyone present perceived.

    Default visibility, not place-scoped, not directed (no receiver rows, not a
    whisper). Whispers, table-talk and receiver-scoped mutters are DIRECTED: they
    reach only their parties, so they are never room-heard.

    Shared by `InteractionQuerySet.visible_to` (read visibility),
    `world.scenes.attention_services` (#3774), which counts ambient unread
    inside a scene, and the live WebSocket push's reply-parent gate
    (`interaction_services._reply_parent_payload`, #3787). All three must agree
    on this definition: an attention count built on a looser predicate would
    disclose that a private aside took place, as an increment the viewer is not
    a party to, and a looser reply-parent gate would do the same for a reply.
    Returns a fresh Q each call, since combining a Q with `&`/`|` is not safe to
    do to a shared instance.
    """
    return models.Q(
        visibility=InteractionVisibility.DEFAULT,
        place__isnull=True,
        receivers__isnull=True,
    ) & ~models.Q(mode=InteractionMode.WHISPER)


def in_own_tenure(account_id: int, *, sheet_field: str, time_field: str) -> models.Exists:
    """Whether a row's time falls in ``account_id``'s OWN tenure on the row's character.

    A persona's history from before this account played it is the previous player's (#3751).
    A tenure's start may be unrecorded (null), which reaches back indefinitely; its end may be
    open (null). ``sheet_field`` and ``time_field`` name the row's character sheet and time.
    """
    # Local import avoids the managers <-> models import cycle.
    from world.roster.models import RosterTenure  # noqa: PLC0415

    return models.Exists(
        RosterTenure.objects.filter(
            models.Q(start_date__isnull=True)
            | models.Q(start_date__lte=models.OuterRef(time_field)),
            models.Q(end_date__isnull=True) | models.Q(end_date__gte=models.OuterRef(time_field)),
            player_data__account_id=account_id,
            roster_entry__character_sheet_id=models.OuterRef(sheet_field),
        )
    )


class InteractionQuerySet(ArxSharedMemoryQuerySet):
    """Queryset helpers for Interaction read-visibility."""

    def room_heard(self) -> InteractionQuerySet:
        """Narrow to broadcast rows: see ``room_heard_q``."""
        return self.filter(room_heard_q())

    def visible_to(
        self,
        account: AccountDB | None,
        *,
        persona_ids: list[int] | None = None,
        since: str | None = None,
        in_scenes: models.QuerySet | None = None,
    ) -> InteractionQuerySet:
        """Interactions ``account`` may read, preserving any prefetches on ``self``.

        Single source of truth for interaction read-visibility (was inlined in
        ``InteractionViewSet.get_queryset``). Reused by the scene highlight reel so the
        reel can never surface a pose the viewer cannot already see — even as a sealed
        slot. Callers pass the account's CURRENT persona ids (empty for anonymous) and the
        optional ``since`` time bound (the request's ``since`` param); both are request
        concerns kept out of this DB-pure method.

        ``in_scenes`` (scene ids, usually a subquery) narrows every read of the partitioned
        table to those scenes. The result is exactly the unnarrowed one's rows in those
        scenes, for a caller that wants no others.

        staff -> everything except very-private (#1219); anonymous -> public room-heard
        only; authenticated non-staff -> public room-heard, plus content reaching them as
        a pinned party (writer/receiver), plus room-heard in scenes their current personas
        were present in during this account's own tenure on the character, or they personally
        participated in, plus everything (bar
        very-private) in scenes they GM'd.
        """
        # Local imports avoid the managers <-> models import cycle (models imports this module).
        from world.scenes.models import Interaction, SceneParticipation  # noqa: PLC0415
        from world.scenes.place_models import InteractionReceiver  # noqa: PLC0415

        # ``rows`` is what each arm below reads and ``narrowed`` what the result is drawn
        # from; both are held to ``in_scenes`` when the caller names them.
        # No line is dated ahead of the clock. Saying so lets Postgres leave out the empty
        # months that are ready for later years. Without it, planning this query took
        # several times longer than running it.
        latest = timezone.now() + timedelta(days=1)
        rows = Interaction.objects.filter(timestamp__lte=latest)
        narrowed = self.filter(timestamp__lte=latest)
        if in_scenes is not None:
            rows = rows.filter(scene_id__in=in_scenes)
            narrowed = narrowed.filter(scene_id__in=in_scenes)

        is_authenticated = account is not None and account.is_authenticated
        if is_authenticated and account.is_staff:
            # Staff sees everything except very-private (#1219: that tier admits no exception).
            return narrowed.exclude(visibility=InteractionVisibility.VERY_PRIVATE)

        # Time bound for partition pruning; the 'since' param overrides the 90-day default.
        time_bound = {"timestamp__gte": since or (timezone.now() - timedelta(days=90))}

        room_heard = room_heard_q()

        # Public room-heard -> anyone, including unauthenticated viewers.
        public_visible = rows.filter(
            room_heard,
            models.Q(scene__privacy_mode=ScenePrivacyMode.PUBLIC) | models.Q(scene__isnull=True),
            **time_bound,
        ).values("pk")

        if not is_authenticated:
            return narrowed.filter(pk__in=public_visible)

        account_id = account.pk
        current_persona_ids = persona_ids or []

        # Scenes whose room-heard content this account may read because one of their CURRENT
        # characters was present. The grant counts only what happened during the account's
        # OWN tenure on that character (``in_own_tenure``), so a new player of a roster
        # character does not read the old private-scene poses (#3751).
        written_scene_ids = rows.filter(
            in_own_tenure(
                account_id, sheet_field="persona__character_sheet_id", time_field="timestamp"
            ),
            persona_id__in=current_persona_ids,
            scene__isnull=False,
        ).values("scene_id")
        received_scene_ids = InteractionReceiver.objects.filter(
            in_own_tenure(
                account_id, sheet_field="persona__character_sheet_id", time_field="timestamp"
            ),
            persona_id__in=current_persona_ids,
            interaction__scene__isnull=False,
            interaction__timestamp__lte=latest,
        ).values("interaction__scene_id")
        participated_scene_ids = SceneParticipation.objects.filter(account_id=account_id).values(
            "scene_id"
        )
        gm_scene_ids = SceneParticipation.objects.filter(account_id=account_id, is_gm=True).values(
            "scene_id"
        )

        # Private content reaches this account ONLY as an actual party -- writer or receiver,
        # pinned BY ACCOUNT at creation. Persona inheritance and mere scene presence never
        # grant it; a former party keeps it. This is the whole privacy guarantee.
        party = rows.filter(
            models.Q(writer_account_id=account_id) | models.Q(receivers__account_id=account_id),
            **time_bound,
        ).values("pk")
        present_visible = rows.filter(
            models.Q(scene_id__in=written_scene_ids) | models.Q(scene_id__in=received_scene_ids),
            room_heard,
            **time_bound,
        ).values("pk")
        participated_visible = rows.filter(
            room_heard, scene_id__in=participated_scene_ids, **time_bound
        ).values("pk")
        # The GM who ran a scene sees everything in it except very-private.
        gm_visible = (
            rows.filter(scene_id__in=gm_scene_ids, **time_bound)
            .exclude(visibility=InteractionVisibility.VERY_PRIVATE)
            .values("pk")
        )

        visible_ids = public_visible.union(party, present_visible, participated_visible, gm_visible)
        return narrowed.filter(pk__in=visible_ids)

    def readable_by(
        self,
        account: AccountDB | None,
        *,
        persona_ids: list[int] | None = None,
        since: str | None = None,
        in_scenes: models.QuerySet | None = None,
    ) -> InteractionQuerySet:
        """``visible_to`` minus the faces the viewer's blocks hide (#1278): what ``account``
        may actually read.

        The one gate every read of an interaction goes through (the interaction list and
        detail, play search, context and summaries, a reply's parent chip, the highlight
        reel), so a blocked face is absent from all of them alike. Muted faces are NOT
        dropped here: their poses stay in the feed with the text blanked by the serializer
        (#2087). Staff bypass blocks, as everywhere.
        """
        # Local import: block_services imports the scenes models, which import this module.
        from world.scenes.block_services import hidden_persona_ids_for_viewer  # noqa: PLC0415

        queryset = self.visible_to(
            account, persona_ids=persona_ids, since=since, in_scenes=in_scenes
        )
        if account is None or not account.is_authenticated or account.is_staff:
            return queryset
        hidden_persona_ids = hidden_persona_ids_for_viewer(viewer_account=account)
        if hidden_persona_ids:
            queryset = queryset.exclude(persona_id__in=hidden_persona_ids)
        return queryset

    def markable_by(
        self,
        account: AccountDB | None,
        *,
        since: str | None = None,
        in_scenes: models.QuerySet | None = None,
    ) -> InteractionQuerySet:
        """The lines ``account`` may name to mark: those it may read.

        The website's favorites and emoji reactions and the pose numbers typed on telnet share
        this gate (#5695, #5741). It is ``visible_to``, not ``readable_by``: a player who has been
        blocked still marks the blocker's line, because a refusal would tell them of the block
        (#2996).
        """
        signed_in = account is not None and account.is_authenticated
        return self.visible_to(
            account,
            persona_ids=account.cached_persona_ids if signed_in else None,
            since=since,
            in_scenes=in_scenes,
        )

    def _of_player(self, account: AccountDB, rows: models.QuerySet, pin: str) -> models.QuerySet:
        """``rows`` (lines, or receiver rows) that are ``account``'s own, on a character it
        plays now. A player who has left the character keeps no say over them.

        ``pin`` is the column holding the account recorded when the row was made. That account
        decides, because a returning player's tenure also spans the time somebody else played
        (#2728) and an NPC's borrower has no tenure. A row with none recorded goes to the
        account whose tenure covers it.
        """
        unpinned = models.Q(**{f"{pin}__isnull": True})
        return rows.filter(
            models.Q(**{pin: account.pk})
            | (
                unpinned
                & models.Q(
                    in_own_tenure(
                        account.pk,
                        sheet_field="persona__character_sheet_id",
                        time_field="timestamp",
                    )
                )
            ),
            persona_id__in=account.cached_persona_ids,
        )

    def written_by_player(self, account: AccountDB) -> InteractionQuerySet:
        """The lines this player wrote: not the character's earlier players' (#5741)."""
        return cast(InteractionQuerySet, self._of_player(account, self, "writer_account_id"))

    def of_party(self, account: AccountDB) -> InteractionQuerySet:
        """The lines this player wrote or was told, by the same rule (#5741)."""
        from world.scenes.place_models import InteractionReceiver  # noqa: PLC0415

        told = self._of_player(account, InteractionReceiver.objects.all(), "account_id")
        return self.filter(
            models.Q(pk__in=self.written_by_player(account).values("pk"))
            | models.Q(pk__in=told.values("interaction_id"))
        )


# Preserve the idmapper-cached .get() by subclassing SharedMemoryManager.
InteractionManager = GuardedSharedMemoryManager.from_queryset(InteractionQuerySet)
