"""Journeys for who is in the room (#5774): the page, the table, the scene and the walk.

Ysmay, Hobb and Bram are in the Taproom, which has one table and opens onto the Yard; the
Lane lies beyond the Yard. Wren is Ysmay's player's other character and stands in the Lane.
Each test changes one thing. The expected results come from the issue: a page shows who and
what is there now, leaving a room by any way takes the character off their place, a page's
scene and table belong to the character that page plays, a new scene gathers only lines written
in its own room, a walk ends when the character is no longer on its route, and a spell reaches
the people the caster can see and pick.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create
from evennia.utils.idmapper.models import flush_cache

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionTargetType
from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import GMCharacterFactory
from integration_tests.harness import JourneyCase
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.services import (
    connect_positions,
    create_conjured_obstacle,
    edge_between,
    edge_blocks_crossing,
)
from world.character_sheets.factories import MoodOptionFactory
from world.checks.test_helpers import force_check_outcome
from world.companions.factories import CompanionFactory
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import apply_condition, has_condition
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CharacterCovenantRole
from world.dreams.models import DreamReflection
from world.events.constants import EventStatus
from world.events.factories import EventFactory
from world.events.services import start_event
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima
from world.magic.models.techniques import ConditionTargetKind, Technique
from world.magic.services.moods import mood_words
from world.scenes.constants import InteractionMode, SceneAction, SceneClockClosedReason
from world.scenes.factories import (
    PlaceFactory,
    SceneClockFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.models import (
    Interaction,
    Persona,
    PrecaptureConsentRequest,
    Scene,
)
from world.scenes.place_models import InteractionReceiver, Place, PlacePresence
from world.scenes.place_services import ensure_scene_for_location
from world.scenes.services import active_persona_for_sheet, create_mask, set_active_persona
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.factories import grant_dreamside_opening
from world.vitals.models import CharacterVitals

if TYPE_CHECKING:
    from rest_framework.response import Response

#: Existing refusals, quoted from the services that already say them.
HARMS_A_WHOLE_ROOM = "A spell that harms everybody in a room can only be cast in a fight."
NOT_AT_A_PLACE = "You are not at a place. Join one first."
CAST = "/api/action-requests/cast/"


def face_of(character: ObjectDB) -> Persona:
    """The face ``character`` wears now."""
    return active_persona_for_sheet(character.character_sheet)


class _TheTaproom(JourneyCase):
    """The rooms, the table and the people, built once; the class holds primary keys only."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        taproom = cls.make_room("The Taproom")
        yard = cls.make_room("The Yard")
        lane = cls.make_room("The Lane")
        for room in (taproom, yard, lane):
            profile = room.room_profile
            profile.is_public = True
            profile.save()
        cls.exit_between("out", taproom, yard)
        cls.exit_between("in", yard, taproom)
        cls.exit_between("lane", yard, lane)
        cls.table_pk = PlaceFactory(room=taproom.room_profile, name="The Long Table").pk
        cls.taproom_pk, cls.yard_pk, cls.lane_pk = taproom.pk, yard.pk, lane.pk
        cls.ysmay_pk = cls.make_player("Ysmay", room=taproom).pk
        cls.hobb_pk = cls.make_player("Hobb", room=taproom).pk
        cls.bram_pk = cls.make_player("Bram", room=taproom).pk
        cls.wren_pk = cls.other_character_of(cls.ysmay_pk, "Wren", room=lane).pk
        flush_cache()

    @staticmethod
    def exit_between(name: str, start: ObjectDB, end: ObjectDB) -> ObjectDB:
        return evennia_create.create_object(
            "typeclasses.exits.Exit", key=name, location=start, destination=end
        )

    @classmethod
    def other_character_of(cls, first_pk: int, name: str, *, room: ObjectDB) -> ObjectDB:
        """One more character of the account that plays the character ``first_pk``."""
        first = ObjectDB.objects.get(pk=first_pk)
        player = first.character_sheet.roster_entry.current_tenure.player_data
        other = cls.make_player(name, room=room)
        entry = other.character_sheet.roster_entry
        tenure = entry.current_tenure
        tenure.player_data = player
        tenure.save()
        other.db_account = player.account
        other.save()
        return other

    def setUp(self) -> None:
        super().setUp()
        self._pages: dict[int, MagicMock] = {}
        self._waiting: list[tuple[Callable[..., object], tuple[Any, ...]]] = []

    @staticmethod
    def _object(pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    @property
    def taproom(self) -> ObjectDB:
        return self._object(self.taproom_pk)

    @property
    def yard(self) -> ObjectDB:
        return self._object(self.yard_pk)

    @property
    def lane(self) -> ObjectDB:
        return self._object(self.lane_pk)

    @property
    def ysmay(self) -> ObjectDB:
        return self._object(self.ysmay_pk)

    @property
    def hobb(self) -> ObjectDB:
        return self._object(self.hobb_pk)

    @property
    def bram(self) -> ObjectDB:
        return self._object(self.bram_pk)

    @property
    def wren(self) -> ObjectDB:
        return self._object(self.wren_pk)

    @property
    def table(self) -> Place:
        return Place.objects.get(pk=self.table_pk)

    # -- a browser tab --------------------------------------------------------

    def open_page(self, character: ObjectDB, *, account: Any = None) -> MagicMock:
        """A browser tab that plays ``character``: one session on the character and its account."""
        page = self.connect_session(account or self.account_of(character))
        page.puppet = character
        sessions = [page]
        for name, answer in (("all", lambda: list(sessions)), ("count", lambda: len(sessions))):
            patched = patch.object(character.sessions, name, side_effect=answer)
            patched.start()
            self.addCleanup(patched.stop)
        self._pages[character.pk] = page
        page.close_tab = sessions.clear
        return page

    def frames(self, character: ObjectDB, kind: str) -> list[dict[str, Any]]:
        """Every ``kind`` message the tab that plays ``character`` was sent, oldest first."""
        sent = [call.kwargs for call in self._pages[character.pk].data_out.call_args_list]
        if "msg" in character.__dict__:  # a watched character keeps its messages in a mailbox
            sent += [kwargs for _args, kwargs in self.mailbox(character).calls]
        return [kwargs[kind][1] for kwargs in sent if kind in kwargs]

    def names_shown(self, character: ObjectDB) -> list[str]:
        """Who and what the last room list on ``character``'s page names, exits left out."""
        frame = self.frames(character, "room_state")[-1]
        return sorted(row["name"] for row in frame["characters"] + frame["objects"])

    def scene_news(self, character: ObjectDB) -> list[tuple[str, str]]:
        return [(f["action"], f["scene"]["name"]) for f in self.frames(character, "scene")]

    def commits(self) -> AbstractContextManager:
        return self.captureOnCommitCallbacks(execute=True)

    # -- the table ------------------------------------------------------------

    def sit_down(self, character: ObjectDB) -> None:
        told = self.telnet(character, "places join The Long Table")
        self.assertIn("You join The Long Table.", told)

    def seated(self) -> list[str]:
        """The characters seated at the table, by their own names."""
        return sorted(
            row.persona.character_sheet.character.key
            for row in PlacePresence.objects.filter(place=self.table)
        )

    # -- the automatic walk ---------------------------------------------------

    def set_off_for(self, character: ObjectDB, destination: ObjectDB) -> None:
        """Start a walk; its timers wait here until ``next_hop`` runs them."""
        hold = patch(
            "actions.definitions.movement.delay",
            side_effect=lambda _seconds, step, *args: self._waiting.append((step, args)),
        )
        hold.start()
        self.addCleanup(hold.stop)
        result = self.web(character, "travel_to", target=destination.pk)
        self.assertEqual(result.detail.message, "You set off.")

    def next_hop(self) -> None:
        step, args = self._waiting.pop(0)
        step(*args)


class WhoAndWhatIsGone(_TheTaproom):
    """Item 1: the list a page holds after somebody or something has left."""

    @tag("regression")
    def test_a_person_who_walks_out_is_off_every_page(self) -> None:
        """Regression for #5774. The list was sent with the leaver still in it."""
        self.open_page(self.hobb)
        self.open_page(self.ysmay)

        self.telnet(self.ysmay, "out")

        self.assertEqual(self.ysmay.location, self.yard)
        self.assertEqual(self.names_shown(self.hobb), ["Bram"])

    @tag("regression")
    def test_a_thing_picked_up_is_off_every_page(self) -> None:
        """Regression for #5774. A lamp somebody had taken stayed in the list of things."""
        lamp = evennia_create.create_object(
            "typeclasses.objects.Object", key="brass lamp", location=self.taproom
        )
        ItemInstanceFactory(template=ItemTemplateFactory(name="brass lamp"), game_object=lamp)
        self.open_page(self.hobb)

        told = self.telnet(self.ysmay, "get brass lamp")

        self.assertEqual(lamp.location, self.ysmay, told)
        self.assertNotIn("brass lamp", self.names_shown(self.hobb))

    @tag("regression")
    def test_a_companion_that_follows_is_off_every_page(self) -> None:
        """Regression for #5774. A hound that followed its owner out stayed in the list."""
        hound = evennia_create.create_object(
            "typeclasses.companions.CompanionObject", key="grey hound", location=self.taproom
        )
        CompanionFactory(owner=self.ysmay.character_sheet, name="grey hound", objectdb=hound)
        self.open_page(self.hobb)

        self.telnet(self.ysmay, "out")

        self.assertEqual(hound.location, self.yard)
        self.assertEqual(self.names_shown(self.hobb), ["Bram"])

    def test_a_hidden_person_who_stays_is_still_the_nameless_presence(self) -> None:
        """The list tells a viewer no more than before: somebody is here, never who."""
        veil = ConditionTemplateFactory(
            name="Veil",
            category=ConditionCategoryFactory(name="Veiled", conceals_from_perception=True),
        )
        apply_condition(self.bram, veil)
        self.open_page(self.hobb)

        self.telnet(self.ysmay, "out")

        self.assertEqual(self.names_shown(self.hobb), [])
        last = self.frames(self.hobb, "room_state")[-1]
        self.assertIs(last["has_unseen_presence"], True)
        self.assertNotIn("Bram", str(last))


class TheTable(_TheTaproom):
    """Items 2, 3 and 4: who sits at the table, and as whom."""

    def assertOffTheTable(self) -> None:  # noqa: N802 - unittest style
        self.assertEqual(self.seated(), ["Hobb"])

    def both_sit_down(self) -> None:
        self.sit_down(self.ysmay)
        self.sit_down(self.hobb)
        self.assertEqual(self.seated(), ["Hobb", "Ysmay"])

    @tag("regression")
    def test_a_typed_exit_leaves_the_table(self) -> None:
        """Regression for #5774. She kept her seat and was sent the table's talk in the Yard."""
        self.both_sit_down()
        self.telnet(self.ysmay, "out")
        self.assertOffTheTable()

        self.telnet(self.hobb, "tt She has gone, then.")

        line = Interaction.objects.get(content__contains="She has gone, then.")
        self.assertEqual(line.place, self.table)
        self.assertFalse(InteractionReceiver.objects.filter(interaction=line).exists())

    @tag("regression")
    def test_a_clicked_exit_leaves_the_table(self) -> None:
        """Regression for #5774."""
        self.both_sit_down()
        way_out = next(each for each in self.taproom.exits if each.key == "out")

        result = self.web(self.ysmay, "traverse_exit", target=way_out)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.ysmay.location, self.yard)
        self.assertOffTheTable()

    @tag("regression")
    def test_an_automatic_walk_leaves_the_table(self) -> None:
        """Regression for #5774."""
        self.both_sit_down()
        self.set_off_for(self.ysmay, self.lane)
        self.next_hop()
        self.assertEqual(self.ysmay.location, self.yard)
        self.assertOffTheTable()

    @tag("regression")
    def test_being_moved_leaves_the_table(self) -> None:
        """Regression for #5774. Staff, a sentence and a fight all move somebody this way."""
        self.both_sit_down()
        self.assertTrue(self.ysmay.move_to(self.yard, quiet=True, move_type="teleport"))
        self.assertOffTheTable()

    @tag("regression")
    def test_a_seat_left_behind_before_the_fix_goes_with_the_next_step(self) -> None:
        """Regression for #5774. A seat kept in a room she left long ago is given up too."""
        self.both_sit_down()
        self.ysmay.location = self.yard  # as the bug left her: seated here, standing there
        self.telnet(self.ysmay, "lane")
        self.assertOffTheTable()

    @tag("regression")
    def test_the_seat_is_the_character_the_tab_plays(self) -> None:
        """Regression for #5774. The table seated the oldest character of the account."""
        wren = self.wren
        self.assertTrue(wren.move_to(self.taproom, quiet=True))
        self.assertTrue(self.ysmay.move_to(self.yard, quiet=True))

        joined = self.at_the_table(wren, "join")

        self.assertEqual(joined.status_code, 200, joined.content)
        self.assertEqual(self.seated(), ["Wren"])
        shown = self.api(self.account_of(wren)).get(
            f"/api/places/?room={self.taproom_pk}", headers={"X-Character-ID": str(self.ysmay_pk)}
        )
        self.assertIs(shown.json()["results"][0]["viewer_is_present"], False)

        self.assertEqual(self.at_the_table(wren, "leave").status_code, 204)
        self.assertEqual(self.seated(), [])

    def at_the_table(self, character: ObjectDB, verb: str) -> Response:
        """What the place bar sends from the tab that plays ``character``."""
        return self.api(self.account_of(character)).post(
            f"/api/places/{self.table_pk}/{verb}/",
            headers={"X-Character-ID": str(character.pk)},
        )

    @tag("regression")
    def test_a_masked_player_at_the_table_can_speak_there(self) -> None:
        """Regression for #5774. ``tt`` looked for the seat under the character's own face."""
        create_mask(self.ysmay.character_sheet, name="The Heron")
        self.sit_down(self.ysmay)
        self.sit_down(self.hobb)

        told = self.telnet(self.ysmay, "tt lifts a cup.")

        self.assertNotIn(NOT_AT_A_PLACE, told)
        line = Interaction.objects.get(content__contains="lifts a cup.")
        self.assertEqual((line.persona.name, line.place), ("The Heron", self.table))

    def test_a_mask_put_on_at_the_table_keeps_the_seat(self) -> None:
        """The seat moves with the face, so ``tt`` finds it before and after the change."""
        self.both_sit_down()
        create_mask(self.ysmay.character_sheet, name="The Heron")

        told = self.telnet(self.ysmay, "tt lifts a cup.")

        self.assertNotIn(NOT_AT_A_PLACE, told)
        self.assertEqual(self.seated(), ["Hobb", "Ysmay"])
        set_active_persona(self.ysmay.character_sheet, self.ysmay.character_sheet.primary_persona)
        self.assertNotIn(NOT_AT_A_PLACE, self.telnet(self.ysmay, "tt sets it down."))

    @tag("regression")
    def test_a_room_changed_without_a_walk_gives_up_the_seat_and_tells_both_rooms(self) -> None:
        """Regression for #5774. Waking elsewhere told no page and kept the seat."""
        self.both_sit_down()
        self.bram.location = self.yard
        self.open_page(self.hobb)
        self.open_page(self.bram)
        self.open_page(self.ysmay)
        with patch("world.dreams.services.end_dreamwalk", return_value=self.yard):
            sleeping = ConditionTemplateFactory(name=SLEEPING_CONDITION_NAME)
            apply_condition(self.ysmay, sleeping)
            woke = self.web(self.ysmay, "wake")

        self.assertIn("The dream has carried you elsewhere.", woke.detail.message)
        self.assertOffTheTable()
        self.assertEqual(self.names_shown(self.hobb), [])
        self.assertEqual(self.names_shown(self.bram), ["Ysmay"])
        self.assertEqual(self.frames(self.ysmay, "room_state")[-1]["room"]["name"], "The Yard")

    @tag("regression")
    def test_going_deeper_into_a_dream_and_back_tells_both_rooms(self) -> None:
        """Regression for #5774. Moving within a dream told no page and kept the seat."""
        self.both_sit_down()
        surface, deep = self.make_room("The Pale Taproom"), self.make_room("The Deep")
        DreamReflection.objects.create(
            waking_room=self.taproom.room_profile,
            dream_room=surface.room_profile,
            descent_target=deep.room_profile,
        )
        apply_condition(self.ysmay, ConditionTemplateFactory(name=SLEEPING_CONDITION_NAME))
        grant_dreamside_opening(self.ysmay)
        self.bram.location = deep
        self.wren.location = surface
        for character in (self.hobb, self.bram, self.wren):
            self.open_page(character)

        down = self.web(self.ysmay, "descend")

        self.assertEqual(down.detail.message, "You sink deeper into the dream...")
        self.assertOffTheTable()
        self.assertEqual(self.names_shown(self.hobb), [])
        self.assertEqual(self.names_shown(self.bram), ["Ysmay"])

        up = self.web(self.ysmay, "ascend")

        self.assertEqual(up.detail.message, "You rise back toward the surface of the dream...")
        self.assertEqual(self.names_shown(self.bram), [])
        self.assertEqual(self.names_shown(self.wren), ["Ysmay"])

    @tag("regression")
    def test_logging_out_keeps_the_seat_and_hears_nothing(self) -> None:
        """Regression for #5774. She comes back to the same room, so the table still has her.
        What is said there while she is away is not hers to read."""
        self.both_sit_down()
        page = self.open_page(self.ysmay)
        page.close_tab()
        self.ysmay.at_post_unpuppet(account=self.account_of(self.ysmay))
        self.assertIsNone(self.ysmay.location)
        self.assertEqual(self.seated(), ["Hobb", "Ysmay"])
        self.telnet(self.hobb, "tt While she is out.")

        self.ysmay.at_pre_puppet(self.account_of(self.ysmay))

        self.assertEqual(self.ysmay.location, self.taproom)
        self.assertEqual(self.seated(), ["Hobb", "Ysmay"])
        self.telnet(self.hobb, "tt Now that she is back.")
        hers = self.api(self.account_of(self.ysmay)).get("/api/interactions/")
        self.assertEqual(
            [row["content"] for row in hers.json()["results"]], ["Now that she is back."]
        )


