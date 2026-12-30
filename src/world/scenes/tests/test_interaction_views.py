from datetime import timedelta
from unittest.mock import patch
import uuid

from django.test import tag
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import (
    CharacterResonanceFactory,
    PoseEndorsementFactory,
    PoseResonanceReachFactory,
    ResonanceFactory,
    SceneEntryEndorsementFactory,
)
from world.magic.services.gain import create_pose_endorsement
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import (
    InteractionMode,
    InteractionVisibility,
    PoseKind,
    ScenePrivacyMode,
)
from world.scenes.factories import (
    InteractionFactory,
    InteractionReactionFactory,
    InteractionReceiverFactory,
    PlaceFactory,
    SceneFactory,
)
from world.scenes.models import (
    Interaction,
    InteractionAction,
    InteractionFavorite,
    InteractionTargetPersona,
    InteractionThread,
    SceneParticipation,
)
from world.scenes.reaction_toggle_services import (
    toggle_interaction_favorite,
    toggle_interaction_reaction,
)
from world.scenes.thread_services import thread_anchor_id


class InteractionViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        # Build the full identity chain: Account -> PlayerData -> RosterTenure
        # -> RosterEntry -> CharacterSheet -> Persona (PRIMARY, auto-created
        # by CharacterSheetFactory; no CharacterIdentity model anymore —
        # merged into CharacterSheet in the 2026-04 refactor)
        cls.account = AccountFactory()
        cls.character = CharacterFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

        cls.other_account = AccountFactory()
        cls.other_character = CharacterFactory()
        cls.other_roster_entry = RosterEntryFactory(character_sheet__character=cls.other_character)
        cls.other_player_data = PlayerDataFactory(account=cls.other_account)
        cls.other_tenure = RosterTenureFactory(
            player_data=cls.other_player_data,
            roster_entry=cls.other_roster_entry,
        )
        cls.other_identity = CharacterSheetFactory(character=cls.other_character)
        cls.other_persona = cls.other_identity.primary_persona

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)

    def test_list_interactions(self) -> None:
        """Authenticated users can list interactions."""
        InteractionFactory(persona=self.persona)
        InteractionFactory(persona=self.other_persona)
        url = reverse("interaction-list")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 2

    def test_filter_by_persona(self) -> None:
        """Interactions can be filtered by persona."""
        InteractionFactory(persona=self.persona)
        InteractionFactory(persona=self.other_persona)
        url = reverse("interaction-list")
        response = self.client.get(url, {"persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 1
        assert response.data["results"][0]["persona"]["name"] == self.persona.name

    def test_toggle_favorite_create_and_remove(self) -> None:
        """Posting to favorites creates, posting again removes."""
        interaction = InteractionFactory(persona=self.persona)
        url = reverse("interactionfavorite-list")
        # A favorite is the character's the tab plays (#5593).
        self.client.credentials(HTTP_X_CHARACTER_ID=str(self.character.pk))

        # Create favorite
        response = self.client.post(url, {"interaction": interaction.pk}, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert InteractionFavorite.objects.filter(
            interaction=interaction,
            roster_entry=self.roster_entry,
        ).exists()

        # Toggle off
        response = self.client.post(url, {"interaction": interaction.pk}, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert not InteractionFavorite.objects.filter(
            interaction=interaction,
            roster_entry=self.roster_entry,
        ).exists()

    def test_delete_own_recent_interaction(self) -> None:
        """Writer can delete their own recent interaction."""
        interaction = InteractionFactory(persona=self.persona)
        url = reverse("interaction-detail", kwargs={"pk": interaction.pk})
        response = self.client.delete(url)
        assert response.status_code == status.HTTP_204_NO_CONTENT

    @suppress_permission_errors
    def test_cannot_delete_others_interaction(self) -> None:
        """Non-writer cannot delete another user's interaction.

        With privacy filtering, if the interaction is not visible to the user
        (not writer, not receiver, not in a public scene), it returns 404
        rather than 403 to avoid leaking existence. If the interaction IS
        visible (e.g. via receiver membership), the permission check returns 403.
        """
        # Interaction without receiver membership - returns 404 (not in queryset)
        interaction = InteractionFactory(
            persona=self.other_persona,
            mode="whisper",
        )
        url = reverse("interaction-detail", kwargs={"pk": interaction.pk})
        response = self.client.delete(url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

        # Interaction with receiver membership - returns 403 (visible but not writer)
        visible_interaction = InteractionFactory(persona=self.other_persona)
        InteractionReceiverFactory(
            interaction=visible_interaction,
            persona=self.persona,
        )
        url = reverse("interaction-detail", kwargs={"pk": visible_interaction.pk})
        response = self.client.delete(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_mark_interaction_as_very_private(self) -> None:
        """Receiver or writer can mark interaction as very_private."""
        interaction = InteractionFactory(persona=self.persona)
        InteractionReceiverFactory(
            interaction=interaction,
            persona=self.persona,
        )
        url = reverse("interaction-mark-private", kwargs={"pk": interaction.pk})
        response = self.client.post(url)
        assert response.status_code == status.HTTP_200_OK
        interaction.refresh_from_db()
        assert interaction.visibility == InteractionVisibility.VERY_PRIVATE

    def test_retrieve_interaction_detail_includes_receivers(self) -> None:
        """Detail view includes receiver data."""
        interaction = InteractionFactory(persona=self.persona)
        InteractionReceiverFactory(
            interaction=interaction,
            persona=self.other_persona,
        )
        url = reverse("interaction-detail", kwargs={"pk": interaction.pk})
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert "receivers" in response.data
        assert len(response.data["receivers"]) == 1


class InteractionCompanionAttributionTests(APITestCase):
    """Companion pose attribution (#3294): serializer payload + block-exclusion parity.

    The attribution FK is purely cosmetic — feed exclusion (block/mute) must key on
    the author persona/tenure exactly as a normal pose, never on the companion.
    """

    def _side(self):
        account = AccountFactory()
        player_data, _ = PlayerData.objects.get_or_create(account=account)
        entry = RosterEntryFactory()
        RosterTenureFactory(player_data=player_data, roster_entry=entry)
        sheet = entry.character_sheet
        return account, player_data, sheet, sheet.primary_persona

    def setUp(self) -> None:
        from world.companions.factories import CompanionFactory

        self.owner_account, self.owner_pd, self.owner_sheet, self.owner_face = self._side()
        self.viewer_account, self.viewer_pd, _viewer_sheet, self.viewer_face = self._side()
        self.client.force_authenticate(user=self.viewer_account)

        self.companion = CompanionFactory(owner=self.owner_sheet, name="Fang")
        self.interaction = InteractionFactory(
            persona=self.owner_face,
            attributed_companion=self.companion,
            content="Fang growls at the intruder.",
        )

    def test_serializer_includes_attributed_companion(self) -> None:
        url = reverse("interaction-list")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        row = next(r for r in response.data["results"] if r["id"] == self.interaction.pk)
        assert row["attributed_companion"] == {"id": self.companion.pk, "name": "Fang"}

    def test_normal_pose_has_no_attributed_companion(self) -> None:
        plain = InteractionFactory(persona=self.owner_face, content="waves.")
        url = reverse("interaction-list")
        response = self.client.get(url)
        row = next(r for r in response.data["results"] if r["id"] == plain.pk)
        assert row["attributed_companion"] is None

    def test_block_excludes_companion_attributed_pose_same_as_normal_pose(self) -> None:
        """A blocked owner's companion pose is excluded exactly like a normal pose."""
        from world.scenes.models import Block

        Block.objects.create(
            owner=self.viewer_pd,
            blocked_player=self.owner_pd,
            blocker_persona=self.viewer_face,
            blocked_persona=self.owner_face,
        )
        url = reverse("interaction-list")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in response.data["results"]}
        assert self.interaction.pk not in ids


class InteractionFeedPrivacyTests(APITestCase):
    """Receiver-scoped interactions must never leak through scene-level visibility.

    Regression for the public-scene leak: whispers and table talk in a PUBLIC
    scene were readable by everyone in the persisted feed (list + retrieve),
    even though the real-time push only went to writer + receivers.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        def build_account():
            account = AccountFactory()
            character = CharacterFactory()
            roster_entry = RosterEntryFactory(character_sheet__character=character)
            player_data = PlayerDataFactory(account=account)
            RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
            return account, roster_entry.character_sheet.primary_persona

        cls.writer_account, cls.writer_persona = build_account()
        cls.receiver_account, cls.receiver_persona = build_account()
        cls.outsider_account, cls.outsider_persona = build_account()
        cls.staff_account = AccountFactory(is_staff=True)

        cls.public_scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        cls.pose = InteractionFactory(
            persona=cls.writer_persona,
            mode=InteractionMode.POSE,
            scene=cls.public_scene,
        )
        cls.whisper = InteractionFactory(
            persona=cls.writer_persona,
            mode=InteractionMode.WHISPER,
            scene=cls.public_scene,
        )
        InteractionReceiverFactory(interaction=cls.whisper, persona=cls.receiver_persona)
        cls.place = PlaceFactory()
        cls.table_talk = InteractionFactory(
            persona=cls.writer_persona,
            mode=InteractionMode.SAY,
            scene=cls.public_scene,
            place=cls.place,
        )
        InteractionReceiverFactory(interaction=cls.table_talk, persona=cls.receiver_persona)

    def _result_ids(self, response) -> set[int]:
        return {row["id"] for row in response.data["results"]}

    def test_outsider_list_excludes_whisper_and_table_talk(self) -> None:
        self.client.force_authenticate(user=self.outsider_account)
        response = self.client.get(reverse("interaction-list"))
        assert response.status_code == status.HTTP_200_OK
        ids = self._result_ids(response)
        assert self.pose.pk in ids
        assert self.whisper.pk not in ids
        assert self.table_talk.pk not in ids

    def test_outsider_cannot_retrieve_whisper(self) -> None:
        self.client.force_authenticate(user=self.outsider_account)
        url = reverse("interaction-detail", kwargs={"pk": self.whisper.pk})
        response = self.client.get(url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_receiver_list_includes_whisper_and_table_talk(self) -> None:
        self.client.force_authenticate(user=self.receiver_account)
        response = self.client.get(reverse("interaction-list"))
        assert response.status_code == status.HTTP_200_OK
        ids = self._result_ids(response)
        assert self.whisper.pk in ids
        assert self.table_talk.pk in ids

    def test_writer_list_includes_own_whisper(self) -> None:
        self.client.force_authenticate(user=self.writer_account)
        response = self.client.get(reverse("interaction-list"))
        assert response.status_code == status.HTTP_200_OK
        assert self.whisper.pk in self._result_ids(response)

    def test_staff_sees_whisper_but_not_very_private(self) -> None:
        very_private = InteractionFactory(
            persona=self.writer_persona,
            mode=InteractionMode.WHISPER,
            scene=self.public_scene,
            visibility=InteractionVisibility.VERY_PRIVATE,
        )
        InteractionReceiverFactory(interaction=very_private, persona=self.receiver_persona)
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.get(reverse("interaction-list"))
        assert response.status_code == status.HTTP_200_OK
        ids = self._result_ids(response)
        assert self.whisper.pk in ids
        assert very_private.pk not in ids

    def test_no_persona_feed_excludes_whisper_and_table_talk(self) -> None:
        """An account with no personas gets the public-only branch, minus receiver-scoped rows."""
        bare_account = AccountFactory()
        self.client.force_authenticate(user=bare_account)
        response = self.client.get(reverse("interaction-list"))
        assert response.status_code == status.HTTP_200_OK
        ids = self._result_ids(response)
        assert self.pose.pk in ids
        assert self.whisper.pk not in ids
        assert self.table_talk.pk not in ids


class PoseSubmitViewTests(APITestCase):
    """View-layer integration tests for the submit_pose endpoint.

    Uses setUpTestData for the identity chain and setUp for per-test flush.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        # Flush the idmapper BEFORE any factory call: shard-ordered CI runs leave
        # cached ObjectDB instances whose __dict__ carries a DbHolder (.db/.ndb),
        # which breaks the TestData descriptor's deepcopy on first access.
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        cls.account = AccountFactory()
        cls.character = CharacterFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

        cls.other_account = AccountFactory()
        cls.other_character = CharacterFactory()
        cls.other_roster_entry = RosterEntryFactory(
            character_sheet__character=cls.other_character,
        )
        cls.other_player_data = PlayerDataFactory(account=cls.other_account)
        cls.other_tenure = RosterTenureFactory(
            player_data=cls.other_player_data,
            roster_entry=cls.other_roster_entry,
        )
        cls.other_identity = CharacterSheetFactory(character=cls.other_character)
        cls.other_persona = cls.other_identity.primary_persona

    def setUp(self) -> None:
        # Flush all SharedMemoryModel caches to prevent identity-map contamination
        # across tests when SQLite recycles PKs after per-test transaction rollback.
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        # Room + location wiring stays instance-level (after the TestData deepcopy)
        # so the un-deepcopyable DbHolder a Room can acquire (.ndb via active_scene)
        # never enters the class-attribute graph that setUpTestData deepcopies.
        self.room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.character.location = self.room
        self.client.force_authenticate(user=self.account)
        self.url = reverse("interaction-submit-pose")
        self.base_ts = timezone.now() - timedelta(hours=1)

    def _make_action(self, *, offset_seconds: int) -> Interaction:
        """Create an ACTION interaction at a controlled timestamp."""
        row = InteractionFactory(
            persona=self.persona,
            mode=InteractionMode.ACTION,
        )
        target_ts = self.base_ts + timedelta(seconds=offset_seconds)
        Interaction.objects.filter(pk=row.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            timestamp=target_ts,
        )
        row.timestamp = target_ts
        return row

    def test_submit_pose_auto_links_prior_actions(self) -> None:
        """POST submit-pose without action_link_ids triggers auto-link service."""
        action_a = self._make_action(offset_seconds=1)
        action_b = self._make_action(offset_seconds=2)

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A pose.",
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        pose_id = response.data["id"]
        linked_action_ids = set(
            InteractionAction.objects.filter(pose_id=pose_id).values_list(
                "action_interaction_id", flat=True
            )
        )
        assert linked_action_ids == {action_a.pk, action_b.pk}

    def test_a_failing_impulse_refresh_does_not_fail_the_pose(self) -> None:
        """The refresh is a side effect (#5177): a failure in it is logged and the pose posts."""
        with (
            # The config read is the first thing the refresh does for any poser, before it
            # decides whether this character carries anything to refresh.
            patch(
                "world.magic.services.impulses.get_corruption_config",
                side_effect=RuntimeError("boom"),
            ),
            self.assertLogs("world.magic.services.impulses", level="ERROR"),
        ):
            response = self.client.post(
                self.url,
                {
                    "client_request_id": str(uuid.uuid4()),
                    "persona_id": self.persona.pk,
                    "content": "A pose.",
                },
                format="json",
            )

        assert response.status_code == status.HTTP_201_CREATED
        assert Interaction.objects.filter(pk=response.data["id"]).exists()

    def test_submit_pose_with_explicit_action_link_ids_skips_auto_link(self) -> None:
        """When action_link_ids is provided, only those links are created (no auto-link)."""
        action_a = self._make_action(offset_seconds=1)
        action_b = self._make_action(offset_seconds=2)  # noqa: F841

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A pose with explicit link.",
                "action_link_ids": [action_a.pk],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        pose_id = response.data["id"]
        links = list(InteractionAction.objects.filter(pose_id=pose_id))
        assert len(links) == 1
        assert links[0].action_interaction_id == action_a.pk

    def test_submit_pose_with_empty_action_link_ids_creates_no_links(self) -> None:
        """When action_link_ids is explicitly [] no auto-link and no links are created."""
        self._make_action(offset_seconds=1)

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A pose that opts out of linking.",
                "action_link_ids": [],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        pose_id = response.data["id"]
        assert InteractionAction.objects.filter(pose_id=pose_id).count() == 0

    def test_validate_rejects_non_action_interaction_id(self) -> None:
        """action_link_ids containing a non-ACTION interaction id is rejected 400."""
        pose_interaction = InteractionFactory(
            persona=self.persona,
            mode=InteractionMode.POSE,
        )

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A pose.",
                "action_link_ids": [pose_interaction.pk],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_validate_rejects_persona_not_owned_by_user(self) -> None:
        """action_link_ids referencing another persona's actions is rejected 400."""
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.other_persona.pk,
                "content": "A pose.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_submit_pose_masked_records_worn_face_not_primary(self) -> None:
        """Authorship is the sheet's ACTIVE persona even when the client sends primary (#981).

        The submitted persona_id only selects the acting character — a client
        passing the primary persona while an alt/mask is worn must not unmask
        the disguise in the permanent scene record.
        """
        from world.scenes.factories import PersonaFactory
        from world.scenes.services import set_active_persona

        mask = PersonaFactory(character_sheet=self.identity, name="The Gray Hood")
        set_active_persona(self.identity, mask)

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A pose while masked.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        interaction = Interaction.objects.get(pk=response.data["id"])
        assert interaction.persona_id == mask.pk

    def test_submit_pose_unmasked_records_primary(self) -> None:
        """With no active face set, authorship stays the primary persona."""
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A bare-faced pose.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        interaction = Interaction.objects.get(pk=response.data["id"])
        assert interaction.persona_id == self.persona.pk

    def test_submit_pose_creates_interaction_in_scene(self) -> None:
        """Providing scene_id attaches the pose to that scene."""
        scene = SceneFactory(room=self.room)
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "A posed action in a scene.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["scene"] == scene.pk

    def test_submit_pose_rejects_when_actor_not_in_scenes_room(self) -> None:
        """A located scene rejects a pose from a persona whose character is elsewhere (#2156)."""
        other_room = ObjectDBFactory(
            db_key="Other Room",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        scene = SceneFactory(room=other_room)
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "A pose from the wrong room.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "scene running in the room" in response.data["detail"]

    @tag("regression")
    def test_submit_pose_to_a_scene_that_ended_says_so(self) -> None:
        """Regression for #5034. The refusal blamed the room of a character standing in it."""
        for finished, message in (
            (timezone.now(), "That scene has ended."),
            (None, "That scene has not started."),
        ):
            with self.subTest(message=message):
                scene = SceneFactory(
                    room=self.room,
                    is_active=False,
                    date_finished=finished,
                    participants=[self.account],
                )
                response = self.client.post(
                    self.url,
                    {
                        "client_request_id": str(uuid.uuid4()),
                        "persona_id": self.persona.pk,
                        "scene_id": scene.pk,
                        "content": "She bows.",
                    },
                    format="json",
                )
                assert response.status_code == status.HTTP_400_BAD_REQUEST
                assert response.data["detail"] == message

    def test_submit_pose_accepts_when_actor_in_scenes_room(self) -> None:
        """A located scene accepts a pose when the actor's character is co-located (#2156)."""
        scene = SceneFactory(room=self.room)
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "A pose from the right room.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED

    def test_submit_pose_in_a_locationless_scene_needs_participation_only(self) -> None:
        """A scene with no location takes a pose from anyone already in it (#2156, #5695)."""
        scene = SceneFactory(location=None, participants=[self.account])
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "A pose in a scene-less location.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED

    def test_submit_entry_pose_opens_reaction_window(self) -> None:
        """pose_kind=entry persists and opens a Make-an-Entrance window (#904)."""
        from world.scenes.constants import PoseKind, ReactionWindowKind
        from world.scenes.models import Interaction
        from world.scenes.reaction_models import ReactionWindow

        scene = SceneFactory(room=self.room)
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "sweeps into the hall, cloak billowing.",
                "pose_kind": PoseKind.ENTRY.value,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        interaction = Interaction.objects.get(pk=response.data["id"])
        assert interaction.pose_kind == PoseKind.ENTRY
        window = ReactionWindow.objects.get(interaction=interaction)
        assert window.kind == ReactionWindowKind.ENTRANCE
        assert window.is_open
        # #3816 Task 5: _seed_fresh_pose_caches `del`s (rather than stamps `[]`)
        # cached_reaction_windows for exactly this reason -- the window opened
        # above by `_on_created` must still show up in THIS response's reactable
        # strip, not just in the database.
        assert response.data["reaction_windows"], (
            "ENTRY pose response must carry its reactable strip"
        )

    def test_the_first_standard_pose_is_the_entrance(self) -> None:
        """The server owns ENTRY (#3867): a first line is one whatever the client sent."""
        from world.scenes.constants import PoseKind, ReactionWindowKind
        from world.scenes.models import Interaction
        from world.scenes.reaction_models import ReactionWindow

        scene = SceneFactory(room=self.room)
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "steps in from the rain.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        interaction = Interaction.objects.get(pk=response.data["id"])
        assert interaction.pose_kind == PoseKind.ENTRY
        assert (
            ReactionWindow.objects.get(interaction=interaction).kind == ReactionWindowKind.ENTRANCE
        )
        assert response.data["reaction_windows"]

    @tag("regression")
    def test_a_second_entrance_is_posted_as_a_pose(self) -> None:
        """Regression for #6106. A page that still said "Entrance" had every pose refused."""
        scene = SceneFactory(room=self.room)
        InteractionFactory(persona=self.persona, scene=scene, content="is here.")
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "sweeps in again.",
                "pose_kind": PoseKind.ENTRY.value,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert Interaction.objects.get(pk=response.data["id"]).pose_kind == PoseKind.STANDARD
        assert response.data["reaction_windows"] == []

    @tag("regression")
    def test_the_room_hears_of_an_entrance_once_it_is_saved(self) -> None:
        """Regression for #6106. The room was read before the pose was saved, so of two people
        entering at once a page could be told last that its own player had not entered."""
        scene = SceneFactory(room=self.room)
        with patch.object(type(self.room), "_broadcast_room_state", create=True) as told:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(
                    self.url,
                    {
                        "client_request_id": str(uuid.uuid4()),
                        "persona_id": self.persona.pk,
                        "scene_id": scene.pk,
                        "content": "steps in from the rain.",
                    },
                    format="json",
                )
                told.assert_not_called()
            told.assert_called()

    @tag("regression")
    def test_a_like_that_beats_the_response_is_kept(self) -> None:
        """Regression for #6106. The room has a pose before its writer's request ends, and a
        like sent in between was wiped from every page."""
        fan = AccountFactory()

        def like(*_args: object) -> None:
            toggle_interaction_reaction(
                interaction=Interaction.objects.get(content="is quick."),
                account=fan,
                emoji="\U0001f44d",
            )

        with patch("world.scenes.interaction_views._refresh_impulses_after_pose", like):
            response = self.client.post(
                self.url,
                {
                    "client_request_id": str(uuid.uuid4()),
                    "persona_id": self.persona.pk,
                    "scene_id": SceneFactory(room=self.room).pk,
                    "content": "is quick.",
                },
                format="json",
            )
        assert response.status_code == status.HTTP_201_CREATED
        assert len(Interaction.objects.get(pk=response.data["id"]).cached_reactions) == 1

    def test_submit_standard_pose_opens_no_window(self) -> None:
        from world.scenes.reaction_models import ReactionWindow

        scene = SceneFactory(room=self.room)
        # Already in the scene (#3867): only the first line is an entrance.
        InteractionFactory(persona=self.persona, scene=scene, content="is here.")
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "nods along.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert not ReactionWindow.objects.filter(interaction_id=response.data["id"]).exists()
        # Negative twin of test_submit_entry_pose_opens_reaction_window's assertion
        # above -- pins the branch distinction itself, not just the positive case.
        assert response.data["reaction_windows"] == []

    def test_unauthenticated_request_is_rejected(self) -> None:
        """Unauthenticated requests are rejected with 401 or 403."""
        self.client.force_authenticate(user=None)
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A pose.",
            },
            format="json",
        )
        assert response.status_code in {
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        }

    def test_submit_pose_response_includes_serialized_list_fields(self) -> None:
        """Response payload includes all InteractionListSerializer fields.

        This exercises the cached_* to_attr attributes (cached_receivers,
        cached_target_personas, cached_favorites, cached_reactions) that the
        freshly-created Interaction won't have from get_queryset()'s Prefetch
        pipeline. Without the empty-list assignment in submit_pose, all four
        get_* methods AttributeError here.
        """
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "A fully serialized pose.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        data = response.data
        # Fields populated from cached_receivers / cached_target_personas
        assert "receiver_persona_ids" in data
        assert data["receiver_persona_ids"] == []
        assert "target_persona_ids" in data
        assert data["target_persona_ids"] == []
        # Fields from cached_favorites / cached_reactions
        assert "is_favorited" in data
        assert data["is_favorited"] is False
        assert "reactions" in data
        assert data["reactions"] == []
        # action_links — newly-created pose has no links yet (empty list injected)
        assert "action_links" in data
        assert data["action_links"] == []

    @patch("world.scenes.interaction_services._broadcast_to_location")
    def test_submit_pose_broadcasts_to_scene_clients(self, mock_broadcast) -> None:
        """REST-submitted poses push the same InteractionPayload the WS path sends."""
        scene = SceneFactory(room=self.room)
        resp = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "A pose.",
            },
            format="json",
        )
        assert resp.status_code == 201
        assert mock_broadcast.call_count == 1
        _location, payload = mock_broadcast.call_args.args
        assert payload["id"] == resp.data["id"]
        assert payload["content"] == "A pose."
        assert payload["receiver_persona_ids"] == []

    @patch("world.scenes.interaction_services._broadcast_to_location")
    def test_submit_pose_no_broadcast_on_validation_error(self, mock_broadcast) -> None:
        resp = self.client.post(
            self.url,
            {"client_request_id": str(uuid.uuid4()), "persona_id": self.persona.pk, "content": ""},
            format="json",
        )
        assert resp.status_code == 400
        mock_broadcast.assert_not_called()

    def test_submit_pose_rejects_blank_content(self) -> None:
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "   ",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "content" in response.data

    def test_submit_pose_rejects_oversized_content(self) -> None:
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "a" * 10_001,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "content" in response.data

    def test_submit_pose_rejects_null_bytes_in_content(self) -> None:
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "hello\x00world",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "content" in response.data

    def test_submit_pose_rejects_javascript_link_in_content(self) -> None:
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "[click](javascript:void(0))",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "content" in response.data

    def test_submit_pose_accepts_markdown_link_content(self) -> None:
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "[my site](https://example.com)",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED

    def test_submit_pose_accepts_mention_content(self) -> None:
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "@Alice waves hello",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED

    @patch("actions.definitions.communication.message_location")
    def test_submit_pose_broadcasts_via_message_location(self, mock_message_location) -> None:
        """REST poses reach telnet clients too (#2156) — the same message_location

        call PoseAction.execute makes, so the room reads the named line (#5759)
        whichever surface (web/telnet) submitted the pose.
        """
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "waves at the room.",
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert mock_message_location.call_count == 1
        _caller_state, text = mock_message_location.call_args.args
        assert text == "{caller} waves at the room."

    @patch("actions.definitions.communication.message_location")
    def test_submit_pose_retry_broadcasts_via_message_location_only_once(
        self, mock_message_location
    ) -> None:
        """A retry of a normal (persisted) pose must not double-broadcast (#3760).

        The primary-case sibling of test_submit_pose_retry_in_ephemeral_scene_
        replays_not_conflicts: the telnet broadcast is gated on `not
        result.replayed`, so a same-payload retry must not repeat it even though
        the Interaction itself is correctly deduped to one row.
        """
        payload = {
            "client_request_id": str(uuid.uuid4()),
            "persona_id": self.persona.pk,
            "content": "waves at the room.",
        }

        first = self.client.post(self.url, payload, format="json")
        second = self.client.post(self.url, payload, format="json")

        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_200_OK
        assert first.data["id"] == second.data["id"]
        assert Interaction.objects.filter(persona=self.persona).count() == 1
        assert mock_message_location.call_count == 1

    def test_submit_pose_creates_scene_participation_for_latecomer(self) -> None:
        """A web pose into a scene the poser has no SceneParticipation row in yet

        enrolls them (#2156) — parity with the WS pose path's
        ``_ensure_scene_participation`` call.
        """
        scene = SceneFactory(room=self.room)
        assert not SceneParticipation.objects.filter(scene=scene, account=self.account).exists()

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "arrives late.",
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert SceneParticipation.objects.filter(scene=scene, account=self.account).exists()

    @patch("world.scenes.interaction_services._broadcast_to_location")
    def test_submit_pose_in_ephemeral_scene_is_not_persisted(self, mock_broadcast) -> None:
        """EPHEMERAL scenes push in real-time but never persist a POSE row (#2156)."""
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL, participants=[self.account])

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "a pose that must not be written to the log.",
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data == {"ephemeral": True, "replayed": False}
        assert not Interaction.objects.filter(scene=scene).exists()
        assert mock_broadcast.call_count == 1

    @patch("actions.definitions.communication.message_location")
    @patch("world.scenes.interaction_services._broadcast_to_location")
    def test_submit_pose_retry_in_ephemeral_scene_replays_not_conflicts(
        self, mock_broadcast, mock_message_location
    ) -> None:
        """A retried request id against an ephemeral scene is a clean replay (#3760).

        `idempotent_record_interaction` has nothing stored to compare against for
        an ephemeral acceptance (`record_interaction` returns None, nothing is
        persisted) - it must treat the retry as `replayed=True`, never a conflict,
        and the telnet/WS broadcasts must not repeat on the retry.
        """
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL, participants=[self.account])
        payload = {
            "client_request_id": str(uuid.uuid4()),
            "persona_id": self.persona.pk,
            "scene_id": scene.pk,
            "content": "a pose that must not be written to the log.",
        }

        first = self.client.post(self.url, payload, format="json")
        second = self.client.post(self.url, payload, format="json")

        assert first.status_code == status.HTTP_201_CREATED
        assert first.data == {"ephemeral": True, "replayed": False}
        assert second.status_code == status.HTTP_200_OK
        assert second.data == {"ephemeral": True, "replayed": True}
        assert not Interaction.objects.filter(scene=scene).exists()
        assert mock_broadcast.call_count == 1
        assert mock_message_location.call_count == 1

    def test_submit_pose_with_target_names_creates_target_rows(self) -> None:
        """target_names resolves co-located characters into InteractionTargetPersona

        rows (#2156) — the REST equivalent of the WS ``@Name``-prefix parse.
        """
        target_character = CharacterFactory(db_key="Bob", location=self.room)
        target_sheet = CharacterSheetFactory(character=target_character)
        target_persona = target_sheet.primary_persona

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "waves.",
                "target_names": ["Bob"],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        pose_id = response.data["id"]
        assert InteractionTargetPersona.objects.filter(
            interaction_id=pose_id, persona=target_persona
        ).exists()
        assert response.data["target_persona_ids"] == [target_persona.pk]

    @patch("world.scenes.interaction_views.flag_blocked_contact_attempt")
    def test_submit_pose_with_target_names_flags_blocked_contact(self, mock_flag) -> None:
        """Directed REST poses run the same blocked-contact flag as WS/telnet (#2156)."""
        target_character = CharacterFactory(db_key="Carol", location=self.room)
        target_sheet = CharacterSheetFactory(character=target_character)
        target_persona = target_sheet.primary_persona

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "confronts.",
                "target_names": ["Carol"],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        mock_flag.assert_called_once_with(
            initiator_persona=self.persona,
            target_persona=target_persona,
            scene=None,
        )

    def test_submit_pose_with_unresolvable_target_name_is_not_an_error(self) -> None:
        """An unresolvable target_names entry is silently skipped, not rejected (#2156)."""
        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "waves at nobody.",
                "target_names": ["Nobody"],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["target_persona_ids"] == []

    def test_submit_pose_reply_creates_and_returns_thread(self) -> None:
        scene = SceneFactory(participants=[self.account])
        target = InteractionFactory(
            persona=self.persona,
            writer_account=self.account,
            scene=scene,
            content="A root pose.",
        )

        response = self.client.post(
            self.url,
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "scene_id": scene.pk,
                "content": "A reply pose.",
                "reply_to": {
                    "id": target.pk,
                    "timestamp": target.timestamp.isoformat(),
                },
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        # Both rows are members; the target is first, so it is the anchor (#3787).
        target.refresh_from_db()
        thread = InteractionThread.objects.get(pk=response.data["thread_id"])
        assert target.thread_id == thread.pk
        assert thread_anchor_id(thread.pk) == target.pk
        assert response.data["reply_to"] == {
            "id": str(target.pk),
            "timestamp": target.timestamp.isoformat(),
        }

    def test_submit_pose_with_same_request_id_and_content_is_idempotent(self) -> None:
        """A retried submission with the same id/content replays, never duplicates (#3760)."""
        payload = {
            "persona_id": self.persona.pk,
            "content": "Silas nods.",
            "client_request_id": "33333333-3333-3333-3333-333333333333",
        }
        first = self.client.post(self.url, payload, format="json")
        second = self.client.post(self.url, payload, format="json")

        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_200_OK
        assert first.data["id"] == second.data["id"]
        assert first.data["replayed"] is False
        assert second.data["replayed"] is True
        assert Interaction.objects.filter(persona=self.persona).count() == 1

    def test_submit_pose_same_request_id_different_content_is_a_conflict(self) -> None:
        """Reusing a request id for genuinely different content is a 409, not a replay (#3760)."""
        base = {
            "persona_id": self.persona.pk,
            "client_request_id": "44444444-4444-4444-4444-444444444444",
        }
        self.client.post(self.url, {**base, "content": "Silas nods."}, format="json")
        response = self.client.post(self.url, {**base, "content": "Silas waves."}, format="json")

        assert response.status_code == status.HTTP_409_CONFLICT
        assert Interaction.objects.filter(persona=self.persona).count() == 1

    def test_submit_pose_same_request_id_different_target_is_a_conflict(self) -> None:
        """Finding 3 (#3760 final review): a content-only idempotency comparison
        silently misclassified "same text, different target" as a legitimate
        replay -- nothing (re-)delivered to the new intended audience, caller
        told it succeeded. Mirrors the fix already applied to
        PoseAction/WhisperAction (commit 64d7ce3e1,
        actions/tests/test_actions.py) for this REST sibling.
        """
        target_character = CharacterFactory(db_key="Dana", location=self.room)
        CharacterSheetFactory(character=target_character)
        base = {
            "persona_id": self.persona.pk,
            "content": "waves.",
            "client_request_id": "55555555-5555-5555-5555-555555555555",
        }
        first = self.client.post(self.url, base, format="json")
        second = self.client.post(self.url, {**base, "target_names": ["Dana"]}, format="json")

        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_409_CONFLICT
        assert Interaction.objects.filter(persona=self.persona).count() == 1

    def test_submit_pose_same_request_id_same_target_twice_is_still_a_replay(self) -> None:
        """The "same" direction of Finding 3's fix: reusing a client_request_id
        against the SAME target twice must remain a clean replay -- the new
        target-identity comparison must not false-positive on a match."""
        target_character = CharacterFactory(db_key="Elin", location=self.room)
        CharacterSheetFactory(character=target_character)
        payload = {
            "persona_id": self.persona.pk,
            "content": "waves.",
            "client_request_id": "66666666-6666-6666-6666-666666666666",
            "target_names": ["Elin"],
        }
        first = self.client.post(self.url, payload, format="json")
        second = self.client.post(self.url, payload, format="json")

        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_200_OK
        assert first.data["id"] == second.data["id"]
        assert second.data["replayed"] is True
        assert Interaction.objects.filter(persona=self.persona).count() == 1

    def test_submit_pose_same_request_id_different_scene_is_a_conflict(self) -> None:
        """Finding 3 (#3760 final review): scene identity is also part of the
        comparison -- reusing a client_request_id against a DIFFERENT scene
        with the same text must be a conflict, not a silent replay.

        Both requests pass `scene_id` explicitly (rather than relying on one
        of them auto-resolving the room's active scene via
        `record_interaction`'s `get_active_scene` fallback) so the two really
        do target two distinct Scene rows.
        """
        scene_a = SceneFactory(room=self.room, participants=[self.account])
        scene_b = SceneFactory(room=self.room)
        base = {
            "persona_id": self.persona.pk,
            "content": "waves.",
            "client_request_id": "77777777-7777-7777-7777-777777777777",
        }
        first = self.client.post(self.url, {**base, "scene_id": scene_a.pk}, format="json")
        second = self.client.post(self.url, {**base, "scene_id": scene_b.pk}, format="json")

        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_409_CONFLICT
        assert Interaction.objects.filter(persona=self.persona).count() == 1

    def test_replay_preserves_data_accumulated_since_the_original_submission(self) -> None:
        """A REPLAYED resubmit must not wipe cached_* data seen since the original (#3816).

        Reproduces the exact "permanent lie" bug ``_seed_fresh_pose_caches`` guards
        against: unconditionally stamping ``[]`` on a REPLAYED interaction would
        silently zero every ``cached_*`` list for every later read of this
        identity-mapped instance in this worker process, even though the DB still
        holds the real rows -- `PrunedCachedProperty` treats an assigned value
        (``[]`` included) as already fetched, forever.

        Covers all five lists ``_seed_fresh_pose_caches`` branches on
        replayed/non-replayed: ``cached_receivers``, ``cached_favorites``,
        ``cached_reactions``, ``cached_action_links`` (Task 2), and
        ``cached_endorsements`` (this task, #3816 Task 4).
        """
        scene = SceneFactory(room=self.room, participants=[self.account, self.other_account])
        payload = {
            "persona_id": self.persona.pk,
            "scene_id": scene.pk,
            "content": "Silas studies the map.",
            "client_request_id": "88888888-8888-8888-8888-888888888888",
        }

        first = self.client.post(self.url, payload, format="json")
        assert first.status_code == status.HTTP_201_CREATED, first.data
        pose_id = first.data["id"]
        interaction = Interaction.objects.get(pk=pose_id)

        # --- Accumulate real data on the pose via each sibling's real write
        # path, as if from other requests made between the original submission
        # and the retry below.
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=self.identity, resonance=resonance)
        # The pose named its resonance, so the endorsement counts at once (a pick on a pose that
        # named none waits for the poser and is not listed, #5327).
        PoseResonanceReachFactory(interaction=interaction, resonance=resonance)
        create_pose_endorsement(self.other_identity, interaction, resonance)
        toggle_interaction_favorite(interaction=interaction, roster_entry=self.roster_entry)
        toggle_interaction_reaction(interaction=interaction, account=self.other_account, emoji="👍")
        InteractionReceiverFactory(interaction=interaction, persona=self.other_persona)
        action = self._make_action(offset_seconds=1)
        InteractionAction.objects.create(pose=interaction, action_interaction=action, ordering=0)

        # A GET warms every cached_* attribute on this SAME identity-mapped
        # instance with real, current DB data via the view's own Prefetch
        # pipeline -- mirroring another request having already read this pose
        # before the retry below arrives.
        list_url = reverse("interaction-list")
        # The favorite shows to the character the tab plays (#5593).
        self.client.credentials(HTTP_X_CHARACTER_ID=str(self.character.pk))
        warmed = self.client.get(list_url, {"scene": scene.pk})
        assert warmed.status_code == status.HTTP_200_OK
        warmed_row = next(r for r in warmed.data["results"] if r["id"] == pose_id)
        assert len(warmed_row["pose_endorsers"]) == 1
        assert warmed_row["is_favorited"] is True
        assert warmed_row["reactions"] == [{"emoji": "👍", "count": 1, "reacted": False}]
        assert warmed_row["receiver_persona_ids"] == [self.other_persona.pk]
        assert len(warmed_row["action_links"]) == 1

        # --- Resubmit the IDENTICAL payload: hits the replay path.
        second = self.client.post(self.url, payload, format="json")
        assert second.status_code == status.HTTP_200_OK
        assert second.data["replayed"] is True
        assert second.data["id"] == pose_id

        # The immediate replay response must still show every accumulated row --
        # a buggy unconditional `= []` stamp would zero all five right here.
        assert len(second.data["pose_endorsers"]) == 1
        assert second.data["pose_endorsers"][0]["resonance_id"] == resonance.pk
        assert second.data["is_favorited"] is True
        assert second.data["reactions"] == [{"emoji": "👍", "count": 1, "reacted": False}]
        assert second.data["receiver_persona_ids"] == [self.other_persona.pk]
        assert len(second.data["action_links"]) == 1

        # The "permanent lie" half: a FOLLOWING read of this identity-mapped
        # instance must still see the real data too, not a value the seed step
        # permanently stamped to zero for this worker process.
        following = self.client.get(list_url, {"scene": scene.pk})
        assert following.status_code == status.HTTP_200_OK
        following_row = next(r for r in following.data["results"] if r["id"] == pose_id)
        assert len(following_row["pose_endorsers"]) == 1
        assert following_row["is_favorited"] is True
        assert following_row["reactions"] == [{"emoji": "👍", "count": 1, "reacted": False}]
        assert following_row["receiver_persona_ids"] == [self.other_persona.pk]
        assert len(following_row["action_links"]) == 1


