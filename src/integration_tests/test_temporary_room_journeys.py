"""Journeys: a run of play in a temporary room (#696, #2450).

Ysmay's errand opens a door off the inn hallway. She and Hobb, who is on the errand with
her, walk through it; Wren, who is not, cannot. The room is a dead end, and when the errand
is over everyone in it stands in the hallway again and the door is gone.
"""

from __future__ import annotations

from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.gm.factories import GMProfileFactory
from world.instances.factories import InstancedRoomFactory
from world.instances.models import InstancedRoom
from world.instances.services import complete_instanced_room, spawn_instanced_room
from world.missions.factories import MissionInstanceFactory, MissionParticipantFactory
from world.scenes.factories import SceneFactory

DOOR = "Darkened Interior"


class AnErrandBehindADoor(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        hallway = cls.make_room("Inn Hallway")
        ward = AreaFactory(name="Harbor Ward")
        RoomProfileFactory(objectdb=hallway, area=ward)
        cls.ward_id = ward.pk
        cls.object_ids = [
            hallway.pk,
            *(cls.make_player(name, room=hallway).pk for name in ("Ysmay", "Hobb", "Wren")),
        ]
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.ward = Area.objects.get(pk=self.ward_id)
        self.hallway, self.ysmay, self.hobb, self.wren = (
            ObjectDB.objects.get(pk=pk) for pk in self.object_ids
        )

    def open_door(self, **kwargs: object) -> ObjectDB:
        details = {
            "name": DOOR,
            "description": "A ransacked parlor.",
            "owner": self.ysmay.sheet_data,
            "return_location": self.hallway,
            "anchor_room": self.hallway,
        } | kwargs
        return spawn_instanced_room(**details)

    def test_only_the_people_on_the_errand_go_through_and_all_come_back(self) -> None:
        parlor = self.open_door()
        errand = MissionInstanceFactory(spawned_room_id=parlor.pk)
        MissionParticipantFactory(instance=errand, character=self.hobb.sheet_data)

        self.assertIn("You cannot go that way.", self.telnet(self.wren, DOOR))
        self.assertEqual(self.wren.location, self.hallway)
        for guest in (self.ysmay, self.hobb):
            self.telnet(guest, DOOR)
            self.assertEqual(guest.location, parlor, guest.key)
            self.connect_telnet(guest)
        self.assertIn("A ransacked parlor.", strip_ansi(self.telnet(self.ysmay, "look")))
        self.assertEqual(parlor.exits, [])

        complete_instanced_room(parlor)

        for guest in (self.ysmay, self.hobb):
            self.assertEqual(guest.location, self.hallway, guest.key)
        self.assertEqual(self.hallway.exits, [])
        self.assertFalse(ObjectDB.objects.filter(pk=parlor.pk).exists())
        self.assertFalse(InstancedRoom.objects.exists())

    def test_a_door_opened_for_a_gm_admits_that_gm(self) -> None:
        gm = GMProfileFactory()
        self.hobb.db_account = gm.account
        self.hobb.save()
        room = self.open_door(owner=None, gm_owner=gm)
        self.assertIn("You cannot go that way.", self.telnet(self.wren, DOOR))
        self.assertEqual(self.wren.location, self.hallway)
        self.telnet(self.hobb, DOOR)
        self.assertEqual(self.hobb.location, room)

    def test_a_room_where_a_scene_was_played_is_kept(self) -> None:
        parlor = self.open_door()
        SceneFactory(room=parlor)
        complete_instanced_room(parlor)
        self.assertIsNotNone(InstancedRoom.objects.get(room_id=parlor.pk).completed_at)
        self.assertTrue(ObjectDB.objects.filter(pk=parlor.pk).exists())
        self.assertEqual(self.hallway.exits, [])
        # It is over once: someone who walks in afterwards is left where they are.
        self.ysmay.location = parlor
        self.ysmay.save()
        self.connect_telnet(self.ysmay)
        complete_instanced_room(parlor)
        self.assertEqual(self.ysmay.location, parlor)

    def test_with_nowhere_named_to_return_to_the_owners_home_is_the_way_out(self) -> None:
        home = self.make_room("Ysmay's Rooms")
        self.ysmay.home = home
        self.ysmay.save()
        # Hobb has another home, so only the errand sends anyone to Ysmay's.
        self.hobb.home = self.make_room("Hobb's Garret")
        self.hobb.save()
        cell = self.open_door(return_location=None, anchor_room=None)
        for guest in (self.ysmay, self.hobb):
            guest.location = cell
            guest.save()
            self.connect_telnet(guest)
        complete_instanced_room(cell)
        for guest in (self.ysmay, self.hobb):
            self.assertEqual(guest.location, home, guest.key)

    def test_the_room_lies_where_its_door_is_unless_an_area_is_named(self) -> None:
        def area_of(room: ObjectDB) -> object:
            return room.room_profile.area

        named = AreaFactory(name="Old Mill")
        self.assertEqual(area_of(self.open_door()), self.ward)
        self.assertEqual(area_of(self.open_door(area=named)), named)
        adrift = self.open_door(anchor_room=None)
        self.assertIsNone(area_of(adrift))
        self.assertIsNone(adrift.room_profile.instance_data.entrance_exit)


class StaffCorrectATemporaryRoom(AdminJourneyCase):
    def test_the_way_out_is_a_room(self) -> None:
        instance = InstancedRoomFactory()
        url = reverse("admin:arxii_instancedroom_change", args=[instance.pk])
        sword = ObjectDBFactory(db_key="A Sword", db_typeclass_path="typeclasses.objects.Object")
        square = self.make_room("Town Square")
        post = self.change_post(url)
        refused = self.client.post(url, post | {"return_location": str(sword.pk)})
        self.assertEqual(refused.status_code, 200)
        self.assertIn("return_location", refused.context["adminform"].form.errors)
        for value, expected in ((str(square.pk), square), ("", None)):
            saved = self.client.post(url, post | {"return_location": value})
            self.assertEqual(saved.status_code, 302)
            instance.refresh_from_db()
            self.assertEqual(instance.return_location, expected)
