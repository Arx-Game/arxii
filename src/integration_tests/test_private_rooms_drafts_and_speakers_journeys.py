"""Events in private rooms, what a draft save may write, and who spoke in a scene (#5034)."""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionFactory
from world.distinctions.types import build_distinction_entry
from world.events.models import Event
from world.gm.factories import GMProfileFactory, StoryAreaFactory
from world.instances.factories import InstancedRoomFactory
from world.locations.factories import LocationOwnershipFactory, LocationTenancyFactory
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import InteractionFactory, SceneFactory
from world.scenes.interaction_services import get_active_scene
from world.skills.factories import SkillFactory
from world.skills.models import SkillPointBudget


class AnEventInAPrivateRoom(JourneyCase):
    """Ysmay owns a study that is not publicly listed. Hobb has no right to it."""

    def setUp(self) -> None:
        super().setUp()
        self.study = self.make_room("The Study")
        self.ysmay = self.make_player("Ysmay", room=self.study)
        self.hobb = self.make_player("Hobb", room=self.study)
        self.profile, _ = RoomProfile.objects.get_or_create(objectdb=self.study)
        self.profile.is_public = False
        self.profile.save()
        LocationOwnershipFactory(
            on_room=True,
            room_profile=self.profile,
            holder_persona=self.ysmay.sheet_data.primary_persona,
        )

    def _create(self, host: ObjectDB, room: RoomProfile | None = None):
        when = (timezone.now() + timedelta(days=2)).isoformat()
        body = {
            "name": "The Open House",
            "location": (room or self.profile).pk,
            "is_public": True,
            "scheduled_real_time": when,
            "scheduled_ic_time": when,
        }
        return self.api(self.account_of(host)).post("/api/events/", body, format="json")

    @tag("regression")
    def test_only_its_owner_opens_it_and_never_over_a_running_scene(self) -> None:
        """Regression for #5034. Any player could hold a public event in any room."""
        refused = self._create(self.hobb)
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertFalse(Event.objects.filter(location=self.profile).exists())

        created = self._create(self.ysmay)
        self.assertEqual(created.status_code, 201, created.content)
        url = f"/api/events/{Event.objects.get(location=self.profile).pk}/"
        owner = self.api(self.account_of(self.ysmay))
        scheduled = owner.post(f"{url}schedule/")
        self.assertEqual(scheduled.status_code, 200, scheduled.content)

        talk = SceneFactory(location=self.profile, privacy_mode=ScenePrivacyMode.PRIVATE)
        early = owner.post(f"{url}start/")
        self.assertEqual(early.status_code, 400, early.content)
        self.assertEqual(get_active_scene(self.study), talk)

        talk.finish_scene()
        started = owner.post(f"{url}start/")
        self.assertEqual(started.status_code, 200, started.content)

    def test_a_tenant_staff_and_a_gm_in_rooms_of_their_own_open_them(self) -> None:
        """Mira rents a room, Marrow is staff, and Ravenna is a GM with an area and a scene room."""
        mira, marrow, ravenna = (
            self.make_player(name, room=self.study) for name in ("Mira", "Marrow", "Ravenna")
        )
        rented = RoomProfileFactory(is_public=False)
        LocationTenancyFactory(room_profile=rented, tenant_persona=mira.sheet_data.primary_persona)
        self.account_of(marrow).is_staff = True
        self.account_of(marrow).save()
        gm = GMProfileFactory(account=self.account_of(ravenna))
        area_room = RoomProfileFactory(is_public=False, area=StoryAreaFactory(gm=gm).area)
        scene_room = InstancedRoomFactory(gm_owner=gm).room
        scene_room.is_public = False
        scene_room.save()

        for host, room in (
            (mira, rented),
            (marrow, self.profile),
            (ravenna, area_room),
            (ravenna, scene_room),
        ):
            with self.subTest(host=host.db_key, room=room.pk):
                refused = self._create(self.hobb, room)
                self.assertEqual(refused.status_code, 400, refused.content)
                created = self._create(host, room)
                self.assertEqual(created.status_code, 201, created.content)