class TheVow(_TheTaproom):
    """Item 2's second half: a vow that needs company follows its people through an exit."""

    def setUp(self) -> None:
        super().setUp()
        covenant = CovenantFactory(name="The Lantern Oath", covenant_type=CovenantType.DURANCE)
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        for character in (self.ysmay, self.hobb):
            CharacterCovenantRoleFactory(
                covenant=covenant, covenant_role=role, character_sheet=character.character_sheet
            )
        ensure_scene_for_location(self.taproom)

    def lit(self, character: ObjectDB) -> bool:
        return CharacterCovenantRole.objects.get(character_sheet=character.character_sheet).engaged

    @tag("regression")
    def test_a_vow_dims_and_lights_as_its_people_walk(self) -> None:
        """Regression for #5774. Only ``home`` and portals told a vow that company had gone."""
        self.assertEqual((self.lit(self.ysmay), self.lit(self.hobb)), (True, True))
        self.watch(self.hobb)

        told = self.telnet(self.ysmay, "out")

        self.assertEqual((self.lit(self.ysmay), self.lit(self.hobb)), (False, False))
        self.assertIn("Your vow dims", told)
        self.assertTold(self.hobb, "Your vow dims")

        self.telnet(self.ysmay, "in")
        self.assertEqual((self.lit(self.ysmay), self.lit(self.hobb)), (True, True))