class ActionLinksSerializerTests(APITestCase):
    """action_links field is populated by the list endpoint for POSE interactions."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        self.client.force_authenticate(user=self.account)

    def test_list_includes_action_links_for_pose_with_linked_actions(self) -> None:
        """GET /api/interactions/ returns action_links populated for a POSE with linked actions."""
        scene = SceneFactory()
        action = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.ACTION,
        )
        pose = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.POSE,
        )
        InteractionAction.objects.create(
            pose=pose,
            action_interaction=action,
            ordering=0,
        )

        url = reverse("interaction-list")
        response = self.client.get(url, {"scene": scene.pk})
        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]

        pose_row = next((r for r in results if r["id"] == pose.pk), None)
        assert pose_row is not None, "POSE interaction not found in results"
        assert "action_links" in pose_row
        assert len(pose_row["action_links"]) == 1
        link = pose_row["action_links"][0]
        assert link["ordering"] == 0
        assert link["action_interaction"]["id"] == action.pk
        assert link["action_interaction"]["mode"] == "action"

    def test_list_includes_empty_action_links_for_pose_without_actions(self) -> None:
        """GET /api/interactions/ returns action_links=[] for a POSE with no linked actions."""
        pose = InteractionFactory(
            persona=self.persona,
            mode=InteractionMode.POSE,
        )

        url = reverse("interaction-list")
        response = self.client.get(url, {"persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]

        pose_row = next((r for r in results if r["id"] == pose.pk), None)
        assert pose_row is not None
        assert pose_row["action_links"] == []


class WithoutPoseLinkFilterTests(APITestCase):
    """Tests for the without_pose_link filter on InteractionFilter."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        self.client.force_authenticate(user=self.account)

    def test_without_pose_link_true_excludes_linked_actions(self) -> None:
        """?without_pose_link=true excludes ACTION interactions that have a pose link."""
        scene = SceneFactory()
        unlinked_action = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.ACTION,
        )
        linked_action = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.ACTION,
        )
        pose = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.POSE,
        )
        InteractionAction.objects.create(
            pose=pose,
            action_interaction=linked_action,
            ordering=0,
        )

        url = reverse("interaction-list")
        response = self.client.get(
            url,
            {
                "scene": scene.pk,
                "mode": InteractionMode.ACTION,
                "without_pose_link": "true",
            },
        )
        assert response.status_code == status.HTTP_200_OK
        result_ids = {r["id"] for r in response.data["results"]}
        assert unlinked_action.pk in result_ids
        assert linked_action.pk not in result_ids

    def test_without_pose_link_false_returns_all_actions(self) -> None:
        """?without_pose_link=false returns both linked and unlinked ACTION interactions."""
        scene = SceneFactory()
        unlinked_action = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.ACTION,
        )
        linked_action = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.ACTION,
        )
        pose = InteractionFactory(
            persona=self.persona,
            scene=scene,
            mode=InteractionMode.POSE,
        )
        InteractionAction.objects.create(
            pose=pose,
            action_interaction=linked_action,
            ordering=0,
        )

        url = reverse("interaction-list")
        response = self.client.get(
            url,
            {
                "scene": scene.pk,
                "mode": InteractionMode.ACTION,
                "without_pose_link": "false",
            },
        )
        assert response.status_code == status.HTTP_200_OK
        result_ids = {r["id"] for r in response.data["results"]}
        assert unlinked_action.pk in result_ids
        assert linked_action.pk in result_ids


