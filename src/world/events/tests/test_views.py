from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.events.constants import EventStatus
from world.events.factories import EventFactory, EventHostFactory, EventInvitationFactory
from world.events.models import EventInvitation
from world.events.services import start_event
from world.roster.factories import RosterTenureFactory
from world.scenes.factories import PersonaFactory, SceneParticipationFactory
from world.scenes.models import Block, Mute, Scene


class EventViewSetTestCase(APITestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

    def test_retrieve_private_event_returns_404_for_non_invitee(self) -> None:
        """Non-host, non-invitee cannot retrieve a private event by ID."""
        # Give the requesting user a persona
        identity = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry__character_sheet__character=identity.character,
            player_data__account=self.account,
        )
        # Create a private event hosted by someone else
        private_event = EventFactory(is_public=False)
        EventHostFactory(event=private_event)
        response = self.client.get(f"/api/events/{private_event.id}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_list_hides_private_events_from_non_invitee(self) -> None:
        """User with a persona but not invited cannot see private events."""
        # Give the requesting user a persona via the standard identity chain
        identity = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry__character_sheet__character=identity.character,
            player_data__account=self.account,
        )
        # Create a private event hosted by someone else entirely
        private_event = EventFactory(is_public=False)
        EventHostFactory(event=private_event)
        response = self.client.get("/api/events/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Should not see the private event
        for event_data in response.data["results"]:
            self.assertTrue(event_data["is_public"])

    def test_list_shows_private_events_to_host(self) -> None:
        private_event = EventFactory(is_public=False)
        identity = CharacterSheetFactory()
        primary_persona = identity.primary_persona
        host = EventHostFactory(event=private_event, persona=primary_persona)
        RosterTenureFactory(
            roster_entry__character_sheet__character=host.persona.character_sheet.character,
            player_data__account=self.account,
        )
        response = self.client.get("/api/events/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        event_ids = [e["id"] for e in response.data["results"]]
        self.assertIn(private_event.id, event_ids)


class EventInvitationViewSetTestCase(APITestCase):
    """Tests for the EventInvitationViewSet (create/destroy)."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)
        identity = CharacterSheetFactory()
        self.host_persona = identity.primary_persona
        self.event = EventFactory(status=EventStatus.DRAFT)
        EventHostFactory(event=self.event, persona=self.host_persona)
        RosterTenureFactory(
            roster_entry__character_sheet__character=identity.character,
            player_data__account=self.account,
        )

    def _invite_url(self) -> str:
        return "/api/events/invitations/"

    def _invite_data(self, target_id: int, target_type: str = "persona") -> dict:
        return {
            "event": self.event.id,
            "target_type": target_type,
            "target_id": target_id,
        }

    @tag("regression")
    def test_a_new_invitation_shows_on_an_event_page_already_read(self) -> None:
        """Regression for #5403."""
        url = f"/api/events/{self.event.id}/"
        self.assertEqual(self.client.get(url).data["invitations"], [])
        target = PersonaFactory()

        self.client.post(self._invite_url(), self._invite_data(target.id), format="json")

        names = [row["target_name"] for row in self.client.get(url).data["invitations"]]
        self.assertEqual(names, [target.name])


class AccountPersonaCacheInvalidationTestCase(APITestCase):
    """Account.cached_primary_persona_ids invalidates on RosterTenure save.

    The cached_property lives on the SharedMemoryModel-cached Account
    instance, which persists across requests in the same process. Without
    invalidation, a new tenure approval (or an end-date mutation) would
    leave the cache stale and the player wouldn't see their new character
    in event visibility filters until the process restarts.

    ``RosterTenure.related_cache_fields`` chains to ``"player_data.account"``
    so any tenure save fires ``Account.clear_cached_properties()``.
    """

    def test_new_tenure_invalidates_persona_cache(self) -> None:
        account = AccountFactory()
        # First read: empty (no tenures yet). This populates the cache.
        self.assertEqual(account.cached_primary_persona_ids, [])

        # CharacterSheetFactory auto-creates a PRIMARY persona via post_generation.
        sheet = CharacterSheetFactory()
        RosterTenureFactory(
            player_data__account=account,
            roster_entry__character_sheet=sheet,
        )

        # Cache should have been invalidated by the tenure save; second read
        # reflects the new persona without an explicit refresh.
        self.assertEqual(
            account.cached_primary_persona_ids,
            [sheet.primary_persona.id],
        )

    @tag("postgres")
    def test_tenure_end_date_set_invalidates_persona_cache(self) -> None:
        """Setting end_date on a tenure clears the cache (player loses access).

        PG-only: exercises Evennia's SharedMemoryModel idmap consistency
        across the ``tenure.player_data.account`` walk in
        ``RelatedCacheClearingMixin.clear_related_caches``. The first test
        in this class passes on SQLite; the end-date-mutation path here
        does not, suggesting the in-memory SQLite tier doesn't preserve the
        same AccountDB instance across the FK walk that fires the cache
        clear. Real PG behavior is verified in the parity tier.
        """
        from django.utils import timezone

        account = AccountFactory()
        sheet = CharacterSheetFactory()
        tenure = RosterTenureFactory(
            player_data__account=account,
            roster_entry__character_sheet=sheet,
        )
        # Cache populates with the persona id while the tenure is active.
        self.assertEqual(len(account.cached_primary_persona_ids), 1)

        # End the tenure; saving fires the related-cache cascade.
        tenure.end_date = timezone.now()
        tenure.save()

        # Cache invalidated; recompute reflects the now-ended tenure.
        self.assertEqual(account.cached_primary_persona_ids, [])


class EventInviteBlockMuteVisibilityTestCase(APITestCase):
    """#2996 Decision 2 — account block/mute at the event-invite delivery seam.

    Write path (``invite_persona``) is unmodified — an invitation always persists regardless
    of block/mute. Suppression is entirely a read-side filter on the invitee's own event
    visibility: a PRIVATE event visible ONLY because of the invitation drops out of the list
    when the inviter is blocked (either direction) or muted (the invitee's own mute only).
    """

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

        identity = CharacterSheetFactory()
        self.invitee_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=identity.character,
            player_data__account=self.account,
        )
        self.invitee_persona = identity.primary_persona

        self.inviter_account = AccountFactory()
        inviter_identity = CharacterSheetFactory()
        self.inviter_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=inviter_identity.character,
            player_data__account=self.inviter_account,
        )
        self.inviter_persona = inviter_identity.primary_persona

        self.private_event = EventFactory(is_public=False)
        EventHostFactory(event=self.private_event)
        EventInvitationFactory(
            event=self.private_event,
            target_persona=self.invitee_persona,
            invited_by=self.inviter_persona,
        )

    def test_invitation_makes_the_event_visible_with_no_block_or_mute(self) -> None:
        response = self.client.get("/api/events/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        event_ids = [e["id"] for e in response.data["results"]]
        self.assertIn(self.private_event.id, event_ids)

    def test_block_excludes_the_event_from_the_invitees_list(self) -> None:
        Block.objects.create(
            owner=self.invitee_tenure.player_data,
            blocked_player=self.inviter_tenure.player_data,
            account_level=True,
        )
        response = self.client.get("/api/events/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        event_ids = [e["id"] for e in response.data["results"]]
        self.assertNotIn(self.private_event.id, event_ids)

    def test_block_is_symmetric(self) -> None:
        """The block owner doesn't matter -- either direction excludes the invitation."""
        Block.objects.create(
            owner=self.inviter_tenure.player_data,
            blocked_player=self.invitee_tenure.player_data,
            account_level=True,
        )
        response = self.client.get("/api/events/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        event_ids = [e["id"] for e in response.data["results"]]
        self.assertNotIn(self.private_event.id, event_ids)

    def test_mute_excludes_the_event_from_the_muters_list_only(self) -> None:
        Mute.objects.create(
            owner=self.invitee_tenure.player_data,
            muted_persona=PersonaFactory(),
            muted_player=self.inviter_tenure.player_data,
            account_level=True,
        )
        response = self.client.get("/api/events/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        event_ids = [e["id"] for e in response.data["results"]]
        self.assertNotIn(self.private_event.id, event_ids)

        # The write path is unmodified -- the invitation row itself always persists.
        self.assertTrue(
            EventInvitation.objects.filter(
                event=self.private_event, target_persona=self.invitee_persona
            ).exists()
        )

    def test_block_does_not_affect_the_inviters_own_create_response(self) -> None:
        """Leak check (#2996): the write path (``invite_persona``) is deliberately untouched
        by block/mute (write-then-filter) -- inviting a blocked account must return a response
        byte-identical (field-for-field, ids/timestamps aside) to inviting an unblocked one.
        """
        Block.objects.create(
            owner=self.invitee_tenure.player_data,
            blocked_player=self.inviter_tenure.player_data,
            account_level=True,
        )
        self.client.force_authenticate(user=self.inviter_account)
        # Same target persona for both calls (on separate events) so every field the
        # serializer exposes besides id/invited_at is expected to match exactly.
        target = PersonaFactory()

        blocked_event = EventFactory(is_public=False, status=EventStatus.DRAFT)
        EventHostFactory(event=blocked_event, persona=self.inviter_persona)
        blocked_response = self.client.post(
            "/api/events/invitations/",
            {"event": blocked_event.id, "target_type": "persona", "target_id": target.id},
            format="json",
        )

        control_event = EventFactory(is_public=False, status=EventStatus.DRAFT)
        EventHostFactory(event=control_event, persona=self.inviter_persona)
        control_response = self.client.post(
            "/api/events/invitations/",
            {"event": control_event.id, "target_type": "persona", "target_id": target.id},
            format="json",
        )

        self.assertEqual(blocked_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(control_response.status_code, status.HTTP_201_CREATED)
        blocked_data = blocked_response.data
        control_data = control_response.data
        self.assertEqual(set(blocked_data.keys()), set(control_data.keys()))
        # The two invitations are to two different events.
        unique_fields = {"id", "invited_at", "event", "event_name", "event_scheduled_real_time"}
        for field in set(blocked_data.keys()) - unique_fields:
            self.assertEqual(blocked_data[field], control_data[field], field)


class EventInvitationListVisibilityTestCase(APITestCase):
    """Final review (#2996) — ``EventInvitationViewSet.list`` used to return every invitation
    row in the game to any authenticated caller, bypassing both the block/mute exclusion the
    event-visibility side already applies AND any notion of "is this your invitation to see"
    at all. This locks down the scoping fix: only the invitee, the event's host(s), and staff
    may list a given invitation row, and a blocked/muted inviter is excluded even for the
    invitee they targeted.
    """

    def setUp(self) -> None:
        self.account = AccountFactory()
        identity = CharacterSheetFactory()
        self.invitee_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=identity.character,
            player_data__account=self.account,
        )
        self.invitee_persona = identity.primary_persona

        self.inviter_account = AccountFactory()
        inviter_identity = CharacterSheetFactory()
        self.inviter_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=inviter_identity.character,
            player_data__account=self.inviter_account,
        )
        self.inviter_persona = inviter_identity.primary_persona

        self.event = EventFactory(is_public=False)
        EventHostFactory(event=self.event, persona=self.inviter_persona)
        self.invitation = EventInvitationFactory(
            event=self.event,
            target_persona=self.invitee_persona,
            invited_by=self.inviter_persona,
        )

        self.list_url = f"/api/events/invitations/?event={self.event.id}"

    def _invitation_ids(self, response) -> list[int]:
        results = response.data.get("results", response.data)
        return [row["id"] for row in results]

    def test_anonymous_cannot_list(self) -> None:
        response = self.client.get(self.list_url)
        self.assertIn(
            response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        )

    def test_invitee_sees_their_own_invitation(self) -> None:
        self.client.force_authenticate(user=self.account)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(self.invitation.id, self._invitation_ids(response))

    def test_host_sees_the_invitation_they_sent(self) -> None:
        self.client.force_authenticate(user=self.inviter_account)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(self.invitation.id, self._invitation_ids(response))

    def test_unrelated_third_party_does_not_see_the_invitation(self) -> None:
        """The pre-fix bug: an unrelated authenticated caller could list ANY invitation."""
        third_party = AccountFactory()
        third_identity = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry__character_sheet__character=third_identity.character,
            player_data__account=third_party,
        )
        self.client.force_authenticate(user=third_party)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn(self.invitation.id, self._invitation_ids(response))

    def test_staff_sees_the_invitation(self) -> None:
        staff = AccountFactory(is_staff=True)
        self.client.force_authenticate(user=staff)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(self.invitation.id, self._invitation_ids(response))

    def test_block_excludes_the_invitation_from_the_invitees_list(self) -> None:
        Block.objects.create(
            owner=self.invitee_tenure.player_data,
            blocked_player=self.inviter_tenure.player_data,
            account_level=True,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn(self.invitation.id, self._invitation_ids(response))

    def test_mute_excludes_the_invitation_from_the_muters_list(self) -> None:
        Mute.objects.create(
            owner=self.invitee_tenure.player_data,
            muted_persona=PersonaFactory(),
            muted_player=self.inviter_tenure.player_data,
            account_level=True,
        )
        self.client.force_authenticate(user=self.account)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn(self.invitation.id, self._invitation_ids(response))


class EventDetailQueryCountTestCase(APITestCase):
    """Regression guard for the per-event N+1 in ``get_is_gm``.

    Prior implementation fired one ``Scene.objects.filter(...).exists()`` per
    detail view. After the refactor, ``EventViewSet.get_serializer_context``
    pre-computes ``viewer_gm_event_ids`` once per request, so ``get_is_gm`` is
    a set-membership check (zero queries) regardless of how many events the
    user is GM for.
    """

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

        # Make the requesting user a scene GM for several events so the
        # viewer-GM set has multiple rows. The new implementation should
        # remain O(1) in queries even as this set grows.
        self.target_event = EventFactory(status=EventStatus.SCHEDULED)
        EventHostFactory(event=self.target_event)
        start_event(self.target_event)
        target_scene = Scene.objects.get(event=self.target_event)
        SceneParticipationFactory(scene=target_scene, account=self.account, is_gm=True)

        for _ in range(3):
            other = EventFactory(status=EventStatus.SCHEDULED)
            EventHostFactory(event=other)
            start_event(other)
            other_scene = Scene.objects.get(event=other)
            SceneParticipationFactory(scene=other_scene, account=self.account, is_gm=True)

    def test_event_retrieve_query_count_with_gm_check(self) -> None:
        """Detail endpoint query count is independent of viewer-GM set size."""
        url = f"/api/events/{self.target_event.id}/"
        # Warmup pass: prime any per-process / per-request caches that aren't
        # part of the steady-state query count (auth-backend lookups, etc.).
        warmup = self.client.get(url)
        self.assertEqual(warmup.status_code, status.HTTP_200_OK)
        self.assertTrue(warmup.data["is_gm"])

        # Lock the steady-state count. The exact number is documentary —
        # the regression invariant is that it does NOT grow with the size of
        # the viewer-GM set: increasing the loop above to 30 events should
        # leave this number unchanged. Steady-state queries:
        #   1. session lookup
        #   2. event detail (with select_related / prefetch)
        #   3. ``_get_viewer_gm_event_ids`` — single query for the GM-event set
        # The active-persona-ids lookup that previously fired here is now a
        # cached_property on the Account typeclass — populated once per
        # account per process by the warmup, free thereafter.
        with self.assertNumQueries(3):
            response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_gm"])