class ThePageAndItsScene(_TheTaproom):
    """Items 5 and 6: whose page is told of a scene, and what its end takes along."""

    @tag("regression")
    def test_a_scene_is_told_to_the_character_there_and_not_to_the_players_other_one(
        self,
    ) -> None:
        """Regression for #5774. Wren's page changed to the scene Ysmay was in."""
        for character in (self.ysmay, self.hobb, self.wren):
            self.open_page(character)

        with self.commits():
            self.telnet(self.ysmay, "scene start The Wake")
        with self.commits():
            self.telnet(self.ysmay, "scene finish")

        news = [(SceneAction.START, "The Wake"), (SceneAction.END, "The Wake")]
        self.assertEqual(self.scene_news(self.ysmay), news)
        self.assertEqual(self.scene_news(self.hobb), news)
        self.assertEqual(self.scene_news(self.wren), [])

    def test_an_npc_a_gm_plays_here_is_told(self) -> None:
        guard = self.make_player("The Guard", room=self.taproom)
        self.open_page(guard)
        with self.commits():
            ensure_scene_for_location(self.taproom, name="The Wake")
        self.assertEqual(self.scene_news(guard), [(SceneAction.START, "The Wake")])

    def test_a_gm_who_watches_from_elsewhere_is_told(self) -> None:
        """The scene's GM plays an NPC in the room and watches from a GM character's tab."""
        guard = self.make_player("The Guard", room=self.taproom)
        gm = self.account_of(guard)
        watcher = GMCharacterFactory(db_key="Warden", location=self.lane)
        self.open_page(guard)
        self.open_page(watcher, account=gm)
        scene = SceneFactory(room=self.taproom, name="The Wake", is_active=True)
        SceneParticipationFactory(scene=scene, account=gm, is_gm=True)

        with self.commits():
            self.assertTrue(self.web(guard, "finish_scene").detail.success)

        self.assertEqual(self.scene_news(guard), [(SceneAction.END, "The Wake")])
        self.assertEqual(self.scene_news(watcher), [(SceneAction.END, "The Wake")])

    def the_ball(self) -> Scene:
        """An event that has started in the Taproom, and its scene."""
        event = EventFactory(
            name="The Ball", location=self.taproom.room_profile, status=EventStatus.SCHEDULED
        )
        with self.commits():
            start_event(event)
        return Scene.objects.get(event=event)

    def make_staff(self, name: str) -> ObjectDB:
        character = self.make_player(name, room=self.lane)
        account = self.account_of(character)
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        return character

    def end_the_ball(self, scene: Scene) -> None:
        with self.commits():
            done = self.api(self.account_of(self.make_staff("Marrow"))).post(
                f"/api/events/{scene.event_id}/complete/"
            )
        self.assertEqual(done.status_code, 200, done.content)

    @tag("regression")
    def test_an_event_that_ends_tells_its_guests_pages(self) -> None:
        """Regression for #5774. The guests' pages kept the scene of an event that was over."""
        scene = self.the_ball()
        self.open_page(self.hobb)
        self.end_the_ball(scene)
        self.assertEqual(self.scene_news(self.hobb), [(SceneAction.END, "The Ball")])

    @tag("regression")
    def test_an_event_that_ends_takes_its_clocks_feelings_and_obstacles_with_it(self) -> None:
        """Regression for #5774. End Scene did this, and completing an event did not."""
        scene = self.the_ball()
        clock = SceneClockFactory(scene=scene)
        MoodOptionFactory(name="Merry")
        self.assertIn("You feel merry.", self.telnet(self.hobb, "feel Merry"))
        floor, gallery = (
            PositionFactory(room=self.taproom, name=name) for name in ("floor", "gallery")
        )
        connect_positions(floor, gallery)
        create_conjured_obstacle(
            floor, gallery, caster_sheet=self.hobb.character_sheet, integrity=5
        )
        self.assertTrue(edge_blocks_crossing(edge_between(floor, gallery)))

        self.end_the_ball(scene)

        clock.refresh_from_db()
        self.assertEqual(clock.closed_reason, SceneClockClosedReason.SCENE_ENDED)
        self.assertEqual(mood_words(self.hobb.character_sheet), [])
        self.assertFalse(edge_blocks_crossing(edge_between(floor, gallery)))

    def test_what_is_said_after_the_end_joins_no_scene(self) -> None:
        """A say or a whisper names no scene, so it is said in the room and joins none."""
        self.end_the_ball(self.the_ball())

        self.telnet(self.hobb, "say Good night.")
        self.telnet(self.hobb, "whisper Bram=Walk with me.")
        later = Interaction.objects.filter(
            mode__in=[InteractionMode.SAY, InteractionMode.WHISPER]
        ).values_list("content", "scene_id")
        self.assertEqual(set(later), {("Good night.", None), ("Walk with me.", None)})

    @tag("regression")
    def test_editing_a_finished_scene_puts_no_page_back_into_it(self) -> None:
        """Regression for #5774. The room was sent the finished scene as its scene."""
        scene = self.the_ball()
        self.end_the_ball(scene)
        self.open_page(self.hobb)
        staff = self.api(self.account_of(self.make_staff("Orla")))
        edited = staff.patch(f"/api/scenes/{scene.pk}/", {"name": "The Old Ball"}, format="json")
        self.assertEqual(edited.status_code, 200, edited.content)
        self.assertEqual(self.scene_news(self.hobb), [])

    def test_the_last_person_out_ends_the_scene_and_keeps_no_page_in_it(self) -> None:
        for character in (self.hobb, self.bram):
            character.location = self.lane
        self.open_page(self.ysmay)
        with self.commits():
            self.telnet(self.ysmay, "scene start The Wake")
        with self.commits():
            self.telnet(self.ysmay, "out")
        self.assertFalse(Scene.objects.get(name="The Wake").is_active)
        self.assertIsNone(self.frames(self.ysmay, "room_state")[-1]["scene"])