class InteractionListQueryBudgetTests(APITestCase):
    """Task 5 — pin the query budget for GET /api/interactions/?scene=<id>.

    A fixed N-query budget ensures the endorsement prefetches don't introduce
    N+1 queries as endorsements scale. If the budget creeps, either a prefetch
    path is broken or a new one is needed.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

        # Build the requesting user's full identity chain.
        cls.account = AccountFactory()
        cls.character = CharacterFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.sheet.primary_persona

        # Build two additional "NPC" sheets as authors of poses.
        cls.alice_sheet = CharacterSheetFactory()
        cls.alice_persona = cls.alice_sheet.primary_persona
        cls.bob_sheet = CharacterSheetFactory()
        cls.bob_persona = cls.bob_sheet.primary_persona

        # Scene with a mix of ENTRY and STANDARD poses.
        cls.scene = SceneFactory()
        cls.resonance = ResonanceFactory()

        # ENTRY pose by Alice.
        cls.entry_pose = InteractionFactory(
            persona=cls.alice_persona,
            pose_kind=PoseKind.ENTRY,
            scene=cls.scene,
        )
        # STANDARD pose by Bob.
        cls.standard_pose = InteractionFactory(
            persona=cls.bob_persona,
            pose_kind=PoseKind.STANDARD,
            scene=cls.scene,
        )
        # Another ENTRY pose by Bob.
        cls.bob_entry_pose = InteractionFactory(
            persona=cls.bob_persona,
            pose_kind=PoseKind.ENTRY,
            scene=cls.scene,
        )

        # Several PoseEndorsements across multiple endorsers.
        cls.endorsement_a = PoseEndorsementFactory(
            endorser_sheet=cls.bob_sheet,
            endorsee_sheet=cls.alice_sheet,
            interaction=cls.entry_pose,
            resonance=cls.resonance,
        )
        cls.endorsement_b = PoseEndorsementFactory(
            endorser_sheet=cls.sheet,
            endorsee_sheet=cls.alice_sheet,
            interaction=cls.entry_pose,
            resonance=cls.resonance,
        )
        # SceneEntryEndorsements for the ENTRY poses.
        cls.scene_entry_a = SceneEntryEndorsementFactory(
            endorser_sheet=cls.bob_sheet,
            endorsee_sheet=cls.alice_sheet,
            scene=cls.scene,
            resonance=cls.resonance,
        )
        cls.scene_entry_b = SceneEntryEndorsementFactory(
            endorser_sheet=cls.sheet,
            endorsee_sheet=cls.bob_sheet,
            scene=cls.scene,
            resonance=cls.resonance,
        )

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()
        self.client.force_authenticate(user=self.account)

    def test_interaction_list_query_budget_is_constant(self) -> None:
        """GET ?scene=<id> must not produce N+1 queries as endorsement count grows.

        Query budget pinned after initial observation. If this test fails with a
        higher count, check whether a new prefetch path is needed.
        """
        url = reverse("interaction-list")
        # Run once to observe the count, then assert.
        # 52->27 by #3816, 27->26 by #4101 (see below), 26->27 by #4413 (the viewer's
        # selected character, one cold query per account: cached_selected_entry).
        # 28->29 by #5327 (the marked-acts Prefetch).
        # 27->28 #5308 (reach), 29->31 #5373 (two roll Prefetches), 31->32 #5381 (the
        # tagged checks Prefetch).
        # +1 by #5381: the pending action requests of the page's poses, one query a request.
        with self.assertNumQueries(33):
            # #3816 dropped this from 52 to 27: Interaction.cached_receivers /
            # cached_target_personas / cached_favorites / cached_reactions /
            # cached_action_links were plain @property/@x.setter pairs backed by
            # a mangled ``_cached_x`` attribute. Django's Prefetch(to_attr=)
            # freshness check is `X in instance.__dict__` for a genuine
            # cached_property target, but falls back to `hasattr(instance, X)`
            # for anything else — and the old property never raised
            # AttributeError, so hasattr was always True and the batched
            # Prefetch queries never actually ran; each cold instance instead
            # fell through to a live per-row query for each of the 5 relations.
            # Converting the 5 properties to PrunedCachedProperty (a real
            # cached_property subclass) let the batched Prefetch queries engage
            # correctly for the first time, replacing 5 × N per-row queries
            # with 5 flat ones — the query count no longer scales with the
            # number of interactions on the page.
            # #4101 dropped this further, 27->26: the per-pose dramatic-moment-
            # suggestion embed's GM/owner-participation pre-seed query (the
            # `_viewer_can_gm_cache` context key) was removed along with the
            # embed's one reader, `InteractionListSerializer._viewer_can_gm_scene`.
            response = self.client.get(url, {"scene": self.scene.pk})
        assert response.status_code == 200
        assert len(response.data["results"]) == 3

    def test_interaction_list_query_budget_does_not_scale_with_endorser_count(self) -> None:
        """Query count must stay constant as endorser count grows (endorsement prefetches
        must not degenerate into N+1 queries per endorser).

        Uses the same interaction count as the small dataset (3 interactions) but with
        5+ endorsers per pose instead of 2, then asserts the same 49-query budget.
        If this fails with a higher count, an endorser-prefetch path is broken.
        """
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

        # Five extra endorser sheets (more than the 2 in the small dataset).
        extra_sheets = [CharacterSheetFactory() for _ in range(5)]
        extra_personas = [s.primary_persona for s in extra_sheets]

        dense_scene = SceneFactory()
        dense_resonance = ResonanceFactory()

        # Same interaction structure as the small dataset: 1 ENTRY + 1 STANDARD + 1 ENTRY.
        dense_entry_a = InteractionFactory(
            persona=extra_personas[0],
            pose_kind=PoseKind.ENTRY,
            scene=dense_scene,
        )
        dense_standard = InteractionFactory(
            persona=extra_personas[1],
            pose_kind=PoseKind.STANDARD,
            scene=dense_scene,
        )
        dense_entry_b = InteractionFactory(
            persona=extra_personas[2],
            pose_kind=PoseKind.ENTRY,
            scene=dense_scene,
        )

        # 5 PoseEndorsements on each ENTRY pose (vs. 2 in the small dataset).
        for endorser_sheet in extra_sheets[1:]:
            PoseEndorsementFactory(
                endorser_sheet=endorser_sheet,
                endorsee_sheet=extra_sheets[0],
                interaction=dense_entry_a,
                resonance=dense_resonance,
            )
            PoseEndorsementFactory(
                endorser_sheet=endorser_sheet,
                endorsee_sheet=extra_sheets[2],
                interaction=dense_entry_b,
                resonance=dense_resonance,
            )
        # Also endorse the STANDARD pose.
        for endorser_sheet in extra_sheets[1:]:
            PoseEndorsementFactory(
                endorser_sheet=endorser_sheet,
                endorsee_sheet=extra_sheets[1],
                interaction=dense_standard,
                resonance=dense_resonance,
            )

        # 5+ SceneEntryEndorsements (vs. 2 in the small dataset).
        for endorser_sheet in extra_sheets[1:]:
            SceneEntryEndorsementFactory(
                endorser_sheet=endorser_sheet,
                endorsee_sheet=extra_sheets[0],
                scene=dense_scene,
                resonance=dense_resonance,
            )
            SceneEntryEndorsementFactory(
                endorser_sheet=endorser_sheet,
                endorsee_sheet=extra_sheets[2],
                scene=dense_scene,
                resonance=dense_resonance,
            )

        url = reverse("interaction-list")
        # 52->27 by #3816, 27->26 by #4101 — see above, 26->27 by #4413 (cached_selected_entry).
        # 28->29 by #5327 (the marked-acts Prefetch).
        # 27->28 #5308 (reach), 29->31 #5373 (two roll Prefetches), 31->32 #5381 (the
        # tagged checks Prefetch).
        # +1 by #5381: the pending action requests of the page's poses, one query a request.
        with self.assertNumQueries(33):
            response = self.client.get(url, {"scene": dense_scene.pk})
        assert response.status_code == 200
        assert len(response.data["results"]) == 3  # same count as small dataset

    def test_query_budget_does_not_scale_with_action_link_count(self) -> None:
        """Regression guard, not a fix.

        #3816 Task 12's own investigation found the nested action-interaction
        N+1 the issue's original profiling flagged ("doubled Persona queries
        from the nested action-interaction fetch") was already resolved before
        this whole SDD plan began: `db6cc0a4f8` (2026-05-24) gave
        `cached_action_links`'s own Prefetch `select_related("action_interaction")`,
        so the FK itself is one query for the whole page, not one per row. A
        repo-wide grep additionally found no production code anywhere reads
        `action_interaction.persona` -- `InlineActionInteractionSerializer`
        only ever reads plain scalars (id/content/mode/timestamp) off the
        already-fetched row. So GET /api/interactions/?scene=<id> was already
        query-flat as action-link count grows; this test pins that
        ALREADY-correct behavior at the existing 26-query budget (27 until
        #4101 dropped the retired per-pose suggestion embed's GM/owner
        pre-seed query — see the sibling tests above) instead of
        adding a batch fetch for a relation nothing reads (a batch-fetch
        commit was reverted in favor of this test).

        Each linked ACTION interaction lives in its OWN scene, never
        `dense_scene`, so it never surfaces as a top-level row of this page in
        its own right -- otherwise the idmapper identity map would silently warm
        it via the page's own top-level `select_related`, passing this test
        for the wrong reason.
        """
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

        dense_scene = SceneFactory()
        for _ in range(3):
            action = InteractionFactory(scene=SceneFactory(), mode=InteractionMode.ACTION)
            pose = InteractionFactory(scene=dense_scene, mode=InteractionMode.POSE)
            InteractionAction.objects.create(pose=pose, action_interaction=action, ordering=0)

        # Flush again: the fixtures above (`action`, the `InteractionAction`
        # rows) are still resident with their relations set directly in Python
        # from construction, which would make a later re-fetch of the SAME pk
        # return those already-warm instances regardless of query shape
        # (SharedMemoryModel's identity map).
        idmapper_models.flush_cache()

        url = reverse("interaction-list")
        # unchanged from the sibling tests above (27->26 by #4101, 26->27 by #4413,
        # 27->28 by #5308, 28->29 by #5327)
        # 29->31 by #5373: one Prefetch for each roll relation; 31->32 by #5381: the
        # tagged checks Prefetch.
        # +1 by #5381: the pending action requests of the page's poses, one query a request.
        with self.assertNumQueries(33):
            response = self.client.get(url, {"scene": dense_scene.pk})
        assert response.status_code == 200
        results = response.data["results"]
        assert len(results) == 3
        for row in results:
            assert len(row["action_links"]) == 1
            link = row["action_links"][0]
            assert link["action_interaction"]["mode"] == "action"

    def test_query_budget_second_request_against_same_page_is_cheaper(self) -> None:
        """Proves Django's own prefetch machinery skips already-warm instances --
        the whole point of fixing Defect A via `PrunedCachedProperty` instead of a
        page-scoped cache that would requery every time. See the sibling test in
        `PlayPosesQueryBudgetTests` (`test_play_views.py`) for the full mechanism
        explanation; this pins the same behavior for `GET /api/interactions/`.

        6 is the measured floor here (vs. that endpoint's 8): (1) session, (2)
        `Block` list, (3) the outer paginated `Interaction` select, (4) the
        `SceneEntryEndorsement` batch for this scene's ENTRY poses, (5) the
        read-receipt batch, (6) the mute-list batch. None of the 5
        `cached_*` satellite-relation Prefetch queries this plan converted to
        `PrunedCachedProperty` ran a second time -- verified directly against
        the captured query log.

        (Until #4101, this floor was 7: a GM/owner-participation check that
        gated the per-pose dramatic-moment-suggestion embed sat between items
        (4) and (5) above. Retiring that embed deleted both its serializer
        reader, `InteractionListSerializer._viewer_can_gm_scene`, and its
        `get_serializer_context` pre-seed query, dropping this floor by one.)

        The 6-vs-8 delta is NOT explained by "this endpoint is missing 3
        batches" -- and neither of the two sides of it is really a fixed
        endpoint difference; both are shared code that happens to no-op for a
        different reason on each side.

        `_thread_roots`, `_thread_anchors`, and `_visible_parents` are methods
        on the ONE `InteractionListSerializer` both endpoints use, not
        per-endpoint logic, and they cost 0 queries here only because THIS
        fixture has no threaded replies -- `thread_anchor_ids`/`thread_roots`
        both short-circuit on an empty thread-id set, and `_visible_parents`
        guards on `if parent_ids`. Add one threaded reply to this fixture and
        `/api/interactions/?scene=` would pay for all 3 of those batches too:
        pure fixture-shape coincidence, not an endpoint capability gap.

        The `SceneEntryEndorsement` batch is populated by the `if scene_id:`
        block in the shared `InteractionViewSet.get_serializer_context` --
        so `/api/interactions/?scene=` pays it on EVERY request, cold and warm
        (item (4) above), while `/api/play/poses/?conversation=scene:<id>`
        pays nothing from that block at all (a different viewset, with its
        own `get_serializer_context`). `/api/play/poses/?scene=<id>` is a
        real production call shape (`InteractionFilter.scene`,
        `interaction_filters.py:24`; `frontend/src/game/playQueries.ts:52`,
        `GamePage.tsx:621`), and issuing it would make play pay that batch on
        every request too, exactly like this endpoint.

        For the same reason, don't read anything structural into the two
        endpoints' matching COLD budgets (26 and 26, pinned here and in
        `PlayPosesQueryBudgetTests`) -- that match is a coincidence of two
        genuinely different pages (3 interactions / 2+2 endorsements here vs.
        6 interactions / 0 endorsements there) landing on the same total by
        chance, not evidence the two endpoints share a query floor or the
        same batch composition. The warm counts (6 and 8) already prove they
        don't, and for two different reasons: swap in a fixture with threaded
        replies and this endpoint's warm floor climbs PAST
        `/api/play/poses/`'s -- 6 (this endpoint's own 1 scene-gated batch,
        unaffected) + 3 (the reply-chip batches, fixture-shape) = 9, not an
        approach toward 8. Separately, calling `/api/play/poses/?scene=<id>`
        instead of `?conversation=scene:<id>` would add that scene-gated
        batch to play's warm floor as well -- request-shape, not a
        structural property of either endpoint.
        """
        url = reverse("interaction-list")
        first = self.client.get(url, {"scene": self.scene.pk})
        assert first.status_code == 200
        # +1 by #5381: the pending action requests of the page's poses, one query a request.
        # -1 by #6074: the viewer's blocks are kept on the account, so a second page reads none.
        with self.assertNumQueries(6):
            second = self.client.get(url, {"scene": self.scene.pk})
        assert second.status_code == 200
        assert len(second.data["results"]) == 3

    def test_reaction_added_after_first_load_is_visible_on_next_request(self) -> None:
        """This is the test that would have caught Defect B before #3816.

        Defect B: the old `Interaction.cached_reactions` fallback getter never
        raised `AttributeError`, so once an instance was resident in the
        idmapper identity map with a (possibly empty) reaction list already
        computed, a write made through a DIFFERENT request/process was
        invisible to any later read of that same warm instance -- the batch
        never re-ran. `PrunedCachedProperty` alone doesn't fix this; it's the
        write-site `related_cache_fields` invalidation (wired in prior tasks)
        that clears the cached attribute off the idmapper-resident instance so
        the next request's Prefetch actually re-fetches it.

        Deliberately re-fetches ``entry_pose`` through the ORM (rather than
        reusing ``self.entry_pose``, the ``setUpTestData`` class attribute)
        before attaching the reaction: ``setUpTestData``'s Python object is a
        stale reference that predates this test method's own idmapper
        identity map (cleared fresh in ``setUp``), so assigning it directly
        as the reaction's FK would invalidate a python instance that is NOT
        the one the first request actually warmed and the second request
        would re-fetch -- exercising a test-fixture identity-map footgun
        (see the `sharedmemory-model` skill), not the production write path.
        A real write site fetches the row it mutates fresh, same as this does.
        """
        url = reverse("interaction-list")
        first = self.client.get(url, {"scene": self.scene.pk})
        assert first.status_code == 200

        other_account = AccountFactory()
        warm_entry_pose = Interaction.objects.get(pk=self.entry_pose.pk)
        InteractionReactionFactory(interaction=warm_entry_pose, account=other_account)

        second = self.client.get(url, {"scene": self.scene.pk})
        assert second.status_code == 200
        reactions = next(
            row["reactions"] for row in second.data["results"] if row["id"] == self.entry_pose.pk
        )
        assert len(reactions) == 1
