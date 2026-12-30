"""Journeys for who may edit, delete, pose in and react to a scene (#5695).

Ysmay and Hobb held a private supper in the cellar, and it is over. Both own the scene. Wren was
never there. Each test sends a request the web API accepts as the player who may not make it,
then as the player who may.

Expected values come from the issue: a scene's edit form changes its name, description and level;
only staff delete a scene; a pose goes to the scene running in the character's room, or to a
scene with no room that the player is already part of; a favorite or a reaction needs a line the
player may read, and a line they may not read is answered like one that does not exist. The one
exception is the ruling of #2996: a player who has been blocked is not told so. The list of lines
captured before a scene began holds only what everybody in the scene heard.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
import uuid

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status

from evennia_extensions.factories import GMCharacterFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from world.battles.constants import BattleParticipantStatus
from world.battles.factories import (
    BattleFactory,
    BattleParticipantFactory,
    BattleSideFactory,
)
from world.battles.models import Battle
from world.roster.factories import RosterTenureFactory
from world.scenes.block_services import create_block
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PlaceFactory,
    SceneFactory,
    SceneGMParticipationFactory,
    SceneOwnerParticipationFactory,
    SceneParticipationFactory,
)
from world.scenes.models import (
    Interaction,
    InteractionFavorite,
    InteractionReaction,
    Scene,
    SceneParticipation,
)

SUBMIT_POSE = "/api/interactions/submit-pose/"
FAVORITES = "/api/interaction-favorites/"
REACTIONS = "/api/interaction-reactions/"
NOT_THAT_LINE = "You can't react to that line or favorite it."
NOT_THIS_SCENE = (
    "A pose can only go to the scene running in the room your character is in "
    "or to a battle your character has joined."
)
YSMAYS_LINE = "The will is behind the clock."


class ScenePermissionJourneyCase(JourneyCase):
    """The finished private supper, the two who owned it and the one who was not there."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cellar = cls.make_room("The Cellar")
        # A private scene is held only in a room the public listing leaves out (#1287).
        cellar.room_profile.is_public = False
        cellar.room_profile.save()
        square = cls.make_room("The Square")
        ysmay = cls.make_player("Ysmay", room=cellar)
        hobb = cls.make_player("Hobb", room=cellar)
        wren = cls.make_player("Wren", room=square)
        supper = SceneFactory(
            room=cellar,
            name="Supper in the Cellar",
            privacy_mode=ScenePrivacyMode.PRIVATE,
            is_active=False,
            date_finished=timezone.now(),
        )
        for owner in (ysmay, hobb):
            SceneOwnerParticipationFactory(scene=supper, account=cls.account_of(owner))
        line = InteractionFactory(
            persona=ysmay.sheet_data.primary_persona, scene=supper, content=YSMAYS_LINE
        )
        cls.cellar_pk, cls.square_pk = cellar.pk, square.pk
        cls.ysmay_pk, cls.hobb_pk, cls.wren_pk = ysmay.pk, hobb.pk, wren.pk
        cls.supper_pk, cls.line_pk = supper.pk, line.pk
        flush_cache()

    def character(self, pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    @property
    def supper(self) -> Scene:
        return Scene.objects.get(pk=self.supper_pk)

    def client_for(self, character_pk: int):
        return self.api(self.account_of(self.character(character_pk)))

    def lines_read_by(self, character_pk: int) -> list[str]:
        """The text of every line of the supper that this player's scene page shows."""
        page = self.client_for(character_pk).get(f"/api/interactions/?scene={self.supper_pk}")
        assert page.status_code == status.HTTP_200_OK, page.data
        return [row["content"] for row in page.data["results"]]


class EditingAndDeletingAScene(ScenePermissionJourneyCase):
    """Hobb owns the supper with Ysmay."""

    def assert_only_the_name_changed(self, response, name: str) -> None:
        assert response.status_code == status.HTTP_200_OK, response.data
        supper = Scene.objects.get(pk=self.supper_pk)
        supper.refresh_from_db()
        assert supper.name == name
        assert supper.privacy_mode == ScenePrivacyMode.PRIVATE
        assert supper.location_id == self.cellar_pk
        assert not supper.is_active
        assert supper.date_finished is not None
        assert self.lines_read_by(self.wren_pk) == []

    @tag("regression")
    def test_an_owners_edit_changes_the_name_and_leaves_the_rest(self) -> None:
        """Regression for #5695. An edit never changes who reads a scene, where it was held or
        whether it is over."""
        edit = {
            "privacy_mode": ScenePrivacyMode.PUBLIC,
            "location_id": self.square_pk,
            "is_active": True,
            "date_finished": None,
        }
        hobb = self.client_for(self.hobb_pk)
        url = f"/api/scenes/{self.supper_pk}/"

        self.assert_only_the_name_changed(
            hobb.patch(url, {**edit, "name": "A Quiet Supper"}, format="json"), "A Quiet Supper"
        )
        self.assert_only_the_name_changed(
            hobb.put(url, {**edit, "name": "A Loud Supper"}, format="json"), "A Loud Supper"
        )

    @tag("regression")
    def test_only_staff_delete_a_scene(self) -> None:
        """Regression for #5695. An owner and somebody who was never there are refused and the
        scene stays; staff may delete it."""
        url = f"/api/scenes/{self.supper_pk}/"

        for refused_pk in (self.hobb_pk, self.wren_pk):
            refused = self.client_for(refused_pk).delete(url)
            assert refused.status_code == status.HTTP_403_FORBIDDEN
        assert Scene.objects.filter(pk=self.supper_pk).exists()
        assert self.lines_read_by(self.ysmay_pk) == [YSMAYS_LINE]

        warden = self.account_of(self.make_player("Warden", room=self.character(self.square_pk)))
        warden.is_staff = True
        warden.save()
        market = SceneFactory(room=self.character(self.square_pk), name="Market Day")
        deleted = self.api(warden).delete(f"/api/scenes/{market.pk}/")
        assert deleted.status_code == status.HTTP_204_NO_CONTENT
        assert not Scene.objects.filter(name="Market Day").exists()


class PosingInAScene(ScenePermissionJourneyCase):
    """Wren poses, naming the scene the pose belongs to."""

    def pose(self, character_pk: int, scene_pk: int, *, request_id: str | None = None):
        character = self.character(character_pk)
        return self.client_for(character_pk).post(
            SUBMIT_POSE,
            {
                "client_request_id": request_id or str(uuid.uuid4()),
                "persona_id": character.sheet_data.primary_persona.pk,
                "scene_id": scene_pk,
                "content": "looks around.",
            },
            format="json",
        )

    def assert_kept_out(self, response, scene_pk: int) -> None:
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
        assert response.data["detail"] == NOT_THIS_SCENE
        wren = self.account_of(self.character(self.wren_pk))
        assert not SceneParticipation.objects.filter(scene_id=scene_pk, account=wren).exists()
        assert not Interaction.objects.filter(scene_id=scene_pk, writer_account=wren).exists()

    def battle_staged_in(self, room_pk: int) -> Battle:
        """A battle as a GM stages it in play: its scene has the room the GM stood in."""
        scene = SceneFactory(room=self.character(room_pk), name="The Siege at Low Gate")
        return BattleFactory(name=scene.name, scene=scene)

    @tag("regression")
    def test_a_finished_scene_takes_no_pose(self) -> None:
        """Regression for #5695. Standing in the room afterwards does not join the scene."""
        wren = self.character(self.wren_pk)
        wren.location = self.character(self.cellar_pk)

        self.assert_kept_out(self.pose(self.wren_pk, self.supper_pk), self.supper_pk)
        assert self.lines_read_by(self.wren_pk) == []

        # Those who were there pose in it no longer either, and they are told why (#5034).
        assert self.pose(self.hobb_pk, self.supper_pk).data["detail"] == "That scene has ended."

    def test_the_running_scene_of_the_room_takes_a_pose(self) -> None:
        """The scene running where Wren stands takes her pose; one running elsewhere does not."""
        here = SceneFactory(room=self.character(self.square_pk), name="Market Day")
        elsewhere = SceneFactory(room=self.character(self.cellar_pk), name="Below Stairs")

        assert self.pose(self.wren_pk, here.pk).status_code == status.HTTP_201_CREATED
        self.assert_kept_out(self.pose(self.wren_pk, elsewhere.pk), elsewhere.pk)

    @tag("regression")
    def test_a_scene_with_no_room_takes_poses_from_those_in_it(self) -> None:
        """Regression for #5695. A scene held nowhere is joined some other way than by a pose."""
        letters = SceneFactory(name="Letters", privacy_mode=ScenePrivacyMode.PRIVATE)
        SceneParticipationFactory(
            scene=letters, account=self.account_of(self.character(self.hobb_pk))
        )

        self.assert_kept_out(self.pose(self.wren_pk, letters.pk), letters.pk)
        assert self.pose(self.hobb_pk, letters.pk).status_code == status.HTTP_201_CREATED

    @tag("regression")
    def test_a_battle_takes_poses_from_those_enlisted(self) -> None:
        """Regression for #5695. Enlisting is how a player joins a battle, so it is enough, and
        a soldier who has fallen may still write the fall. The battle is staged in the square,
        where Wren stands and neither soldier does."""
        battle = self.battle_staged_in(self.square_pk)
        side = BattleSideFactory(battle=battle)
        for soldier_pk, state in (
            (self.hobb_pk, BattleParticipantStatus.ACTIVE),
            (self.ysmay_pk, BattleParticipantStatus.INCAPACITATED),
        ):
            BattleParticipantFactory(
                battle=battle,
                side=side,
                character_sheet=self.character(soldier_pk).sheet_data,
                status=state,
            )

        self.assert_kept_out(self.pose(self.wren_pk, battle.scene_id), battle.scene_id)
        for soldier_pk in (self.hobb_pk, self.ysmay_pk):
            posed = self.pose(soldier_pk, battle.scene_id)
            assert posed.status_code == status.HTTP_201_CREATED, posed.data

    @tag("regression")
    def test_a_battle_takes_no_pose_from_a_soldiers_other_character(self) -> None:
        """Regression for #5695. Hobb's player joined the battle as Hobb, so Mira, whom the same
        player also plays, is not in it. The battle's GM poses in it without enlisting, after
        leaving the room it was staged in too."""
        hobb = self.character(self.hobb_pk)
        mira = RosterTenureFactory(
            player_data=PlayerData.objects.get(account=self.account_of(hobb)),
            roster_entry__character_sheet__character__db_key="Mira",
        ).roster_entry.character_sheet.character
        mira.db_account = self.account_of(hobb)
        mira.save()
        mira.location = self.character(self.square_pk)
        battle = self.battle_staged_in(self.cellar_pk)
        BattleParticipantFactory(
            battle=battle, side=BattleSideFactory(battle=battle), character_sheet=hobb.sheet_data
        )
        joined = self.pose(self.hobb_pk, battle.scene_id)
        assert joined.status_code == status.HTTP_201_CREATED, joined.data

        refused = self.pose(mira.pk, battle.scene_id)

        assert refused.status_code == status.HTTP_400_BAD_REQUEST, refused.data
        assert refused.data["detail"] == NOT_THIS_SCENE
        writers = battle.scene.interactions.values_list("persona__character_sheet_id", flat=True)
        assert set(writers) == {self.hobb_pk}

        SceneGMParticipationFactory(
            scene=battle.scene, account=self.account_of(self.character(self.wren_pk))
        )
        narrated = self.pose(self.wren_pk, battle.scene_id)
        assert narrated.status_code == status.HTTP_201_CREATED, narrated.data

    def test_a_retry_after_the_scene_ends_is_still_the_same_pose(self) -> None:
        """A pose that landed is answered as it was when the browser sends it again (#3760)."""
        market = SceneFactory(room=self.character(self.square_pk), name="Market Day")
        request_id = str(uuid.uuid4())
        first = self.pose(self.wren_pk, market.pk, request_id=request_id)
        assert first.status_code == status.HTTP_201_CREATED
        market.finish_scene()

        again = self.pose(self.wren_pk, market.pk, request_id=request_id)

        assert again.status_code == status.HTTP_200_OK, again.data
        assert again.data["id"] == first.data["id"]


class LinesFromBeforeAScene(ScenePermissionJourneyCase):
    """Ysmay hums in the square and speaks at a table there; then Hobb starts a scene."""

    ASIDE = "Meet me at the mill."

    def setUp(self) -> None:
        super().setUp()
        square = self.character(self.square_pk)
        self.ysmay, self.hobb = self.character(self.ysmay_pk), self.character(self.hobb_pk)
        for character in (self.ysmay, self.hobb):
            character.location = square
        PlaceFactory(name="The Long Table", room=square.room_profile)
        self.telnet(self.ysmay, "pose hums a tune.")
        self.telnet(self.ysmay, "places join The Long Table")
        self.telnet(self.ysmay, f"tt {self.ASIDE}")
        self.telnet(self.ysmay, "places leave")
        self.telnet(self.ysmay, "pose stops humming.")
        self.telnet(self.hobb, "scene start")
        self.scene = Scene.objects.active_for_room(square).get()
        self.captured = [line.content for line in self.scene.interactions.order_by("timestamp")]

    @tag("regression")
    def test_the_starters_list_leaves_out_an_aside(self) -> None:
        """Regression for #5695. The list holds what the room heard, on both protocols."""
        assert self.ASIDE in self.captured
        page = self.client_for(self.hobb_pk).get(f"/api/scenes/{self.scene.pk}/precapture/")

        assert page.status_code == status.HTTP_200_OK
        assert [line["content"] for line in page.data] == ["hums a tune.", "stops humming."]
        listed = self.telnet(self.hobb, "scene capture")
        self.assertIn("2. Ysmay: stops humming.", listed)
        self.assertNotIn(self.ASIDE, listed)

    def test_dropping_earlier_lines_counts_only_the_ones_listed(self) -> None:
        """The aside leaves the scene with the lines around it, and the count does not say so."""
        dropped = self.telnet(self.hobb, "scene capture 2")

        self.assertIn("You dropped 1 pose(s) from before the scene.", dropped)
        assert [line.content for line in self.scene.interactions.all()] == ["stops humming."]


class FavoritesAndReactions(ScenePermissionJourneyCase):
    """Wren and Hobb mark Ysmay's line."""

    def mark(self, character_pk: int, route: str, line_pk: int):
        body: dict[str, Any] = {"interaction": line_pk}
        if route == REACTIONS:
            body["emoji"] = "\U0001f44d"
        return self.client_for(character_pk).post(route, body, format="json")

    @tag("regression")
    def test_a_line_the_player_may_not_read_is_answered_as_missing(self) -> None:
        """Regression for #5695. Nothing is recorded. The answer is true for a line the
        player has just heard and for one that was never there, so it is the same for both."""
        missing_pk = self.line_pk + 1000
        for route, model in ((FAVORITES, InteractionFavorite), (REACTIONS, InteractionReaction)):
            with self.subTest(route=route):
                unreadable = self.mark(self.wren_pk, route, self.line_pk)
                missing = self.mark(self.wren_pk, route, missing_pk)

                assert unreadable.status_code == status.HTTP_400_BAD_REQUEST, unreadable.data
                assert missing.status_code == status.HTTP_400_BAD_REQUEST
                assert set(unreadable.data) == {"interaction"}
                assert unreadable.data["interaction"] == [NOT_THAT_LINE]
                assert missing.data["interaction"] == unreadable.data["interaction"]
                assert not model.objects.exists()

                read = self.mark(self.hobb_pk, route, self.line_pk)
                assert read.status_code == status.HTTP_201_CREATED, read.data

    def test_a_blocked_player_is_not_told(self) -> None:
        """The ruling of #2996: marking a line by someone who blocked you answers as usual."""
        hobb, ysmay = self.character(self.hobb_pk), self.character(self.ysmay_pk)
        create_block(
            blocker_account=self.account_of(ysmay),
            blocker_persona=ysmay.sheet_data.primary_persona,
            blocked_persona=hobb.sheet_data.primary_persona,
            reason="Will not stop writing.",
            account_level=True,
        )

        for route in (FAVORITES, REACTIONS):
            with self.subTest(route=route):
                marked = self.mark(self.hobb_pk, route, self.line_pk)
                assert marked.status_code == status.HTTP_201_CREATED, marked.data

    def test_an_old_line_can_still_be_marked(self) -> None:
        """The scene log goes back further than the feed's 90 days, and so do the marks."""
        line = Interaction.objects.get(pk=self.line_pk)
        old = InteractionFactory(persona=line.persona, scene=self.supper, content="Pass the salt.")
        Interaction.objects.filter(pk=old.pk).update_with_reason(
            reason="journey: a line written last season",
            timestamp=timezone.now() - timedelta(days=120),
        )
        flush_cache()

        assert self.mark(self.hobb_pk, FAVORITES, old.pk).status_code == status.HTTP_201_CREATED
        assert self.mark(self.wren_pk, FAVORITES, old.pk).status_code == status.HTTP_400_BAD_REQUEST


class ChangingWhoReadsAScene(JourneyCase):
    """Ysmay and Hobb talk in her bedroom, a room off the public list. Wren is out in the square.

    The owner's ruling of 2026-12-30: "Scenes in private rooms should only be public if people
    explicitly set it to be so. They should be able to change that setting after it starts".
    """

    def setUp(self) -> None:
        super().setUp()
        self.bedroom = self.make_room("Ysmay's Bedroom")
        self.bedroom.room_profile.is_public = False
        self.bedroom.room_profile.save()
        self.square = self.make_room("The Square")
        self.ysmay = self.make_player("Ysmay", room=self.bedroom)
        self.hobb = self.make_player("Hobb", room=self.bedroom)
        self.wren = self.make_player("Wren", room=self.square)
        self.watch(self.ysmay, self.hobb, self.wren)

    def scene_in(self, room: ObjectDB) -> Scene:
        return Scene.objects.active_for_room(room).get()

    def lines_wren_reads(self, scene: Scene) -> list[str]:
        page = self.api(self.account_of(self.wren)).get(f"/api/interactions/?scene={scene.pk}")
        assert page.status_code == status.HTTP_200_OK, page.data
        return [row["content"] for row in page.data["results"]]

    def test_a_bedroom_scene_is_private_until_its_owner_opens_it(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ysmay, "scene start Supper")
        self.telnet(self.ysmay, "pose hides the will.")
        scene = self.scene_in(self.bedroom)
        assert "Supper (private)" in self.telnet(self.hobb, "scene")
        assert self.lines_wren_reads(scene) == []

        # Wren walks in after the start, so she owns nothing.
        self.wren.location = self.bedroom
        refused = self.web(self.wren, "set_scene_privacy", privacy="public").detail
        assert not refused.success
        assert self.scene_in(self.bedroom).privacy_mode == ScenePrivacyMode.PRIVATE
        self.wren.location = self.square

        opened = self.web(self.hobb, "set_scene_privacy", privacy="public").detail
        assert opened.success, opened.message
        self.assertShownRow(self.ysmay, "The scene is now public.")
        assert any("hides the will" in line for line in self.lines_wren_reads(scene))
        assert "Supper (public)" in self.telnet(self.hobb, "scene")

        self.telnet(self.ysmay, "scene privacy private")
        self.assertShownRow(self.hobb, "The scene is now private.")
        assert self.lines_wren_reads(scene) == []

    def test_only_the_gm_of_this_scene_may_open_it(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ysmay, "scene start Supper")
        scene = self.scene_in(self.bedroom)
        gm = self.account_of(self.make_player("Marrow", room=self.square))
        warden = GMCharacterFactory(db_key="Warden", location=self.bedroom)
        warden.db_account = gm
        assert not self.web(warden, "set_scene_privacy", privacy="public").detail.success
        assert self.scene_in(self.bedroom).privacy_mode == ScenePrivacyMode.PRIVATE

        SceneParticipationFactory(scene=scene, account=gm, is_gm=True)
        assert self.web(warden, "set_scene_privacy", privacy="public").detail.success

    def test_a_scene_in_the_square_stays_public(self) -> None:
        self.telnet(self.wren, "scene start")
        refused = self.telnet(self.wren, "scene privacy private")
        assert "Scenes in a public room are always public." in refused
        assert self.scene_in(self.square).privacy_mode == ScenePrivacyMode.PUBLIC

    def test_a_scene_that_keeps_no_record_never_starts_to(self) -> None:
        scene = SceneFactory(room=self.bedroom, privacy_mode=ScenePrivacyMode.EPHEMERAL)
        SceneOwnerParticipationFactory(scene=scene, account=self.account_of(self.ysmay))
        assert "This scene keeps no record." in self.telnet(self.ysmay, "scene privacy public")
        assert self.scene_in(self.bedroom).privacy_mode == ScenePrivacyMode.EPHEMERAL