class LinesFromElsewhere(_TheTaproom):
    """Item 7: what a new scene gathers from before it began."""

    @tag("regression")
    def test_a_new_scene_gathers_only_the_lines_of_its_own_room(self) -> None:
        """Regression for #5774. Lines from every room joined, and strangers were asked."""
        self.sit_down(self.ysmay)
        self.telnet(self.ysmay, "say Here, in the Taproom.")
        self.telnet(self.ysmay, "tt At the table.")
        self.telnet(self.hobb, "say I was here too.")
        self.telnet(self.wren, "say Far off, in the Lane.")
        self.telnet(self.hobb, "out")
        self.telnet(self.hobb, "say Now in the Yard.")

        told = self.telnet(self.ysmay, "scene start The Wake")

        scene = Scene.objects.get(name="The Wake")
        gathered = scene.interactions.values_list("content", flat=True)
        self.assertEqual(set(gathered), {"Here, in the Taproom.", "At the table."})
        self.assertIn("A scene begins.", told)
        # Hobb spoke here and left, so he alone is asked, and only for the line he said here.
        asked = PrecaptureConsentRequest.objects.get(scene=scene)
        self.assertEqual(asked.account, self.account_of(self.hobb))
        self.telnet(self.hobb, "accept precapture")
        gathered = scene.interactions.values_list("content", flat=True)
        self.assertEqual(
            set(gathered), {"Here, in the Taproom.", "At the table.", "I was here too."}
        )

    @tag("regression")
    def test_a_new_scene_gathers_no_whisper(self) -> None:
        """Regression for #5774. A whisper records no room, and a new scene took it in."""
        self.telnet(self.ysmay, "say Here, in the Taproom.")
        self.telnet(self.ysmay, "whisper Hobb=Meet me later.")
        whisper = Interaction.objects.get(content="Meet me later.")
        self.assertEqual(whisper.mode, InteractionMode.WHISPER)

        self.telnet(self.ysmay, "scene start The Wake")

        scene = Scene.objects.get(name="The Wake")
        gathered = scene.interactions.values_list("content", flat=True)
        self.assertEqual(list(gathered), ["Here, in the Taproom."])