class ADraftSave(JourneyCase):
    """A player saves a draft that holds one distinction."""

    @tag("regression")
    def test_a_save_keeps_the_players_words_and_the_servers_keys(self) -> None:
        """Regression for #5034. A save could write a distinction's price and bonus statistics."""
        player = AccountFactory(username="ysmays_player")
        held = build_distinction_entry(DistinctionFactory(cost_per_rank=10, max_rank=3), 1)
        held.pop("offer_ids", None)
        draft = CharacterDraftFactory(account=player, draft_data={"distinctions": [held]})
        url = f"/api/character-creation/drafts/{draft.pk}/"
        before = self.api(player).get(url).json()

        body = {
            "draft_data": {
                "first_name": "Ysmay",
                "distinctions": [{**held, "cost": 0}],
                "stats_post_cg_bonuses": {"strength": 10},
            }
        }
        saved = self.api(player).patch(url, body, format="json")
        self.assertEqual(saved.status_code, 200, saved.content)

        after = self.api(player).get(url).json()
        self.assertEqual(after["draft_data"]["first_name"], "Ysmay")
        self.assertEqual(after["draft_data"]["distinctions"], before["draft_data"]["distinctions"])
        self.assertNotIn("stats_post_cg_bonuses", after["draft_data"])
        self.assertEqual(after["cg_points_remaining"], before["cg_points_remaining"])


class ASkillBelowZero(FinalizationTestMixin, JourneyCase):
    """Wren's draft is ready to submit, apart from its skills."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory(username="wren_skills")
        self._setup_finalization_base(self, prefix="Skills", height_min=700, height_max=800)
        self.draft = self._create_base_draft(first_name="Wren")

    @tag("regression")
    def test_it_is_refused_at_submit(self) -> None:
        """Regression for #5034. A skill below 0 paid for skills past the budget."""
        budget = SkillPointBudget.get_active_budget()
        bought = {str(SkillFactory().pk): budget.max_skill_value for _ in range(5)}
        over = sum(bought.values()) - budget.total_points
        self.assertGreater(over, 0)
        below = str(SkillFactory().pk)
        url = f"/api/character-creation/drafts/{self.draft.pk}/"
        player = self.api(self.account)

        saved = player.patch(
            url, {"draft_data": {"skills": {**bought, below: -over}}}, format="json"
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertIn(
            f"Skill value ({-over}) is below 0.", str(player.get(url).json()["stage_errors"])
        )
        refused = player.post(f"{url}submit/")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], "Draft is not complete enough to submit.")

        player.patch(url, {"draft_data": {"skills": {below: 0}}}, format="json")
        sent = player.post(f"{url}submit/")
        self.assertEqual(sent.status_code, 201, sent.content)


class WhoSpokeInAPrivateScene(JourneyCase):
    """Ysmay speaks in a private scene. Hobb was not in it."""

    @tag("regression")
    def test_the_speakers_are_named_only_to_those_who_may_read_it(self) -> None:
        """Regression for #5034. The persona list named a private scene's speakers to anyone."""
        parlor = self.make_room("The Parlor")
        ysmay, hobb = (self.make_player(name, room=parlor) for name in ("Ysmay", "Hobb"))
        scene = SceneFactory(
            privacy_mode=ScenePrivacyMode.PRIVATE, participants=[self.account_of(ysmay)]
        )
        speaker = ysmay.sheet_data.primary_persona
        InteractionFactory(scene=scene, persona=speaker)

        def speakers(account) -> list[int]:
            read = self.api(account).get("/api/personas/", {"scene": scene.pk})
            self.assertEqual(read.status_code, 200, read.content)
            return [row["id"] for row in read.json()["results"]]

        self.assertEqual(speakers(self.account_of(ysmay)), [speaker.pk])
        self.assertEqual(speakers(self.account_of(hobb)), [])
        self.assertEqual(speakers(None), [])
