"""Journeys through a newcomer's first mission: five faults a new player met there.

One scenario serves all of them. Tamsin is new: alone in The Practice Yard, the room of her
first step, holding the thread to her Gift that every new character starts with and the
mission the game hands out at the start. Wren is a second player who can come in.
"""

from __future__ import annotations

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.scripts.taskhandler import TASK_HANDLER
from evennia.utils.idmapper.models import flush_cache
from twisted.internet.task import Clock

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from commands import pending_actions
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from integration_tests.harness import ComesAndGoes
from server.conf.at_server_startstop import at_server_start
from world.character_sheets.factories import MoodOptionFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import OpponentTier
from world.combat.factories import CombatEncounterFactory, ThreatPoolFactory
from world.combat.services import add_opponent
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.events.constants import EventStatus
from world.events.factories import EventFactory
from world.events.models import Event
from world.events.services import invite_persona
from world.game_clock.task_registry import clear_registry
from world.magic.constants import TargetKind
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkFactory,
)
from world.magic.services.creation_personalization import apply_creation_personalizations
from world.magic.types.personalization import TechniquePersonalizationPick
from world.missions.constants import (
    ExternalAct,
    GiverKind,
    MissionStatus,
    NodeLocationMode,
    OptionKind,
)
from world.missions.factories import (
    MissionGiverFactory,
    MissionNodeFactory,
    MissionOptionFactory,
    MissionParticipantFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionGiver, MissionInstance, MissionOption, MissionTemplate
from world.player_submissions.models import SystemErrorReport
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.action_models import SceneActionRequest
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.models import Scene
from world.stealth.constants import UNSEEN_PRESENCE_MARKER
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

WAITS_LINE = "This step ends when your character does what it asks."
ELSEWHERE_LINE = "There are no options here. Follow where the compass points."
AREA_REFUSAL = "A spell that harms everybody in a room can only be cast in a fight."
CAST_URL = "/api/action-requests/cast/"


class NewcomerFirstMission(ComesAndGoes):
    """Tamsin alone in her first mission's room; Wren waits in the alley outside it."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        yard = cls.make_room("The Practice Yard")
        alley = cls.make_room("The Alley")
        for name, here, there in (("alley", yard, alley), ("yard", alley, yard)):
            ObjectDBFactory(
                db_key=name,
                db_typeclass_path="typeclasses.exits.Exit",
                location=here,
                destination=there,
            )
        tamsin = cls.make_player("Tamsin", room=yard)
        wren = cls.make_player("Wren", room=alley)
        sheet = tamsin.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)

        # The one technique she has harms everybody in the room.
        gift = GiftFactory(name="Ember")
        ThreadFactory(owner=sheet, target_kind=TargetKind.GIFT, target_gift=gift, target_trait=None)
        sweep = TechniqueFactory(
            gift=gift,
            name="Sweep",
            target_type=ActionTargetType.AREA,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        TechniqueDamageProfileFactory(
            technique=sweep,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=False,
        )
        CharacterTechniqueFactory(character=sheet, technique=sweep)

        cls.first_steps = cls._mission("The Road In", ExternalAct.COVENANT_SWORN, rooms=[])
        cls.spark = cls._mission("First Spark", ExternalAct.TECHNIQUE_CAST, rooms=[yard])
        cls.loom = cls._mission("The Loom", ExternalAct.THREAD_WOVEN, rooms=[])
        errand = cls._mission("An Errand in the Alley", ExternalAct.COVENANT_SWORN, rooms=[])
        giver = MissionGiverFactory(name="alley", giver_kind=GiverKind.ROOM_TRIGGER, target=alley)
        giver.templates.add(MissionTemplate.objects.get(pk=errand))
        MoodOptionFactory(name="Angry", sort_order=1)

        cls.yard_id, cls.alley_id = yard.pk, alley.pk
        cls.tamsin_id, cls.wren_id = tamsin.pk, wren.pk
        cls.sweep_id = sweep.pk
        flush_cache()

    @staticmethod
    def _mission(name: str, act: str, *, rooms: list) -> int:
        """A mission whose first step waits for ``act``, in ``rooms`` or anywhere."""
        template = MissionTemplateFactory(name=name)
        entry = MissionNodeFactory(
            template=template,
            key="start",
            is_entry=True,
            location_mode=NodeLocationMode.ROOMS if rooms else NodeLocationMode.ANYWHERE,
        )
        entry.locations.set([room.room_profile for room in rooms])
        done = MissionNodeFactory(template=template, key="done")
        MissionOptionFactory(
            node=entry,
            option_kind=OptionKind.EXTERNAL_ACT,
            required_act=act,
            branch_target=done,
        )
        return template.pk

    def setUp(self) -> None:
        super().setUp()
        self.yard = ObjectDB.objects.get(pk=self.yard_id)
        self.alley = ObjectDB.objects.get(pk=self.alley_id)
        self.tamsin = ObjectDB.objects.get(pk=self.tamsin_id)
        self.wren = ObjectDB.objects.get(pk=self.wren_id)
        # The anti-spam memory is process-wide and keyed by sheet pk.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)
        self.clock = Clock()
        clock_before = TASK_HANDLER.clock
        TASK_HANDLER.clock = self.clock
        self.addCleanup(setattr, TASK_HANDLER, "clock", clock_before)

    # -- what staff hand out, and what the pages read ---------------------------

    def hand_out(self, template_id: int, character) -> int:
        """Staff give ``character`` a mission from its admin page; the run's id."""
        self.sign_in_staff(f"warden-{template_id}-{character.pk}")
        response = self.client.post(
            f"/api/missions/templates/{template_id}/assign/",
            {"character": character.pk},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def journal(self) -> dict[str, dict]:
        """Tamsin's journal page, by mission name."""
        response = self.api_as(self.tamsin).get("/api/missions/journal/")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        rows = body["results"] if isinstance(body, dict) else body
        return {row["template_name"]: row for row in rows}

    def beat(self, run_id: int) -> dict:
        response = self.api_as(self.tamsin).get(f"/api/missions/journal/{run_id}/beat/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def walk(self, character, exit_name: str) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(character, exit_name)

    def a_scene_in_the_yard(self, privacy_mode: str = ScenePrivacyMode.PUBLIC) -> int:
        scene = SceneFactory(
            room=self.yard, name="An evening in the yard", privacy_mode=privacy_mode
        )
        invalidate_active_scene_cache(self.yard)
        return scene.pk

    def a_private_scene_with_a_line(self, line: str) -> int:
        """A private scene in the yard in which Tamsin has said ``line``."""
        scene_id = self.a_scene_in_the_yard(ScenePrivacyMode.PRIVATE)
        self.telnet(self.tamsin, line)
        return scene_id

    def restart(self) -> None:
        """The server starts again: what the rooms and the timers held in memory is gone."""
        for call in self.clock.getDelayedCalls():
            call.cancel()
        del self.yard.ndb.empty_scene_wait
        self.addCleanup(clear_registry)
        at_server_start()

    def scene_runs(self, scene_id: int) -> bool:
        response = self.api(self.account_of(self.tamsin)).get(f"/api/scenes/{scene_id}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["is_active"]

    # -- 1. a step that waits for an act ------------------------------------------

    @tag("regression")
    def test_a_step_that_waits_for_a_cast_does_not_send_her_away(self) -> None:
        """Regression for a step tied to a room that waits for an act: standing in that room,
        she was told to go somewhere else."""
        run_id = self.hand_out(self.spark, self.tamsin)

        self.assertIs(self.beat(run_id).get("waits_for_act"), True)
        told = self.telnet(self.tamsin, f"mission beat {run_id}")
        self.assertIn(WAITS_LINE, told)
        self.assertNotIn(ELSEWHERE_LINE, told)

        self.walk(self.tamsin, "alley")
        self.assertIs(self.beat(run_id)["waits_for_act"], False)
        self.assertIn(ELSEWHERE_LINE, self.telnet(self.tamsin, f"mission beat {run_id}"))

        # Back again, the same step for two, on the group's card.
        self.walk(self.tamsin, "yard")
        MissionParticipantFactory(
            instance=MissionInstance.objects.get(pk=run_id), character=self.wren.sheet_data
        )
        group = self.api_as(self.tamsin).get(f"/api/missions/journal/{run_id}/group-beat/")
        self.assertEqual(group.status_code, 200, group.content)
        self.assertIs(group.json()["group_beat"]["waits_for_act"], True)

    @tag("regression")
    def test_a_step_that_waits_for_an_act_says_which(self) -> None:
        """Regression for #6119: what staff wrote on the step was never shown."""
        run_id = self.hand_out(self.spark, self.tamsin)
        step = MissionOption.objects.get(node__template_id=self.spark)
        step.authored_ic_framing = "Cast a technique."
        step.save()

        self.assertEqual(self.beat(run_id)["act_asked"], "Cast a technique.")
        self.assertIn("Cast a technique.", self.telnet(self.tamsin, f"mission beat {run_id}"))
        self.walk(self.tamsin, "alley")
        self.assertEqual(self.beat(run_id)["act_asked"], "")

    # -- 2. a spell that harms everybody, cast alone ------------------------------

    def web_cast(self, scene_id: int):
        return self.api_as(self.tamsin).post(
            CAST_URL,
            {
                "scene": scene_id,
                "initiator_persona": self.tamsin.sheet_data.primary_persona.pk,
                "technique_id": self.sweep_id,
                "target_persona": None,
            },
            format="json",
        )

    @tag("regression")
    def test_alone_she_may_cast_the_spell_that_harms_everybody(self) -> None:
        """Regression for a room-wide harmful spell refused outside a fight with nobody else
        in the room, so the step that asks for a cast could not be taken."""
        run_id = self.hand_out(self.spark, self.tamsin)
        scene_id = self.a_scene_in_the_yard()
        success = CheckOutcome.objects.get(name="Success")

        with force_every_check_outcome(success):
            told = self.telnet(self.tamsin, "cast Sweep")
        self.assertNotIn(AREA_REFUSAL, told)
        self.assertEqual(self.journal()["First Spark"]["current_node_key"], "done")
        self.assertEqual(MissionInstance.objects.get(pk=run_id).current_node.key, "done")
        with force_every_check_outcome(success):
            response = self.web_cast(scene_id)
        self.assertEqual(response.status_code, 201, response.content)

        casts = SceneActionRequest.objects.filter(scene_id=scene_id).count()
        self.walk(self.wren, "yard")
        for hidden in (False, True):
            if hidden:
                shroud = ConditionTemplateFactory(
                    name="Shrouded",
                    category=ConditionCategoryFactory(conceals_from_perception=True),
                )
                ConditionInstanceFactory(target=self.wren, condition=shroud)
                self.assertTrue(ConditionInstance.objects.filter(target=self.wren).exists())
            with self.subTest(hidden=hidden):
                # The room itself tells her that somebody unseen is there, so the refusal
                # is no way to find out.
                looked = self.telnet(self.tamsin, "look")
                self.assertIs(UNSEEN_PRESENCE_MARKER in looked, hidden)
                pending_actions._LAST_ACTED.clear()
                self.assertIn(AREA_REFUSAL, self.telnet(self.tamsin, "cast Sweep"))
                refused = self.web_cast(scene_id)
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertIn(AREA_REFUSAL, str(refused.json()))
        self.assertEqual(SceneActionRequest.objects.filter(scene_id=scene_id).count(), casts)

    # -- 3. a page loaded again ----------------------------------------------------

    @tag("regression")
    def test_a_page_loaded_again_keeps_the_scene_and_what_it_held(self) -> None:
        """Regression for a scene ended, with its declared feelings, when the page of a
        character alone in the room was loaded again."""
        self.arrive(self.tamsin)
        scene_id = self.a_scene_in_the_yard()
        self.assertIn("You feel angry.", self.telnet(self.tamsin, "feel Angry"))

        self.leave(self.tamsin)
        self.assertTrue(self.scene_runs(scene_id), "a lost connection ended the scene at once")
        self.arrive(self.tamsin)
        self.assertIn("angry", self.telnet(self.tamsin, "feel"))
        self.clock.advance(120)
        self.assertTrue(self.scene_runs(scene_id), "it ended although she came back")

        # Each departure has its own two minutes: an earlier one's end is no part of them.
        self.leave(self.tamsin)
        self.clock.advance(100)
        self.arrive(self.tamsin)
        self.leave(self.tamsin)
        self.clock.advance(119)
        self.assertTrue(self.scene_runs(scene_id), "an earlier departure's time ended it")
        self.clock.advance(1)
        self.assertFalse(self.scene_runs(scene_id), "nobody came back, and it still runs")

        # A restart: the timers of the old server are gone. She finds her scene; an empty
        # room's scene ends.
        self.arrive(self.tamsin)
        kept = self.a_scene_in_the_yard()
        abandoned = SceneFactory(room=self.make_room("The Loft")).pk
        # A server that was killed took nobody off the grid: nobody plays this one.
        cellar = self.make_room("The Cellar")
        self.make_player("Ash", room=cellar)
        stranded = SceneFactory(room=cellar).pk
        self.leave(self.tamsin)
        self.restart()
        self.assertTrue(self.scene_runs(kept))
        self.arrive(self.tamsin)
        self.clock.advance(120)
        self.assertTrue(self.scene_runs(kept), "she came back to her scene, and lost it")
        self.assertFalse(self.scene_runs(abandoned), "an empty room's scene never ended")
        self.assertFalse(Scene.objects.get(pk=stranded).is_active)

        # Walking out ends it at once, as before.
        self.walk(self.tamsin, "alley")
        self.assertFalse(Scene.objects.get(pk=kept).is_active)

    @tag("regression")
    def test_a_wait_ends_no_scene_but_its_own_and_is_not_cut_short(self) -> None:
        """Regression for the wait of an empty room ending a scene that began meanwhile, and
        for a scene lost to a page loaded again because the other person walked out."""
        self.arrive(self.tamsin)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")

        with self.subTest("the other one walks out while her page loads"):
            scene_id = self.a_scene_in_the_yard()
            self.telnet(self.tamsin, "feel Angry")
            self.leave(self.tamsin)
            self.walk(self.wren, "alley")
            self.assertTrue(self.scene_runs(scene_id))
            self.arrive(self.tamsin)
            self.assertIn("angry", self.telnet(self.tamsin, "feel"))

        with self.subTest("the same, and she does not come back"):
            self.walk(self.wren, "yard")
            self.leave(self.tamsin)
            self.walk(self.wren, "alley")
            self.clock.advance(120)
            self.assertFalse(self.scene_runs(scene_id))

        with self.subTest("staff end the scene, and another begins in the empty room"):
            self.arrive(self.tamsin)
            ended = self.a_scene_in_the_yard()
            self.leave(self.tamsin)
            staff = self.api(AccountFactory(username="warden", is_staff=True))
            self.assertEqual(staff.post(f"/api/scenes/{ended}/finish/").status_code, 200)
            begun = self.a_scene_in_the_yard()
            self.clock.advance(120)
            self.assertTrue(self.scene_runs(begun))

    @tag("regression")
    def test_a_room_that_staff_remove_ends_its_scene(self) -> None:
        """Regression for the scene of a removed room that ran on for ever, because its last
        player had left the game a moment before."""
        self.arrive(self.tamsin)
        scene_id = self.a_scene_in_the_yard()
        self.leave(self.tamsin)
        staff = self.account_of(self.wren)
        staff.is_staff = True
        staff.save()

        removed = self.web(self.wren, "staff_remove_room", room_id=self.yard_id)

        self.assertEqual(removed.detail.message, "Room removed.")
        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

    @tag("regression")
    def test_a_room_destroyed_around_somebody_ends_its_scene(self) -> None:
        """Regression for the scene of a room destroyed while one player stood in it and
        another's connection was lost. It ran on for ever."""
        self.arrive(self.tamsin)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")
        scene_id = self.a_scene_in_the_yard()
        self.leave(self.tamsin)

        with override_settings(DEFAULT_HOME="#0"):  # nowhere to move her to
            self.yard.delete()

        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

    def lines_read_by(self, character, scene_id: int) -> str:
        response = self.api_as(character).get(f"/api/interactions/?scene={scene_id}")
        self.assertEqual(response.status_code, 200, response.content)
        return response.content.decode()

    @tag("regression")
    def test_a_stranger_does_not_take_over_a_private_scene_that_waits(self) -> None:
        """Regression for a private scene that waited in an empty room and took in whoever
        came by. One pose of theirs, and they read all that was said before."""
        self.yard.room_profile.is_public = False
        self.yard.room_profile.save()
        self.arrive(self.tamsin)
        self.arrive(self.wren)
        scene_id = self.a_private_scene_with_a_line("pose hides the key under the third stone.")
        self.assertIn("third stone", self.lines_read_by(self.tamsin, scene_id))

        self.leave(self.tamsin)
        self.assertTrue(self.scene_runs(scene_id))
        self.walk(self.wren, "yard")
        self.telnet(self.wren, "pose looks around.")
        self.assertNotIn("third stone", self.lines_read_by(self.wren, scene_id))
        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

        # Entering the game there is no more than walking in, after a restart as before one.
        self.leave(self.wren)
        self.arrive(self.tamsin)
        self.assertEqual(self.tamsin.location, self.yard)
        log = self.a_private_scene_with_a_line("pose tells the wall of the key.")
        self.leave(self.tamsin)
        self.restart()
        self.arrive(self.wren)
        self.telnet(self.wren, "pose sits down.")
        self.assertNotIn("tells the wall", self.lines_read_by(self.wren, log))
        self.assertFalse(Scene.objects.get(pk=log).is_active)

    @tag("regression")
    def test_who_left_before_a_private_scene_began_is_no_part_of_it(self) -> None:
        """Regression for a private scene that took in somebody who had left the game in its
        room before it began. One pose of theirs, and they read all that was said."""
        self.yard.room_profile.is_public = False
        self.yard.room_profile.save()
        self.arrive(self.tamsin)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")
        self.leave(self.wren)

        scene_id = self.a_private_scene_with_a_line("pose hides the key under the third stone.")
        self.leave(self.tamsin)
        self.arrive(self.wren)
        self.telnet(self.wren, "pose looks around.")

        self.assertNotIn("third stone", self.lines_read_by(self.wren, scene_id))
        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

    @tag("regression")
    def test_who_was_part_of_a_private_scene_finds_it_running(self) -> None:
        """Regression for a private scene ended by somebody who was part of it, when nobody
        else was there for a moment."""
        self.yard.room_profile.is_public = False
        self.yard.room_profile.save()
        self.arrive(self.tamsin)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")

        with self.subTest("somebody who only listened, and lost the connection too"):
            scene_id = self.a_private_scene_with_a_line("pose tells Wren of the key.")
            self.leave(self.wren)
            self.leave(self.tamsin)
            self.arrive(self.wren)
            self.assertTrue(self.scene_runs(scene_id))
            self.arrive(self.tamsin)

        with self.subTest("the same, when a wait has ended while the scene went on"):
            self.leave(self.wren)
            self.clock.advance(120)
            self.assertTrue(self.scene_runs(scene_id))
            self.leave(self.tamsin)
            self.arrive(self.wren)
            self.assertTrue(self.scene_runs(scene_id))
            self.arrive(self.tamsin)

        with self.subTest("a listener who comes back as another of their characters"):
            self.leave(self.wren)
            self.leave(self.tamsin)
            ash = self.make_player("Ash", room=self.yard)
            self.hand_over(ash, self.account_of(self.wren))
            self.arrive(ash)
            self.assertTrue(self.scene_runs(scene_id))
            self.arrive(self.tamsin)
            self.leave(ash)
            self.arrive(self.wren)

        with self.subTest("an owner who said nothing, back after a restart"):
            SceneParticipationFactory(
                scene=Scene.objects.get(pk=scene_id), account=self.account_of(self.wren)
            )
            self.leave(self.wren)
            self.leave(self.tamsin)
            self.restart()
            self.arrive(self.wren)
            self.assertTrue(self.scene_runs(scene_id))

        with self.subTest("a story character a GM puts there, whom nobody plays"):
            self.leave(self.wren)
            self.a_story_character().move_to(self.yard, quiet=True)
            self.assertTrue(self.scene_runs(scene_id))
            self.arrive(self.wren)

        with self.subTest("a scene that kept no line has nothing to read"):
            self.walk(self.wren, "alley")
            quiet = self.a_scene_in_the_yard(ScenePrivacyMode.PRIVATE)
            self.arrive(self.tamsin)
            self.leave(self.tamsin)
            self.walk(self.wren, "yard")
            self.assertTrue(Scene.objects.get(pk=quiet).is_active)

    @tag("regression")
    def test_another_player_of_a_story_character_is_no_part_of_the_scene(self) -> None:
        """Regression for a private scene that took in the next player of a story character,
        because somebody else had played it there."""
        self.yard.room_profile.is_public = False
        self.yard.room_profile.save()
        self.arrive(self.tamsin)
        maud = self.a_story_character()
        maud.move_to(self.yard, quiet=True)
        self.arrive(maud)
        scene_id = self.a_private_scene_with_a_line("pose hides the key under the third stone.")
        self.leave(maud)
        self.leave(self.tamsin)

        self.hand_over(maud, self.account_of(self.wren))
        self.arrive(maud)
        self.telnet(maud, "pose looks around.")

        self.assertNotIn("third stone", self.lines_read_by(maud, scene_id))
        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

    @tag("regression")
    def test_a_deeper_dream_is_left_and_entered_like_any_room(self) -> None:
        """Regression for a scene that ran on after its last player rose from a dream or fell
        into a deeper one, and then took in a stranger who came the same way."""
        self.yard.room_profile.is_public = False
        self.yard.room_profile.save()
        self.arrive(self.tamsin)
        self.arrive(self.wren)

        left = self.a_scene_in_the_yard()
        self.tamsin.place_directly_in(self.alley)
        self.assertFalse(Scene.objects.get(pk=left).is_active)

        self.tamsin.place_directly_in(self.yard)
        scene_id = self.a_private_scene_with_a_line("pose hides the key under the third stone.")
        # She wakes from a dreamwalk whose host has come to the room she sleeps in.
        self.tamsin.place_directly_in(self.yard)
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)
        self.leave(self.tamsin)
        self.wren.place_directly_in(self.yard)
        self.telnet(self.wren, "pose looks around.")
        self.assertNotIn("third stone", self.lines_read_by(self.wren, scene_id))

    def hand_over(self, character, account) -> None:
        """From now on ``account``'s player plays ``character``."""
        tenure = character.sheet_data.roster_entry.current_tenure
        tenure.player_data = account.player_data
        tenure.save()
        character.db_account = account

    def a_story_character(self):
        """Old Maud, whom nobody plays, in a room of her own."""
        npc = self.make_player("Old Maud", room=self.make_room("The Loft"))
        npc.sheet_data.roster_entry.roster = RosterFactory(name="NPCs", roster_type=RosterType.NPC)
        npc.sheet_data.roster_entry.save()
        return npc

    def a_running_event(self) -> tuple[Event, int]:
        """A private event in the yard that has begun, with Wren as a guest, and its scene."""
        self.yard.room_profile.is_public = False
        self.yard.room_profile.save()
        event = EventFactory(
            location=self.yard.room_profile, status=EventStatus.SCHEDULED, is_public=False
        )
        invite_persona(event, self.wren.sheet_data.primary_persona)
        self.staff = self.api(AccountFactory(username="warden", is_staff=True))
        started = self.staff.post(f"/api/events/{event.pk}/start/")
        self.assertEqual(started.status_code, 200, started.content)
        return event, Scene.objects.get(event=event).pk

    @tag("regression")
    def test_a_restart_leaves_a_running_event_its_scene(self) -> None:
        """Regression for the scene of a running event ended by a server start, or by the
        first guest who came back and stepped out while the others were on their way, or by a
        story character taken out of the empty room. The event cannot be started again, so it
        had no scene from then on."""
        event, scene_id = self.a_running_event()

        self.arrive(self.tamsin)
        self.leave(self.tamsin)
        self.restart()
        self.arrive(self.tamsin)
        self.walk(self.tamsin, "alley")
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")
        self.clock.advance(120)
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)

        # Everybody loses the connection for longer than the wait.
        self.walk(self.tamsin, "yard")
        self.walk(self.wren, "alley")
        self.leave(self.wren)
        self.leave(self.tamsin)
        self.clock.advance(120)
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)

        # A GM takes away a story character whom nobody plays.
        maud = self.a_story_character()
        maud.move_to(self.yard, quiet=True)
        maud.move_to(self.alley, quiet=True)
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)

        # A guest who comes late, when all the others have just lost their connection.
        self.arrive(self.tamsin)
        self.telnet(self.tamsin, "pose lights the candles.")
        self.leave(self.tamsin)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)

        completed = self.staff.post(f"/api/events/{event.pk}/complete/")
        self.assertEqual(completed.status_code, 200, completed.content)
        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

    @tag("regression")
    def test_the_last_guest_who_walks_out_ends_the_scene_of_an_event(self) -> None:
        """Regression for the scene of a running event that went on in an empty room, because
        its last guest walked out while another guest's connection was lost."""
        _event, scene_id = self.a_running_event()
        self.arrive(self.tamsin)
        self.arrive(self.wren)
        self.walk(self.wren, "yard")

        self.leave(self.wren)
        self.walk(self.tamsin, "alley")
        self.assertTrue(Scene.objects.get(pk=scene_id).is_active)
        self.clock.advance(120)

        self.assertFalse(Scene.objects.get(pk=scene_id).is_active)

    # -- 4. a step that asks for a woven thread -----------------------------------

    @tag("regression")
    def test_the_threads_of_creation_are_no_threads_she_wove(self) -> None:
        """Regression for the step that asks for a woven thread ending the moment it was
        given, on the Gift thread every new character starts with, or on the thread a perk
        picked in creation comes with."""
        perk = ThreadPerkFactory(target_kind=TargetKind.TECHNIQUE)
        apply_creation_personalizations(
            self.tamsin.sheet_data,
            [TechniquePersonalizationPick(technique_id=self.sweep_id, perk_id=perk.pk)],
            resonance=ResonanceFactory(name="Wrath"),
        )
        self.hand_out(self.loom, self.tamsin)
        self.assertEqual(self.journal()["The Loom"]["status"], MissionStatus.ACTIVE)
        self.assertEqual(self.journal()["The Loom"]["current_node_key"], "start")

        # A thread she wove counts as before.
        ThreadFactory(owner=self.wren.sheet_data)
        run_id = self.hand_out(self.loom, self.wren)
        self.assertEqual(MissionInstance.objects.get(pk=run_id).current_node.key, "done")

    # -- 5. a place that gives a mission ------------------------------------------

    @tag("regression")
    def test_a_place_gives_a_newcomer_its_mission(self) -> None:
        """Regression for no place ever giving a newcomer a mission, because the one the
        game hands out at the start counted as one a place had given."""
        self.hand_out(self.first_steps, self.tamsin)

        self.walk(self.tamsin, "alley")

        self.assertEqual(self.journal()["An Errand in the Alley"]["status"], MissionStatus.ACTIVE)

    @tag("regression")
    def test_an_opponent_added_where_a_place_gives_a_mission_is_no_error(self) -> None:
        """Regression for #5992. Each opponent a GM added in such a room was offered the
        mission, and staff got a system error for it."""
        alley = MissionGiver.objects.get(name="alley").target
        fight = CombatEncounterFactory(room=alley)

        add_opponent(
            fight,
            name="Harl",
            tier=OpponentTier.MOOK,
            threat_pool=ThreatPoolFactory(),
            max_health=5,
        )

        self.assertIn("Harl", [body.key for body in alley.contents])
        self.assertEqual(list(SystemErrorReport.objects.values_list("message", flat=True)), [])

    def test_a_mission_from_a_place_switched_off_still_counts(self) -> None:
        """One mission from a place at a time, also when staff has switched that place off."""
        self.walk(self.tamsin, "alley")
        self.assertIn("An Errand in the Alley", self.journal())
        alley = MissionGiver.objects.get(name="alley")
        alley.is_active = False
        alley.save()
        yard = MissionGiverFactory(name="yard", giver_kind=GiverKind.ROOM_TRIGGER, target=self.yard)
        yard.templates.add(MissionTemplate.objects.get(pk=self.loom))

        self.walk(self.tamsin, "yard")
        self.assertNotIn("The Loom", self.journal())

        errand = MissionInstance.objects.get(template__name="An Errand in the Alley")
        errand.status = MissionStatus.ABANDONED
        errand.save()
        self.walk(self.tamsin, "alley")
        self.walk(self.tamsin, "yard")
        self.assertIn("The Loom", self.journal())