class TheAutomaticWalk(_TheTaproom):
    """Item 8: Ysmay sets off from the Taproom for the Lane, by way of the Yard."""

    ROUTE_STOPS = "Your route stops here."

    def test_a_walk_nobody_disturbs_arrives(self) -> None:
        self.watch(self.ysmay)
        self.set_off_for(self.ysmay, self.lane)
        self.next_hop()
        self.next_hop()
        self.assertEqual(self.ysmay.location, self.lane)
        self.assertTold(self.ysmay, "You arrive.")
        self.assertEqual(self._waiting, [])

    @tag("regression")
    def test_turning_off_ends_the_walk(self) -> None:
        """Regression for #5774. She was pulled back onto the route."""
        self.set_off_for(self.ysmay, self.lane)
        self.next_hop()
        self.telnet(self.ysmay, "in")

        self.next_hop()

        self.assertEqual(self.ysmay.location, self.taproom)
        self.assertTold(self.ysmay, self.ROUTE_STOPS)
        self.assertEqual(self._waiting, [])
        self.assertIn("You aren't traveling anywhere.", self.telnet(self.ysmay, "travel stop"))

    @tag("regression")
    def test_logging_out_ends_the_walk(self) -> None:
        """Regression for #5774. The walk put a character back with nobody playing it."""
        page = self.open_page(self.ysmay)
        self.set_off_for(self.ysmay, self.lane)
        page.close_tab()
        self.ysmay.at_post_unpuppet(account=self.account_of(self.ysmay))
        self.assertIsNone(self.ysmay.location)

        self.next_hop()

        self.assertIsNone(self.ysmay.location)
        self.assertEqual(self._waiting, [])

    @tag("regression")
    def test_a_walk_does_not_outlive_a_quick_return(self) -> None:
        """Regression for #5774. Logging out and back in at once left the walk running."""
        page = self.open_page(self.ysmay)
        self.set_off_for(self.ysmay, self.lane)
        page.close_tab()
        self.ysmay.at_post_unpuppet(account=self.account_of(self.ysmay))
        self.ysmay.location = self.taproom

        self.next_hop()

        self.assertEqual(self.ysmay.location, self.taproom)
        self.assertEqual(self._waiting, [])


