"""Journeys for who is in the room (#5774): the page, the table, the scene and the walk.

Ysmay, Hobb and Bram are in the Taproom, which has one table and opens onto the Yard; the
Lane lies beyond the Yard. Wren is Ysmay's player's other character and stands in the Lane.
Each test changes one thing. The expected results come from the issue: a page shows who and
what is there now, leaving a room by any way takes the character off their place, a page's
scene and table belong to the character that page plays, a new scene gathers only lines written
in its own room, and a walk ends when the character is no longer on its route.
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

from core.wire_options import TextFrameOption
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
from world.companions.factories import CompanionFactory
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import apply_condition
from world.currency.services import get_or_create_purse
from world.dreams.models import DreamReflection
from world.events.constants import EventStatus
from world.events.factories import EventFactory
from world.events.services import start_event
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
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
from world.tavern_games.factories import TavernGameFactory
from world.tavern_games.models import GameSession, TavernGame
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.factories import grant_dreamside_opening

if TYPE_CHECKING:
    from rest_framework.response import Response

#: Existing refusals, quoted from the services that already say them.
NOT_AT_A_PLACE = "You are not at a place. Join one first."


def grant_purse(character: ObjectDB, coppers: int) -> None:
    purse = get_or_create_purse(character.character_sheet)
    purse.balance = coppers
    purse.save(update_fields=["balance"])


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
    def test_a_seat_left_behind_hears_and_says_nothing_before_the_next_step(self) -> None:
        """Regression for a seat kept in another room: what was said at a table in the Yard went
        to the table in the Taproom, until the speaker walked somewhere. Ysmay's seat is one
        that a summons left behind before moves gave seats up."""
        PlacePresence.objects.create(place_id=self.table_pk, persona=face_of(self.ysmay))
        self.telnet(self.hobb, "places join The Long Table")
        ysmay, bram = self.ysmay, self.bram
        ysmay.location = self.yard
        bram.location = self.yard
        bench = PlaceFactory(room=self.yard.room_profile, name="The Bench")
        self.watch(self.hobb, bram)

        self.assertIn(NOT_AT_A_PLACE, self.telnet(ysmay, "tt whispers of the heist."))
        web = self.web(ysmay, "pose", text="counts the coins.", place=self.table_pk).detail
        self.assertFalse(web.success)
        self.assertEqual(web.message, "You are not at that place.")

        for character in (ysmay, bram):
            self.telnet(character, "places join The Bench")
        self.telnet(ysmay, "tt names the hour.")
        said = Interaction.objects.get(content="names the hour.")
        self.assertEqual(said.place_id, bench.pk)
        self.assertShownRow(bram, "names the hour.")
        for words in ("whispers of the heist.", "counts the coins.", "names the hour."):
            self.assertNotShownRow(self.hobb, words)
        self.assertIn("You leave The Bench.", self.telnet(ysmay, "places leave"))

    @tag("regression")
    def test_a_seat_taken_before_the_mask_is_still_hers(self) -> None:
        """Regression for a seat that kept the face it was taken under: the room showed Ysmay
        seated, but she could not speak at the table or leave it. The seat is one from before
        a change of face carried it, so the rows are written the way that version left them."""
        self.telnet(self.hobb, "places join The Long Table")
        ysmay = self.ysmay
        sheet = ysmay.character_sheet
        real_face = face_of(ysmay)
        set_active_persona(sheet, create_mask(sheet, name="The Heron"))
        PlacePresence.objects.filter(persona__character_sheet=sheet).delete()
        PlacePresence.objects.create(place_id=self.table_pk, persona=real_face)
        self.watch(self.hobb)

        self.telnet(ysmay, "tt lays down a feather.")
        self.assertShownRow(self.hobb, "lays down a feather.")
        said = self.web(ysmay, "pose", text="bows.", place=self.table_pk).detail
        self.assertTrue(said.success, said.message)

        self.telnet(ysmay, "places join The Long Table")
        self.telnet(ysmay, "places leave")
        self.assertFalse(PlacePresence.objects.filter(persona__character_sheet=sheet).exists())
        self.telnet(self.hobb, "tt sighs once.")
        self.assertNotShownRow(ysmay, "sighs once.")

    def seat_under_the_old_face(self) -> Persona:
        """Ysmay wears a mask at a table she sat down at before, under her own face.

        The rows are written by hand, the way they were left before a change of face carried
        the seat.
        """
        ysmay = self.ysmay
        sheet = ysmay.character_sheet
        real_face = face_of(ysmay)
        set_active_persona(sheet, create_mask(sheet, name="The Heron"))
        PlacePresence.objects.create(place_id=self.table_pk, persona=real_face)
        return real_face

    @tag("regression")
    def test_a_seat_from_before_the_mask_is_left_from_the_place_menu(self) -> None:
        """Regression for a place menu that read the worn face only: it offered Ysmay a join
        at the table she sat at, and refused her the leave."""
        self.seat_under_the_old_face()

        left = self.web(
            self.ysmay, "leave_place", menu_target={"kind": "places", "target_id": self.table_pk}
        ).detail

        self.assertTrue(left.success, left.message)
        self.assertEqual(self.seated(), [])

    @tag("regression")
    def test_a_tablemate_whose_seat_has_an_old_face_can_be_tagged(self) -> None:
        """Regression for a line to a table that was refused because the person it named sat
        there under a face they no longer wore."""
        self.telnet(self.hobb, "places join The Long Table")
        self.seat_under_the_old_face()
        self.watch(self.ysmay)

        said = self.web(
            self.hobb, "pose", text="nods to the heron.", place=self.table_pk, targets=[self.ysmay]
        ).detail

        self.assertTrue(said.success, said.message)
        self.assertShownRow(self.ysmay, "nods to the heron.")

    @tag("regression")
    def test_the_place_bar_shows_a_seat_from_before_the_mask_as_hers(self) -> None:
        """Regression for a place bar that read the worn face only, so the page showed no
        table and no game for a player the room showed seated."""
        self.seat_under_the_old_face()

        shown = self.api(self.account_of(self.ysmay)).get(
            f"/api/places/?room={self.taproom_pk}", headers={"X-Character-ID": str(self.ysmay_pk)}
        )

        self.assertIs(shown.json()["results"][0]["viewer_is_present"], True)

    @tag("regression")
    def test_of_two_old_seats_the_one_she_sat_at_last_is_hers(self) -> None:
        """Regression for two seats left in one room, one under each face: table talk went
        to the first table, not to the one she sat down at after putting on the mask. The
        first table still counted her, heard for her and let her be named there, and leaving
        the second put her back at the first."""
        corner = PlaceFactory(room=self.taproom.room_profile, name="The Corner")
        self.seat_under_the_old_face()
        PlacePresence.objects.create(place_id=corner.pk, persona=face_of(self.ysmay))
        self.open_page(self.hobb)
        self.open_page(self.ysmay)
        self.telnet(self.hobb, "places join The Corner")
        rows = self.frames(self.hobb, "room_state")[-1]["characters"]
        self.assertEqual(
            [row["place_id"] for row in rows if "Heron" in row["name"]], [corner.pk], rows
        )
        self.watch(self.hobb)

        self.telnet(self.ysmay, "tt turns a card.")

        self.assertEqual(Interaction.objects.get(content="turns a card.").place_id, corner.pk)
        self.assertShownRow(self.hobb, "turns a card.")
        posed = self.web(self.ysmay, "pose", text="waits.", place=corner.pk).detail
        self.assertTrue(posed.success, posed.message)

        self.telnet(self.bram, "places join The Long Table")
        self.watch(self.ysmay)
        self.telnet(self.bram, "tt hums a tune.")
        self.assertNotShownRow(self.ysmay, "hums a tune.")
        # She gets no row of a pose at the first table, so her page keeps the room's line.
        with self.commits():
            sung = self.web(self.bram, "pose", text="sings the chorus.", place=self.table_pk).detail
        self.assertTrue(sung.success, sung.message)
        self.assertNotShownRow(self.ysmay, "sings the chorus.")
        (line,) = [
            args[0]
            for args, _kwargs in self.mailbox(self.ysmay).calls
            if args and "sings the chorus." in str(args[0])
        ]
        self.assertNotIn(TextFrameOption.INTERACTION_ECHO.value, str(line))
        named = self.web(
            self.bram, "pose", text="calls over.", place=self.table_pk, targets=[self.ysmay]
        ).detail
        self.assertFalse(named.success)
        listed = self.api(self.account_of(self.bram)).get(
            f"/api/places/?room={self.taproom_pk}", headers={"X-Character-ID": str(self.bram_pk)}
        )
        self.assertEqual(
            {row["name"]: row["presence_count"] for row in listed.json()["results"]},
            {"The Corner": 2, "The Long Table": 1},
        )

        self.assertIn("You leave The Corner.", self.telnet(self.ysmay, "places leave"))
        self.assertIn(NOT_AT_A_PLACE, self.telnet(self.ysmay, "tt slips away."))
        self.assertEqual(self.seated(), ["Bram"])

    # -- a game at the table --------------------------------------------------

    def set_out_dice(self) -> TavernGame:
        profile = self.taproom.room_profile
        profile.is_social_hub = True
        profile.save()
        for character in (self.ysmay, self.hobb):
            grant_purse(character, 100)
        return TavernGameFactory(name="Bones")

    @tag("regression")
    def test_a_game_opens_from_a_seat_taken_before_the_mask(self) -> None:
        """Regression for a game that refused a seat taken under another face."""
        self.set_out_dice()
        self.seat_under_the_old_face()

        opened = self.telnet(self.ysmay, "wager open Bones=10")

        self.assertIn("You open a game of Bones at The Long Table", opened)
        self.telnet(self.hobb, "places join The Long Table")
        self.assertIn("join the game", self.telnet(self.hobb, "wager join"))

    @tag("regression")
    def test_a_game_is_not_opened_or_joined_from_the_older_of_two_seats(self) -> None:
        """Regression for a game that took any seat in the room: with two old seats it opened
        and joined at the table Ysmay had left for another, where her talk no longer went."""
        game = self.set_out_dice()
        corner = PlaceFactory(room=self.taproom.room_profile, name="The Corner")
        self.seat_under_the_old_face()
        PlacePresence.objects.create(place_id=corner.pk, persona=face_of(self.ysmay))
        ysmay = self.ysmay
        client = self.api(self.account_of(ysmay))
        headers = {"X-Character-ID": str(ysmay.pk)}

        opened = client.post(
            "/api/tavern-games/sessions/open/",
            {"place": self.table_pk, "game": game.pk, "ante": 10},
            format="json",
            headers=headers,
        )
        self.assertEqual(opened.status_code, 400, opened.content)
        self.assertEqual(GameSession.objects.count(), 0)

        self.telnet(self.hobb, "places join The Long Table")
        self.telnet(self.hobb, "wager open Bones=10")
        older = GameSession.objects.get()
        joined = client.post(f"/api/tavern-games/sessions/{older.pk}/join/", headers=headers)

        self.assertEqual(joined.status_code, 400, joined.content)
        self.assertEqual(older.seats.count(), 1)

    def test_a_game_reads_the_seat_in_the_room_she_stands_in(self) -> None:
        """A seat left behind in another room opens no game there, and one here does."""
        game = self.set_out_dice()
        PlacePresence.objects.create(place_id=self.table_pk, persona=face_of(self.ysmay))
        ysmay = self.ysmay
        ysmay.location = self.yard
        profile = self.yard.room_profile
        profile.is_social_hub = True
        profile.save()

        self.assertNotIn("You open a game", self.telnet(ysmay, "wager open Bones=10"))
        web = self.api(self.account_of(ysmay)).post(
            "/api/tavern-games/sessions/open/",
            {"place": self.table_pk, "game": game.pk, "ante": 10},
            format="json",
            headers={"X-Character-ID": str(ysmay.pk)},
        )
        self.assertEqual(web.status_code, 400, web.content)
        self.assertEqual(GameSession.objects.count(), 0)

        PlaceFactory(room=profile, name="The Bench")
        self.telnet(ysmay, "places join The Bench")
        self.assertIn(
            "You open a game of Bones at The Bench", self.telnet(ysmay, "wager open Bones=10")
        )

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
