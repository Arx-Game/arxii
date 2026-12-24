"""Journeys for sleeping and dreaming (#2290, #3003, #5697).

The rules, from ``world/dreams`` and ``perceives_dreamside``: sleep alone is rest, and a
sleeper is in the dream only while something has opened it to them (#5381). A dreamer sees the
dream of the room they sleep in, or the mist where a room has none. A dreamer may walk to the
dream of someone they are bound to who is dreaming too; what they see, what the web is pushed
and what holds them asleep then all follow the host (#3003), and waking puts them where the
host lies.
"""

from __future__ import annotations

from unittest.mock import PropertyMock, patch

from django.test import override_settings
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import ObjectDisplayData
from integration_tests.harness import JourneyCase
from world.conditions.models import ConditionTemplate
from world.conditions.services import has_condition, remove_condition
from world.dreams.models import DreamReflection, DreamwalkPresence
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.models import SceneRound
from world.traits.factories import ensure_level_ladder
from world.vitals.constants import (
    DREAM_ROOM_TAG,
    DREAM_ROOM_TAG_CATEGORY,
    SLEEPING_CONDITION_NAME,
)
from world.vitals.factories import (
    DREAMSIDE_OPENING_TEST_CONDITION_NAME,
    grant_dreamside_opening,
)
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SleepingAndDreaming(JourneyCase):
    """Ysmay sleeps in the tower and Hobb in the inn. Both rooms have a dream of their own."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()
        ensure_level_ladder()  # a look reads what it takes to notice each thing
        tower, dream_tower = cls.room_with_dream("The Tower", "The Drowned Tower")
        inn, dream_inn = cls.room_with_dream("The Inn", "The Burning Inn")
        ObjectDisplayData.objects.update_or_create(
            object=dream_tower, defaults={"permanent_description": "The stair is under water."}
        )
        cls.built = {
            "tower": tower.pk,
            "dream_tower": dream_tower.pk,
            "inn": inn.pk,
            "dream_inn": dream_inn.pk,
            "ysmay": cls.make_player("Ysmay", room=tower).pk,
            "hobb": cls.make_player("Hobb", room=inn).pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        for name, pk in self.built.items():
            setattr(self, name, ObjectDB.objects.get(pk=pk))

    @classmethod
    def room_with_dream(cls, name: str, dream: str):
        waking, dreamt = cls.make_room(name), cls.make_room(dream)
        DreamReflection.objects.create(
            waking_room=RoomProfileFactory(objectdb=waking),
            dream_room=RoomProfileFactory(objectdb=dreamt),
        )
        return waking, dreamt

    def dreaming(self, *sleepers) -> None:
        for who in sleepers:
            grant_dreamside_opening(who)
            self.assertIn("You drift into sleep...", self.telnet(who, "sleep"))

    def bind(self) -> None:
        CharacterRelationshipFactory(
            source=self.ysmay.sheet_data, target=self.hobb.sheet_data, is_soul_tether=True
        )

    def walk(self, **target):
        """Ysmay walks to Hobb's dream, as the web's dream panel asks for it."""
        return self.web(self.ysmay, "dreamwalk", **(target or {"target": self.hobb.pk})).detail

    def walked_to_hobb(self) -> None:
        """Ysmay is bound to Hobb, both are dreaming, and she has walked to his dream."""
        self.bind()
        self.dreaming(self.ysmay, self.hobb)
        walked = self.walk()
        self.assertTrue(walked.success, walked.message)

    @staticmethod
    def asleep(who) -> bool:
        return has_condition(who, ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME))

    def panel(self, who) -> dict:
        response = self.api(self.account_of(who)).get(f"/api/dreams/{who.sheet_data.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_plain_sleep_is_rest_and_waking_ends_it(self) -> None:
        self.assertIn("awake", self.telnet(self.ysmay, "wake"))
        self.assertIn("You drift into sleep...", self.telnet(self.ysmay, "sleep"))
        self.assertTrue(self.asleep(self.ysmay))
        self.assertIs(self.panel(self.ysmay)["is_dreamside"], False)
        self.assertNotIn("The Drowned Tower", self.telnet(self.ysmay, "look"))
        # Whatever happens in the dream of her room cannot hold one who is not in it.
        SceneRound.objects.create(room_id=self.dream_tower.pk, status="DECLARING")
        self.assertIs(self.panel(self.ysmay)["wake_blocked"], False)
        self.telnet(self.ysmay, "wake")
        self.assertFalse(self.asleep(self.ysmay))
        self.assertIn("awake", self.telnet(self.ysmay, "wake"))  # already

    def test_a_dreamer_sees_the_dream_of_the_room_and_wakes_from_it(self) -> None:
        grant_dreamside_opening(self.ysmay)
        self.assertIs(self.panel(self.ysmay)["is_dreamside"], False)  # awake, and not dreaming

        self.telnet(self.ysmay, "sleep")

        panel = self.panel(self.ysmay)
        self.assertIs(panel["is_dreamside"], True)
        self.assertEqual(
            (panel["dream_room"]["id"], panel["dream_room"]["key"]),
            (self.dream_tower.pk, "The Drowned Tower"),
        )
        self.assertEqual(panel["dream_room"]["description"], "The stair is under water.")
        self.assertEqual((panel["co_dreamers"], panel["dreamwalk_candidates"]), ([], []))
        self.assertIsNone(panel["dreamwalk_host"])
        self.assertIs(panel["wake_blocked"], False)
        self.assertEqual(
            (panel["can_descend"], panel["descent_name"], panel["can_ascend"]), (False, "", False)
        )
        self.assertIn("The Drowned Tower", self.telnet(self.ysmay, "look"))

        self.telnet(self.ysmay, "wake")
        self.assertIs(self.panel(self.ysmay)["is_dreamside"], False)  # and not once she wakes
        self.assertEqual(self.ysmay.location, self.tower)

    def test_danger_in_her_own_dream_holds_her_until_it_passes(self) -> None:
        self.dreaming(self.ysmay)
        danger = SceneRound.objects.create(room_id=self.dream_tower.pk, status="DECLARING")
        self.assertIs(self.panel(self.ysmay)["wake_blocked"], True)
        self.telnet(self.ysmay, "wake")
        self.assertTrue(self.asleep(self.ysmay))
        danger.delete()
        self.telnet(self.ysmay, "wake")
        self.assertFalse(self.asleep(self.ysmay))

    def test_a_room_with_no_dream_of_its_own_opens_on_the_mist(self) -> None:
        cellar = self.make_room("The Cellar")
        self.ysmay.location = cellar
        self.ysmay.save()
        self.hobb.location = cellar
        self.hobb.save()
        self.dreaming(self.ysmay, self.hobb)
        mist = type(cellar).objects.get(
            db_tags__db_key=DREAM_ROOM_TAG, db_tags__db_category=DREAM_ROOM_TAG_CATEGORY
        )
        panel = self.panel(self.ysmay)
        self.assertEqual(panel["dream_room"]["id"], mist.pk)
        # Everyone with no dream of their own is in the mist, so it names nobody beside her.
        self.assertEqual(panel["co_dreamers"], [])
        # Staff may close a room's dream, and then it has none.
        self.ysmay.location = self.tower
        self.ysmay.save()
        self.assertEqual(self.panel(self.ysmay)["dream_room"]["id"], self.dream_tower.pk)
        tower = DreamReflection.objects.for_waking_room(self.tower)
        tower.is_active = False
        tower.save(update_fields=["is_active"])
        self.assertEqual(self.panel(self.ysmay)["dream_room"]["id"], mist.pk)

    def test_two_asleep_in_one_room_share_its_dream(self) -> None:
        self.hobb.location = self.tower
        self.hobb.save()
        self.dreaming(self.ysmay, self.hobb)
        beside = [row["name"] for row in self.panel(self.ysmay)["co_dreamers"]]
        self.assertEqual(beside, [self.hobb.sheet_data.primary_persona.name])

    def test_who_cannot_be_walked_to(self) -> None:
        self.assertEqual(self.walk().message, "You must be dreaming to dreamwalk.")
        self.dreaming(self.ysmay)
        self.assertEqual(self.walk().message, "Hobb is not dreaming.")  # awake
        self.dreaming(self.hobb)
        self.assertEqual(
            self.walk().message, "You have no bond strong enough to reach that person in dreams."
        )
        self.assertEqual(self.panel(self.ysmay)["dreamwalk_candidates"], [])  # unbound
        self.assertEqual(
            self.walk(target=999999999).message, "You cannot find that person in the dream."
        )
        self.bind()
        # Asleep, but what opened the dream to him has ended.
        opening = ConditionTemplate.objects.get(name=DREAMSIDE_OPENING_TEST_CONDITION_NAME)
        remove_condition(self.hobb, opening)
        self.assertEqual(self.walk().message, "Hobb is not dreaming.")  # asleep
        self.assertEqual(self.panel(self.ysmay)["dreamwalk_candidates"], [])  # not dreaming
        self.assertIsNone(self.panel(self.ysmay)["dreamwalk_host"])

    def test_she_walks_to_his_dream_and_every_view_shows_it(self) -> None:
        self.bind()
        self.dreaming(self.ysmay, self.hobb)
        hobbs_face = self.hobb.sheet_data.primary_persona
        offered = self.panel(self.ysmay)["dreamwalk_candidates"]
        self.assertEqual([row["persona_id"] for row in offered], [hobbs_face.pk])

        walked = self.walk()

        self.assertTrue(walked.success, walked.message)
        # Telnet, the web panel and the pushed room all show his dream.
        self.assertIn("The Burning Inn", self.telnet(self.ysmay, "look"))
        panel = self.panel(self.ysmay)
        self.assertEqual(panel["dream_room"]["id"], self.dream_inn.pk)
        self.assertEqual(panel["dreamwalk_host"]["persona_id"], hobbs_face.pk)
        self.assertEqual([row["persona_id"] for row in panel["co_dreamers"]], [hobbs_face.pk])
        self.connect_telnet(self.ysmay)
        with patch.object(
            type(self.ysmay), "has_account", new_callable=PropertyMock, return_value=True
        ):
            self.ysmay.send_room_state()
        pushed = [
            kw["room_state"][1] for _, kw in self.mailbox(self.ysmay).calls if "room_state" in kw
        ]
        self.assertEqual(pushed[-1]["room"]["dbref"], f"#{self.dream_inn.pk}")

    def test_danger_in_his_dream_holds_her_though_her_own_is_quiet(self) -> None:
        self.walked_to_hobb()
        self.assertIs(self.panel(self.ysmay)["wake_blocked"], False)
        danger = SceneRound.objects.create(room_id=self.dream_inn.pk, status="DECLARING")
        self.assertIs(self.panel(self.ysmay)["wake_blocked"], True)
        self.assertIn("You are lost in the dream", self.telnet(self.ysmay, "wake"))
        self.assertTrue(self.asleep(self.ysmay))
        danger.delete()
        self.telnet(self.ysmay, "wake")
        self.assertFalse(self.asleep(self.ysmay))

    def test_a_walker_wakes_where_the_host_lies(self) -> None:
        self.walked_to_hobb()
        self.assertEqual(self.ysmay.location, self.tower)  # only her dream has moved

        self.telnet(self.ysmay, "wake")

        self.assertEqual(self.ysmay.location, self.inn)
        self.assertIs(self.panel(self.ysmay)["is_dreamside"], False)
        self.assertFalse(DreamwalkPresence.objects.exists())

    def test_when_the_host_wakes_she_is_back_in_her_own_dream(self) -> None:
        self.walked_to_hobb()
        visitor = self.ysmay.sheet_data.primary_persona
        self.assertEqual(
            [row["persona_id"] for row in self.panel(self.hobb)["co_dreamers"]], [visitor.pk]
        )

        self.telnet(self.hobb, "wake")

        panel = self.panel(self.ysmay)
        self.assertIs(panel["is_dreamside"], True)
        self.assertEqual(panel["dream_room"]["id"], self.dream_tower.pk)