class ASpellOnEverybody(_TheTaproom):
    """Item 9: who a spell on a group reaches. Ysmay casts; nobody has posed."""

    ANIMA = 20

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.blessing = ConditionTemplateFactory(name="Blessed")
        for character in (self.ysmay, self.hobb, self.bram):
            CharacterVitals.objects.create(
                character_sheet=character.character_sheet,
                health=50,
                max_health=50,
                base_max_health=50,
            )
        CharacterAnimaFactory(
            character=self.ysmay.character_sheet, current=self.ANIMA, maximum=self.ANIMA
        )
        self.scene = ensure_scene_for_location(self.taproom)

    def blessing_on(self, target_type: str) -> Technique:
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
            target_type=target_type,
            anima_cost=5,
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=self.blessing,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=0,
        )
        CharacterTechniqueFactory(character=self.ysmay.character_sheet, technique=technique)
        return technique

    def cast(self, technique: Technique, picked: list[int] | None = None) -> Response:
        sent: dict[str, Any] = {
            "scene": self.scene.pk,
            "initiator_persona": face_of(self.ysmay).pk,
            "technique_id": technique.pk,
        }
        if picked is not None:
            sent["target_persona_ids"] = picked
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            return self.api(self.account_of(self.ysmay)).post(CAST, sent, format="json")

    def offered(self) -> dict[str, int]:
        """The picker's list, as Ysmay's page reads it: a name and a persona id."""
        people = self.api(self.account_of(self.ysmay)).get(
            f"/api/actions/characters/{self.ysmay_pk}/people-here/"
        )
        return {row["name"]: row["persona_id"] for row in people.json()}

    def blessed(self) -> list[str]:
        everyone = (self.ysmay, self.hobb, self.bram, self.wren)
        return [each.key for each in everyone if has_condition(each, self.blessing)]

    @tag("regression")
    def test_a_spell_that_harms_a_whole_room_is_refused_outside_a_fight(self) -> None:
        """Regression for #5774. It struck everybody in the room with no fight begun."""
        curse = ConditionTemplateFactory(name="Cursed")
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
            target_type=ActionTargetType.AREA,
            anima_cost=5,
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=curse,
            target_kind=ConditionTargetKind.ENEMY,
            minimum_success_level=0,
        )
        CharacterTechniqueFactory(character=self.ysmay.character_sheet, technique=technique)

        cast = self.cast(technique)

        self.assertEqual(cast.status_code, 400, cast.content)
        self.assertEqual(cast.json()["detail"], [HARMS_A_WHOLE_ROOM])
        self.assertIn(HARMS_A_WHOLE_ROOM, self.telnet(self.ysmay, f"cast {technique.name}"))
        self.assertFalse(has_condition(self.hobb, curse))
        self.assertEqual(self.anima_left(), self.ANIMA)

    def cast_at_one(self, technique: Technique, persona_id: int) -> Response:
        sent = {
            "scene": self.scene.pk,
            "initiator_persona": face_of(self.ysmay).pk,
            "technique_id": technique.pk,
            "target_persona": persona_id,
        }
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            return self.api(self.account_of(self.ysmay)).post(CAST, sent, format="json")

    @tag("regression")
    def test_a_spell_at_one_person_who_has_left_is_refused(self) -> None:
        """Regression for #5774. A person who had posed and left was still reached."""
        technique = self.blessing_on(ActionTargetType.SINGLE)
        bram = self.offered()["Bram"]
        self.telnet(self.bram, "pose bows.")
        self.telnet(self.bram, "out")

        typed = self.telnet(self.ysmay, f"cast {technique.name} at Bram")
        cast = self.cast_at_one(technique, bram)

        self.assertIn(CANNOT_SEE_THEM_MESSAGE, typed)
        self.assertEqual(cast.status_code, 400, cast.content)
        self.assertIn(CANNOT_SEE_THEM_MESSAGE, str(cast.json()))
        entered = self.web(
            self.ysmay, "entrance", technique_id=technique.pk, target_persona_id=bram
        )
        self.assertEqual(entered.detail.message, CANNOT_SEE_THEM_MESSAGE)
        self.assertEqual((self.blessed(), self.anima_left()), ([], self.ANIMA))

    def anima_left(self) -> int:
        return CharacterAnima.objects.get(character=self.ysmay.character_sheet).current

    @tag("regression")
    def test_a_picked_person_who_has_not_posed_is_reached(self) -> None:
        """Regression for #5774. The anima was paid and the person was dropped."""
        self.assertEqual(sorted(self.offered()), ["Bram", "Hobb", "Ysmay"])

        cast = self.cast(
            self.blessing_on(ActionTargetType.FILTERED_GROUP), [self.offered()["Hobb"]]
        )

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Hobb"])

    @tag("regression")
    def test_a_caster_who_picks_herself_is_reached(self) -> None:
        """Regression for #5774. The picker offers the caster, and the spell passed her by."""
        offered = self.offered()
        technique = self.blessing_on(ActionTargetType.FILTERED_GROUP)
        self.assertEqual(self.cast(technique, [offered["Ysmay"], offered["Bram"]]).status_code, 201)
        self.assertEqual(self.blessed(), ["Ysmay", "Bram"])

    @tag("regression")
    def test_a_spell_on_the_room_reaches_who_is_in_it_now(self) -> None:
        """Regression for #5774. It reached who had posed: gone people, and not quiet ones."""
        self.telnet(self.bram, "pose bows.")
        self.telnet(self.bram, "out")

        cast = self.cast(self.blessing_on(ActionTargetType.AREA))

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Hobb"])

    @tag("regression")
    def test_a_picked_person_who_has_left_is_refused_before_the_anima_is_paid(self) -> None:
        """Regression for #5774. The cast went ahead and the anima was spent."""
        picked = self.offered()
        self.telnet(self.bram, "pose bows.")
        self.telnet(self.bram, "out")

        cast = self.cast(
            self.blessing_on(ActionTargetType.FILTERED_GROUP), [picked["Hobb"], picked["Bram"]]
        )

        self.assertEqual(cast.status_code, 400, cast.content)
        self.assertIn(CANNOT_SEE_THEM_MESSAGE, str(cast.json()))
        self.assertEqual((self.blessed(), self.anima_left()), ([], self.ANIMA))

    @tag("regression")
    def test_a_hidden_person_is_neither_offered_nor_reached(self) -> None:
        """Regression for #5774. Somebody who posed and then hid was still reached."""
        self.telnet(self.bram, "pose bows.")
        veil = ConditionTemplateFactory(
            name="Veil",
            category=ConditionCategoryFactory(name="Veiled", conceals_from_perception=True),
        )
        apply_condition(self.bram, veil)

        self.assertEqual(sorted(self.offered()), ["Hobb", "Ysmay"])
        cast = self.cast(self.blessing_on(ActionTargetType.AREA))

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Hobb"])
        self.assertNotIn("Bram", cast.content.decode())

    @tag("regression")
    def test_a_masked_person_is_reached_and_stays_masked(self) -> None:
        """Regression for #5774. A mask put on after the last pose was not reached."""
        create_mask(self.bram.character_sheet, name="The Heron")
        offered = self.offered()
        self.assertEqual(sorted(offered), ["Hobb", "The Heron", "Ysmay"])

        cast = self.cast(self.blessing_on(ActionTargetType.FILTERED_GROUP), [offered["The Heron"]])

        self.assertEqual(cast.status_code, 201, cast.content)
        self.assertEqual(self.blessed(), ["Bram"])
        self.assertNotIn("Bram", cast.content.decode())
        # The mask comes off: the old face is no longer somebody she can pick.
        set_active_persona(self.bram.character_sheet, self.bram.character_sheet.primary_persona)
        again = self.cast(self.blessing_on(ActionTargetType.FILTERED_GROUP), [offered["The Heron"]])
        self.assertEqual(again.status_code, 400)
        self.assertNotIn("Bram", again.content.decode())
