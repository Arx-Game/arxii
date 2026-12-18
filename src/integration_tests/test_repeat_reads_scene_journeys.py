"""What a repeat step reads about the exit it takes and the scene it leaves is kept in memory,
and a write reaches it (#5557).

Journey row: "A repeat say and step read nothing" in ``docs/testing/journeys.md``. An exit
keeps the challenges standing at it, a room keeps its open scene and its open speaker queue.
Each test walks the loop so those are read, makes one write through the service or model the
game uses, and shows that the next step answers with the new row.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB

from integration_tests.test_repeat_reads_journeys import RepeatReadsCase
from world.mechanics.constants import ChallengeType
from world.mechanics.factories import ChallengeInstanceFactory, ChallengeTemplateFactory
from world.mechanics.models import ChallengeInstance
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import get_active_scene
from world.scenes.models import Persona, Scene
from world.scenes.speaker_queue_services import (
    close_queue,
    get_active_queue,
    join_queue,
    open_queue,
    queue_entries,
)

BLOCKED = "The way is blocked."


class AStepReadsWhatWasWrittenAboutItsExitAndScene(RepeatReadsCase):
    @property
    def north(self) -> ObjectDB:
        return ObjectDB.objects.get(db_key="north", db_location_id=self.hall_pk)

    @property
    def ysmay_persona(self) -> Persona:
        return self.ysmay.character_sheet.primary_persona

    def test_a_challenge_raised_at_an_exit_blocks_it_until_it_is_overcome(self) -> None:
        self.walk_the_loop()
        rockfall = ChallengeInstanceFactory(
            template=ChallengeTemplateFactory(
                name="Rockfall", challenge_type=ChallengeType.INHIBITOR
            ),
            location=self.north,
            target_object=self.north,
        )

        self.assertIn(BLOCKED, self.telnet(self.ysmay, "north"))
        self.assertEqual(self.ysmay.location, self.hall)

        rockfall.is_active = False
        rockfall.save()
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, self.yard)

    def test_a_hidden_challenge_blocks_only_once_it_is_revealed(self) -> None:
        self.walk_the_loop()
        tripwire = ChallengeInstanceFactory(
            template=ChallengeTemplateFactory(
                name="Tripwire", challenge_type=ChallengeType.INHIBITOR
            ),
            location=self.north,
            target_object=self.north,
            is_revealed=False,
        )
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, self.yard)
        self.telnet(self.ysmay, "south")

        tripwire.is_revealed = True
        tripwire.save()
        self.assertIn(BLOCKED, self.telnet(self.ysmay, "north"))

        tripwire.delete()
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, self.yard)

    def test_a_challenge_ended_by_one_raw_update_no_longer_blocks(self) -> None:
        """Sudden harm and a plummet end a challenge with one UPDATE, which leaves the row
        in memory marked active. The exit's list is read again without it."""
        self.walk_the_loop()
        rockfall = ChallengeInstanceFactory(
            template=ChallengeTemplateFactory(
                name="Rockfall", challenge_type=ChallengeType.INHIBITOR
            ),
            location=self.north,
            target_object=self.north,
        )
        self.assertIn(BLOCKED, self.telnet(self.ysmay, "north"))

        ChallengeInstance.objects.filter(pk=rockfall.pk).update_with_reason(
            reason="journey: the write sudden harm and a plummet make", is_active=False
        )

        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, self.yard)

    def test_a_scene_deleted_under_the_room_is_no_longer_its_scene(self) -> None:
        self.walk_the_loop()
        scene = SceneFactory(room=self.hall)
        self.assertEqual(get_active_scene(self.hall), scene)

        Scene.objects.filter(pk=scene.pk).delete()

        self.assertIsNone(get_active_scene(self.hall))
        self.telnet(self.hobb, "north")
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, self.yard)

    def test_a_scene_opened_in_the_room_ends_when_the_last_of_them_walks_out(self) -> None:
        self.walk_the_loop()
        self.assertIsNone(get_active_scene(self.hall))

        scene = SceneFactory(room=self.hall)
        self.assertEqual(get_active_scene(self.hall), scene)

        self.telnet(self.ysmay, "north")
        scene.refresh_from_db()
        self.assertTrue(scene.is_active)  # Hobb is still in the Hall

        self.telnet(self.hobb, "north")
        scene.refresh_from_db()
        self.assertFalse(scene.is_active)
        self.assertIsNone(get_active_scene(self.hall))

    def test_a_speaker_queue_drops_whoever_walks_out_and_is_gone_once_closed(self) -> None:
        self.walk_the_loop()
        self.assertIsNone(get_active_queue(self.hall))

        queue = open_queue(self.hall, self.ysmay_persona)
        self.assertEqual(get_active_queue(self.hall), queue)
        self.assertIsNone(get_active_queue(self.yard))
        join_queue(queue, self.ysmay_persona)
        self.assertEqual(queue_entries(queue).count(), 1)

        self.telnet(self.ysmay, "north")
        self.assertEqual(queue_entries(queue).count(), 0)

        close_queue(queue)
        self.assertIsNone(get_active_queue(self.hall))
