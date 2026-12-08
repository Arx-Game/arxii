from django.test import tag
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
    RoomProfileFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import DramaticMomentTagFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.constants import (
    RoundStatus,
    ScenePrivacyMode,
    SceneRoundMode,
    SceneRoundStartReason,
)
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneFactory,
    SceneOwnerParticipationFactory,
    SceneParticipationFactory,
    SceneRoundFactory,
)
from world.scenes.models import Persona, Scene, SceneRound


def _create_owned_persona(account, **persona_kwargs):
    """Create a Persona whose character is owned by the given account via RosterTenure."""
    identity = CharacterSheetFactory()
    player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(account=account)
    roster_entry = RosterEntryFactory(character_sheet__character=identity.character)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    if persona_kwargs:
        return PersonaFactory(
            character_sheet=identity.character.sheet_data,
            **persona_kwargs,
        )
    return identity.primary_persona


class SceneViewSetTestCase(APITestCase):
    def setUp(self):
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

    def test_scene_list(self):
        """Test scene list endpoint returns scenes with pagination"""
        SceneFactory.create_batch(5, participants=[self.account])

        url = reverse("scene-list")
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert "results" in response.data
        assert len(response.data["results"]) == 5

        # Check structure matches SceneListSerializer
        scene_data = response.data["results"][0]
        assert "id" in scene_data
        assert "name" in scene_data
        assert "description" in scene_data
        assert "date_started" in scene_data
        assert "location" in scene_data
        assert "participants" in scene_data

    @tag("regression")
    def test_scene_list_filters_by_room(self):
        """Regression for #5403. ``?location=`` raised on a key the room's row does not have."""
        here = SceneFactory(location=RoomProfileFactory())
        SceneFactory(location=RoomProfileFactory())

        response = self.client.get(reverse("scene-list"), {"location": here.location_id})

        assert response.status_code == status.HTTP_200_OK
        assert [scene["id"] for scene in response.data["results"]] == [here.id]

    def _give_account_a_room_and_character(self, room):
        """Put ``self.account`` in control of a character standing in ``room``.

        #3069 — ``SceneViewSet.create`` now dispatches ``StartSceneAction``,
        which requires a real actor (an actively-tenured character), so scene
        creation tests need a character in the target room, not a bare account.
        """
        char = CharacterFactory(location=room)
        sheet = CharacterSheetFactory(character=char)
        player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(
            account=self.account,
        )
        roster_entry = RosterEntryFactory(character_sheet=sheet)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
        set_selected_entry(player_data, roster_entry)
        return char

    @suppress_permission_errors
    def test_scene_creation_derives_privacy_and_joins_if_already_active(self):
        """#3069 — web create converges on StartSceneAction: derived privacy + idempotent join.

        A private room's scene comes back PRIVATE (not the model's PUBLIC
        default), and re-posting to an already-active room joins the actor
        as a participant instead of erroring (matching telnet's ``scene``
        command, which the web path now shares a seam with).
        """
        room = ObjectDBFactory(
            db_key="hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        # Rooms are publicly listed by default (RoomProfile.is_public=True) —
        # mark this one not publicly listed so privacy derivation has
        # something non-default to prove.
        RoomProfileFactory(objectdb=room, is_public=False)
        self._give_account_a_room_and_character(room)

        url = reverse("scene-list")
        data = {"location_id": room.id}
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["privacy_mode"] == ScenePrivacyMode.PRIVATE, response.data
        scene_id = response.data["id"]

        # Re-posting while the scene is still active joins rather than erroring.
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["id"] == scene_id

        scene = Scene.objects.get(pk=scene_id)
        assert scene.participations.filter(account=self.account).exists()

    @suppress_permission_errors
    def test_scene_creation_enrolls_other_present_pc_as_co_owner(self):
        """#3069 — a second PC present in the room is also granted co-ownership.

        Proves the web create path reaches ``add_present_as_co_owners`` (via
        ``StartSceneAction``), not just a solo ``SceneParticipation`` row for
        the requester — the enrollment the old bespoke ``Scene.objects.create``
        skipped entirely. Mirrors
        ``actions.tests.test_scene_actions.StartSceneActionTests.test_second_present_pc_also_becomes_co_owner``.
        """
        room = ObjectDBFactory(
            db_key="tavern",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self._give_account_a_room_and_character(room)

        other_account = AccountFactory()
        other_char = CharacterFactory(location=room)
        other_sheet = CharacterSheetFactory(character=other_char)
        other_player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(
            account=other_account,
        )
        RosterTenureFactory(
            player_data=other_player_data,
            roster_entry=RosterEntryFactory(character_sheet=other_sheet),
        )

        url = reverse("scene-list")
        response = self.client.post(url, {"location_id": room.id}, format="json")
        assert response.status_code == status.HTTP_201_CREATED

        scene = Scene.objects.get(pk=response.data["id"])
        assert scene.participations.filter(account=other_account, is_owner=True).exists()

    @suppress_permission_errors
    def test_scene_creation_not_blocked_by_battle_only_scene(self):
        """A room holding ONLY a staged battle's backing Scene is not "occupied" (#2010 review).

        The collision check (now ``StartSceneAction`` -> ``ensure_scene_for_location``, via
        ``Scene.objects.active_for_room``) must exclude battle-backed scenes the same way
        ``get_active_scene`` does -- a GM's battle map must never prevent a real RP scene
        from starting in that room.
        """
        from world.battles.staging import stage_battle

        room = ObjectDBFactory(
            db_key="warfront",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self._give_account_a_room_and_character(room)
        stage_battle(name="Siege of the Hall", location=room)

        url = reverse("scene-list")
        response = self.client.post(url, {"location_id": room.id}, format="json")
        assert response.status_code == status.HTTP_201_CREATED

    @tag("regression")
    @suppress_permission_errors
    def test_scene_creation_acts_as_the_selected_character(self):
        """Regression for #5288. Starting a scene took ``.first()`` of the characters the
        account plays, so a player whose selected character stood in another room than her
        first one was told she was not in the room. The selected character acts."""
        elsewhere = ObjectDBFactory(db_key="far", db_typeclass_path="typeclasses.rooms.Room")
        here = ObjectDBFactory(db_key="near", db_typeclass_path="typeclasses.rooms.Room")
        self._give_account_a_room_and_character(elsewhere)
        selected = self._give_account_a_room_and_character(here)

        response = self.client.post(reverse("scene-list"), {"location_id": here.id}, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert Scene.objects.get(pk=response.data["id"]).room == here
        assert selected.location == here

    @suppress_permission_errors
    def test_scene_creation_without_active_character_400s(self):
        """#3069 — an account with no actively-tenured character gets a clean 400.

        ``StartSceneAction`` needs a real actor; a web-only account with no
        played character can't supply one.
        """
        room = ObjectDBFactory(
            db_key="empty-handed",
            db_typeclass_path="typeclasses.rooms.Room",
        )

        url = reverse("scene-list")
        response = self.client.post(url, {"location_id": room.id}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Scene.objects.filter(location_id=room.pk).exists()

    def test_scene_list_filtering(self):
        """Test scene filtering by is_active and privacy_mode"""
        # Clear any existing scenes from previous tests
        Scene.objects.all().delete()

        active_scene = SceneFactory(is_active=True)
        inactive_scene = SceneFactory(is_active=False)
        private_scene = SceneFactory(
            is_active=True,
            privacy_mode=ScenePrivacyMode.PRIVATE,
        )

        # Filter by active scenes
        url = reverse("scene-list")
        response = self.client.get(url, {"is_active": "true"})
        assert response.status_code == status.HTTP_200_OK
        active_ids = [scene["id"] for scene in response.data["results"]]
        assert active_scene.id in active_ids
        assert inactive_scene.id not in active_ids

        # Filter by public scenes
        response = self.client.get(
            url,
            {"privacy_mode": ScenePrivacyMode.PUBLIC},
        )
        assert response.status_code == status.HTTP_200_OK
        public_ids = [scene["id"] for scene in response.data["results"]]
        assert active_scene.id in public_ids
        assert inactive_scene.id in public_ids
        assert private_scene.id not in public_ids

    def test_scene_status_filters_and_visibility(self):
        """Scenes can be filtered by status and hide private scenes."""
        Scene.objects.all().delete()
        active = SceneFactory(is_active=True)
        completed = SceneFactory(is_active=True)
        completed.finish_scene()
        upcoming = SceneFactory(is_active=False)
        upcoming.date_started = timezone.now() + timezone.timedelta(days=1)
        upcoming.save()
        private_scene = SceneFactory(
            is_active=True,
            privacy_mode=ScenePrivacyMode.PRIVATE,
        )

        url = reverse("scene-list")
        response = self.client.get(url)
        ids = [s["id"] for s in response.data["results"]]
        assert active.id in ids
        assert completed.id in ids
        assert upcoming.id in ids
        assert private_scene.id not in ids

        response = self.client.get(url, {"status": "active"})
        ids = [s["id"] for s in response.data["results"]]
        assert ids == [active.id]

        response = self.client.get(url, {"status": "completed"})
        ids = [s["id"] for s in response.data["results"]]
        assert ids == [completed.id]

        response = self.client.get(url, {"status": "upcoming"})
        ids = [s["id"] for s in response.data["results"]]
        assert ids == [upcoming.id]

    def _scenes_found(self, **params):
        response = self.client.get(reverse("scene-list"), params)
        return sorted(s["id"] for s in response.data["results"])

    def test_scene_list_search_by_gm_and_player(self):
        """An account filters scenes by its own number as GM, player or participant."""
        Scene.objects.all().delete()
        ran = SceneFactory()
        SceneParticipationFactory(scene=ran, account=self.account, is_gm=True)
        played = SceneFactory()
        SceneParticipationFactory(scene=played, account=self.account)

        assert self._scenes_found(gm=self.account.id) == [ran.id]
        assert self._scenes_found(player=self.account.id) == [played.id]
        assert self._scenes_found(participant=self.account.id) == sorted([ran.id, played.id])

    @tag("regression")
    def test_another_accounts_number_finds_no_more_than_a_number_nobody_has(self):
        """Regression for #5403. The filters said which scenes one player had been in."""
        Scene.objects.all().delete()
        other = AccountFactory()
        scene = SceneFactory()
        SceneParticipationFactory(scene=scene, account=other, is_gm=True)
        SceneParticipationFactory(scene=SceneFactory(), account=other)

        for name in ("participant", "gm", "player"):
            with self.subTest(name=name):
                assert self._scenes_found(**{name: other.id}) == []
                assert self._scenes_found(**{name: other.id + 999}) == []
        detail = reverse("scene-detail", args=[scene.id])
        assert self.client.get(detail, {"participant": other.id}).status_code == 404

        self.client.force_authenticate(user=AccountFactory(is_staff=True))
        assert self._scenes_found(gm=other.id) == [scene.id]

    def test_scene_detail(self):
        """Test scene detail endpoint returns full scene data"""
        scene = SceneFactory(participants=[self.account])
        persona = PersonaFactory()
        InteractionFactory(scene=scene, persona=persona)

        url = reverse("scene-detail", kwargs={"pk": scene.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK

        # Check structure matches SceneDetailSerializer
        data = response.data
        assert data["id"] == scene.id
        assert data["name"] == scene.name
        assert "personas" in data
        assert "participants" in data

    def test_scenes_spotlight(self):
        """Test spotlight endpoint returns in_progress and recent scenes"""
        # Create active scenes
        active_scenes = SceneFactory.create_batch(3, is_active=True)

        # Create recently finished scenes
        finished_scenes = SceneFactory.create_batch(2, is_active=False)
        for scene in finished_scenes:
            scene.finish_scene()

        # Create old finished scene (should not appear)
        old_scene = SceneFactory(is_active=False)
        old_scene.finish_scene()
        # Manually set old date
        from django.utils import timezone

        old_scene.date_finished = timezone.now() - timezone.timedelta(days=10)
        old_scene.save()

        url = reverse("scene-spotlight")
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert "in_progress" in response.data
        assert "recent" in response.data

        # Check in_progress scenes
        in_progress_ids = [s["id"] for s in response.data["in_progress"]]
        for scene in active_scenes:
            assert scene.id in in_progress_ids

        # Check recent scenes
        recent_ids = [s["id"] for s in response.data["recent"]]
        for scene in finished_scenes:
            assert scene.id in recent_ids

        # Old scene should not appear
        assert old_scene.id not in recent_ids

    def test_scene_finish(self):
        """Test finishing an active scene"""
        scene = SceneFactory(is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account, is_owner=True)

        url = reverse("scene-finish", kwargs={"pk": scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_200_OK

        # Refresh from database
        scene.refresh_from_db()
        assert not scene.is_active
        assert scene.date_finished is not None


def _setup_owner_with_character(account):
    """Create a Character in a Room associated with account via RosterTenure.

    Returns (character, room).  The character's location is set to the room
    so that action.run(actor=character) can find the room's active scene.
    """
    room = ObjectDBFactory(
        db_key=f"Room_{account.username}",
        db_typeclass_path="typeclasses.rooms.Room",
    )
    char = CharacterFactory(location=room)
    sheet = CharacterSheetFactory(character=char)
    player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(account=account)
    roster_entry = RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    set_selected_entry(player_data, roster_entry)
    return char, room


class SetRoundModeViewTestCase(APITestCase):
    """Tests for POST /api/scenes/{id}/set-round-mode/ (#1445)."""

    def setUp(self):
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)
        self.char, self.room = _setup_owner_with_character(self.account)
        self.scene = SceneFactory(room=self.room, is_active=True)
        SceneOwnerParticipationFactory(scene=self.scene, account=self.account)
        self.round = SceneRoundFactory(
            room=RoomProfileFactory(objectdb=self.room),
            scene=self.scene,
            status=RoundStatus.DECLARING,
            round_number=1,
            mode=SceneRoundMode.POSE_ORDER,
        )

    def test_owner_set_mode_strict_returns_200(self):
        """Owner POSTs mode:strict → 200 and the round mode is STRICT."""
        url = reverse("scene-set-round-mode", kwargs={"pk": self.scene.pk})
        response = self.client.post(url, {"mode": "strict"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        self.round.refresh_from_db()
        assert self.round.mode == SceneRoundMode.STRICT

    def test_owner_response_contains_scene_data(self):
        """Owner success returns the serialized scene (SceneDetailSerializer shape)."""
        url = reverse("scene-set-round-mode", kwargs={"pk": self.scene.pk})
        response = self.client.post(url, {"mode": "open"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert "id" in response.data
        assert response.data["id"] == self.scene.pk

    def test_non_owner_non_staff_gets_403(self):
        """A different authenticated account that isn't a scene GM/owner gets 403."""
        other_account = AccountFactory()
        self.client.force_authenticate(user=other_account)
        url = reverse("scene-set-round-mode", kwargs={"pk": self.scene.pk})
        response = self.client.post(url, {"mode": "strict"}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_danger_round_mode_change_succeeds(self):
        """#1466: a danger round is an ordinary STRICT round — there is no DANGER-specific
        mode-change block, so setting the mode succeeds (200) when no deferreds are pending."""
        # Replace the existing round with a DANGER round (STRICT, like a real acute round).
        self.round.delete()
        rnd = SceneRound.objects.create(
            room=RoomProfileFactory(objectdb=self.room),
            scene=self.scene,
            status=RoundStatus.DECLARING,
            round_number=1,
            start_reason=SceneRoundStartReason.DANGER,
            mode=SceneRoundMode.STRICT,
        )
        url = reverse("scene-set-round-mode", kwargs={"pk": self.scene.pk})
        response = self.client.post(url, {"mode": "pose_order"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        rnd.refresh_from_db()
        assert rnd.mode == SceneRoundMode.POSE_ORDER

    @tag("regression")
    def test_acts_as_the_selected_character_not_the_first_on_the_account(self):
        """Regression for #5288. The action ran as ``.first()`` of the characters the account
        plays, which stood outside the scene's room; the selected character is the actor."""
        account = AccountFactory()
        self.client.force_authenticate(user=account)
        _setup_owner_with_character(account)  # a first character, in another room
        _char, room = _setup_owner_with_character(account)  # the selected one
        scene = SceneFactory(room=room, is_active=True)
        SceneOwnerParticipationFactory(scene=scene, account=account)
        SceneRoundFactory(
            room=RoomProfileFactory(objectdb=room),
            scene=scene,
            status=RoundStatus.DECLARING,
            round_number=1,
            mode=SceneRoundMode.POSE_ORDER,
        )

        url = reverse("scene-set-round-mode", kwargs={"pk": scene.pk})
        response = self.client.post(url, {"mode": "strict"}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data

    def test_no_active_character_returns_400(self):
        """Account with no active roster tenure → 400 'No active character.'"""
        bare_account = AccountFactory()
        self.client.force_authenticate(user=bare_account)
        # Make bare_account a scene owner at the DRF permission layer so we get
        # through IsSceneGMOrOwnerOrStaff, then hit the actor-resolution branch.
        SceneOwnerParticipationFactory(scene=self.scene, account=bare_account)
        url = reverse("scene-set-round-mode", kwargs={"pk": self.scene.pk})
        response = self.client.post(url, {"mode": "open"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "No active character."

    def test_scene_detail_active_round_null_when_none(self):
        self.round.delete()
        self.client.force_authenticate(self.account)
        resp = self.client.get(f"/api/scenes/{self.scene.id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.data["active_round"])

    def test_scene_detail_active_round_payload(self):
        self.round.delete()
        rnd = SceneRound.objects.create(
            room=RoomProfileFactory(objectdb=self.scene.room),
            scene=self.scene,
            mode=SceneRoundMode.STRICT,
            advance_quorum_pct=50,
            max_actions_per_round=2,
            per_target_repeat_lock=True,
            start_reason=SceneRoundStartReason.OPT_IN,
        )
        self.client.force_authenticate(self.account)
        resp = self.client.get(f"/api/scenes/{self.scene.id}/")
        ar = resp.data["active_round"]
        self.assertEqual(ar["mode"], SceneRoundMode.STRICT)
        self.assertEqual(ar["advance_quorum_pct"], 50)
        self.assertEqual(ar["max_actions_per_round"], 2)
        self.assertTrue(ar["per_target_repeat_lock"])
        self.assertEqual(ar["round_number"], rnd.round_number)
        self.assertFalse(ar["is_danger"])

    def test_scene_detail_active_round_is_danger(self):
        self.round.delete()
        SceneRound.objects.create(
            room=RoomProfileFactory(objectdb=self.scene.room),
            scene=self.scene,
            start_reason=SceneRoundStartReason.DANGER,
        )
        self.client.force_authenticate(self.account)
        resp = self.client.get(f"/api/scenes/{self.scene.id}/")
        self.assertTrue(resp.data["active_round"]["is_danger"])


class PersonaViewSetTestCase(APITestCase):
    def setUp(self):
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

    def test_persona_list(self):
        """Test persona list with pagination"""
        Persona.objects.all().delete()
        identity = CharacterSheetFactory()
        player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(
            account=self.account,
        )
        roster_entry = RosterEntryFactory(character_sheet__character=identity.character)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
        PersonaFactory.create_batch(
            3,
            character_sheet=identity.character.sheet_data,
        )

        url = reverse("persona-list")
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert "results" in response.data
        # 3 established personas + 1 primary persona from CharacterSheetFactory
        assert len(response.data["results"]) == 4

    def test_persona_filtering_by_scene(self):
        """Test filtering personas by scene via interactions"""
        # Clear any existing data
        Persona.objects.all().delete()
        Scene.objects.all().delete()

        scene1 = SceneFactory(participants=[self.account])
        scene2 = SceneFactory(participants=[self.account])
        persona1 = _create_owned_persona(self.account)
        persona2 = _create_owned_persona(self.account)

        # Create interactions to link personas to scenes (scene filter uses interactions)
        InteractionFactory(scene=scene1, persona=persona1)
        InteractionFactory(scene=scene2, persona=persona2)

        url = reverse("persona-list")
        response = self.client.get(url, {"scene": scene1.id})

        assert response.status_code == status.HTTP_200_OK
        persona_ids = [p["id"] for p in response.data["results"]]
        assert persona1.id in persona_ids
        assert persona2.id not in persona_ids

    def test_persona_detail(self):
        """Test persona detail endpoint"""
        persona = _create_owned_persona(self.account)

        url = reverse("persona-detail", kwargs={"pk": persona.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == persona.id
        assert response.data["name"] == persona.name


class SceneListQueryCountTests(APITestCase):
    """Lock the query count on the scene list endpoint.

    Regression guard for the previous N+1 in
    ``SceneListSerializer.get_participants``, one Persona query per scene. The
    serializer loads the writers and moment tags once for the whole page, so the
    query count stays the same however many scenes are listed.
    """

    def setUp(self):
        Scene.objects.all().delete()
        Persona.objects.all().delete()
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

        # Five scenes, each with two interactions written by two different
        # personas. Without the prefetch, the list endpoint fires one
        # Persona query per scene (5 extra queries). With the prefetch the
        # personas are reachable from the interactions list directly.
        for _ in range(5):
            scene = SceneFactory(participants=[self.account])
            persona_a = PersonaFactory()
            persona_b = PersonaFactory()
            InteractionFactory(scene=scene, persona=persona_a)
            InteractionFactory(scene=scene, persona=persona_b)

    def test_list_endpoint_query_count_constant_with_scenes(self):
        """Scene list query count is constant in scene count (no per-scene
        Persona query inside the participants serializer)."""
        url = reverse("scene-list")

        # Warm up: prime auth + ContentType caches so the assertNumQueries
        # block sees only the steady-state queries for the list endpoint.
        warmup = self.client.get(url)
        assert warmup.status_code == status.HTTP_200_OK
        assert len(warmup.data["results"]) == 5

        # Steady-state hot-cache queries for the authenticated, non-staff
        # list path:
        #   1. SELECT user/session (auth)
        #   2. SELECT COUNT(*) for the paginator
        #   3. SELECT scenes (page) with privacy/participant filter
        #   4. SELECT each scene's writers (all scenes at once)
        #   5. SELECT those personas
        #   6. SELECT dramatic moment tags (all scenes at once)
        with self.assertNumQueries(6):
            response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK

        # Sanity check: each scene reports its two participants.
        assert len(response.data["results"]) == 5
        for scene_data in response.data["results"]:
            assert len(scene_data["participants"]) == 2


class SceneLogRereadTests(APITestCase):
    """A scene read once answers a later read from the rows as they are now."""

    def setUp(self):
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)
        self.scene = SceneFactory(participants=[self.account])

    def _read_every_way(self):
        detail = self.client.get(reverse("scene-detail", kwargs={"pk": self.scene.pk}))
        listing = self.client.get(reverse("scene-list"))
        spotlight = self.client.get(reverse("scene-spotlight"))
        listed = next(row for row in listing.data["results"] if row["id"] == self.scene.pk)
        lit = next(row for row in spotlight.data["in_progress"] if row["id"] == self.scene.pk)
        return detail.data, [detail.data, listed, lit]

    @tag("regression")
    def test_poses_and_moment_tags_written_after_a_read_are_shown(self):
        """Regression for #3771.

        A scene first read with no poses kept an empty participant list (and no
        dramatic moment count) until the server restarted.
        """
        detail, rows = self._read_every_way()
        self.assertEqual(detail["personas"], [])
        self.assertEqual([row["participants"] for row in rows], [[], [], []])

        persona = PersonaFactory()
        InteractionFactory(scene=self.scene, persona=persona)

        detail, rows = self._read_every_way()
        self.assertEqual(
            [[p["id"] for p in row["participants"]] for row in rows], [[persona.pk]] * 3
        )
        self.assertEqual([p["id"] for p in detail["personas"]], [persona.pk])

        DramaticMomentTagFactory(scene=self.scene, character_sheet=persona.character_sheet)

        _detail, rows = self._read_every_way()
        counts = [row["participants"][0]["dramatic_moment_count"] for row in rows]
        self.assertEqual(counts, [1, 1, 1])
