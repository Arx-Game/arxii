"""What a repeat step reads about what stands, hangs or is posted in a room is kept in memory,
and a write reaches it (#5557).

Journey row: "A repeat say and step read nothing" in ``docs/testing/journeys.md``. A room
profile keeps in a list each table of rows that hang off it (``world.room_features.row_lists``),
and a persona keeps its heat and its exile decrees. Each test walks the loop so the lists are
read, makes one write through the service or model the game uses, shows that the next read
answers with the new row, then undoes the write and shows that the old answer is back.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.test import tag
from django.utils import timezone
from evennia.utils import create as evennia_create

from evennia_extensions.models import RoomProfile
from flows.service_functions.serializers.room_state import build_room_state_payload
from integration_tests.test_repeat_reads_journeys import RepeatReadsCase
from world.areas.models import Area
from world.buildings.factories import DecorationKindFactory
from world.buildings.services import place_decoration, remove_decoration
from world.clues.factories import ClueTriggerFactory
from world.clues.services import maybe_grant_clue_triggers
from world.conditions.factories import ConditionTemplateFactory
from world.instances.factories import InstancedRoomFactory
from world.justice.constants import HEAT_DECAY_PER_DAY
from world.justice.factories import ExileDecreeFactory, PersonaHeatFactory
from world.justice.models import ExileDecree
from world.justice.pipeline import heat_value_for
from world.justice.services import heat_decay_tick
from world.magic.factories import ResonanceFactory
from world.missions.constants import GiverKind
from world.missions.factories import MissionGiverFactory
from world.npc_services.expulsion_services import active_bar_for, lift_bar
from world.npc_services.factories import FunctionaryFactory
from world.npc_services.models import (
    AssignmentRole,
    ExpulsionBar,
    NPCAssignment,
    NPCSourceType,
)
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureKindFactory, TrapFactory
from world.room_features.models import RoomAlarmDetails, RoomWardDetails
from world.room_features.services import (
    active_hub_feature,
    staff_dissolve_feature,
    staff_install_feature,
)
from world.room_features.trap_services import check_room_traps_on_entry
from world.scenes.models import Persona

ALARM_LINE = "An alarm flares to life"
GUARD_LINE = "spots you and raises the alarm"
BARRED_LINE = "You are barred from entering there."
DOORMAN_LINE = "announces"


class ARoomListReadsWhatWasWritten(RepeatReadsCase):
    @property
    def hall_profile(self) -> RoomProfile:
        return self.hall.room_profile

    @property
    def yard_profile(self) -> RoomProfile:
        return self.yard.room_profile

    @property
    def keep(self) -> Area:
        return Area.objects.get(pk=self.area_pk)

    @property
    def ysmay_persona(self) -> Persona:
        return self.ysmay.character_sheet.primary_persona

    @property
    def hobb_persona(self) -> Persona:
        return self.hobb.character_sheet.primary_persona

    def room_payload(self) -> dict:
        """What Ysmay's browser is sent for the Yard."""
        return build_room_state_payload(self.ysmay.scene_state, self.yard.scene_state)

    def walk_north_as(self, walker) -> str:
        """``walker`` walks north and, if there, back south. Returns what they were told."""
        told = self.telnet(walker, "north")
        if walker.location == self.yard:
            self.telnet(walker, "south")
        return told

    def walk_north(self) -> str:
        return self.walk_north_as(self.ysmay)

    def test_a_notice_board_shows_in_the_room_until_it_is_dissolved(self) -> None:
        self.walk_the_loop()
        self.assertIsNone(active_hub_feature(self.yard_profile))
        self.assertIsNone(self.room_payload()["hub"])

        board = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.NOTICE_BOARD)
        self.assertIsNone(
            staff_install_feature(self.yard_profile, board, owner_persona=self.ysmay_persona)
        )
        self.assertEqual(active_hub_feature(self.yard_profile).feature_kind, board)
        self.assertEqual(self.room_payload()["hub"]["kind"], board.service_strategy)
        self.assertIsNone(active_hub_feature(self.hall_profile))

        self.assertIsNone(staff_dissolve_feature(self.yard_profile))
        self.assertIsNone(active_hub_feature(self.yard_profile))
        self.assertIsNone(self.room_payload()["hub"])

    def test_a_trap_catches_those_who_enter_until_it_is_disarmed(self) -> None:
        self.walk_the_loop()
        check_room_traps_on_entry(self.ysmay, self.yard)

        trap = TrapFactory(room_profile=self.yard_profile, is_hidden=False)
        check_room_traps_on_entry(self.ysmay, self.yard)
        self.assertEqual(list(trap.detected_by.all()), [self.ysmay.character_sheet])

        trap.is_armed = False
        trap.save(update_fields=["is_armed"])
        check_room_traps_on_entry(self.hobb, self.yard)
        self.assertNotIn(self.hobb.character_sheet, trap.detected_by.all())

        trap.is_armed = True
        trap.save(update_fields=["is_armed"])
        check_room_traps_on_entry(self.hobb, self.yard)
        self.assertIn(self.hobb.character_sheet, trap.detected_by.all())

        trap.delete()
        self.assertEqual(list(self.yard_profile.cached_armed_traps), [])

    def test_a_clue_trigger_grants_its_clue_until_it_is_removed(self) -> None:
        self.walk_the_loop()
        self.assertEqual(maybe_grant_clue_triggers(self.ysmay, self.yard), [])

        trigger = ClueTriggerFactory(room_profile=self.yard_profile)
        self.assertEqual(maybe_grant_clue_triggers(self.ysmay, self.yard), [trigger.clue])

        trigger.delete()
        self.assertEqual(maybe_grant_clue_triggers(self.hobb, self.yard), [])

    def test_an_alarm_sounds_for_an_intruder_until_it_is_taken_down(self) -> None:
        self.walk_the_loop()
        self.assertNotIn(ALARM_LINE, self.walk_north())

        alarm = RoomAlarmDetails.objects.create(room_profile=self.yard_profile, level=1)
        self.assertIn(ALARM_LINE, self.walk_north())

        alarm.dissolved_at = timezone.now()
        alarm.save(update_fields=["dissolved_at"])
        self.assertNotIn(ALARM_LINE, self.walk_north())

        alarm.dissolved_at = None
        alarm.save(update_fields=["dissolved_at"])
        self.assertIn(ALARM_LINE, self.walk_north())

        alarm.delete()
        self.assertNotIn(ALARM_LINE, self.walk_north())

    def test_a_ward_marks_an_intruder_until_it_lapses_or_is_removed(self) -> None:
        self.walk_the_loop()
        mark = ConditionTemplateFactory()
        ward = RoomWardDetails.objects.create(
            room_profile=self.yard_profile,
            level=1,
            resonance=ResonanceFactory(),
            reaction_condition=mark,
        )
        self.walk_north()
        self.assertTrue(self.ysmay.conditions.has_template(mark))

        ward.lapsed_at = timezone.now()
        ward.save(update_fields=["lapsed_at"])
        self.walk_north_as(self.hobb)
        self.assertFalse(self.hobb.conditions.has_template(mark))

        ward.lapsed_at = None
        ward.save(update_fields=["lapsed_at"])
        self.walk_north_as(self.hobb)
        self.assertTrue(self.hobb.conditions.has_template(mark))

        ward.delete()
        self.assertEqual(self.yard_profile.cached_ward_details, [])

    def test_a_decoration_is_listed_in_the_room_until_it_is_removed(self) -> None:
        self.walk_the_loop()
        self.assertEqual(self.room_payload()["decorations"], [])

        kind = DecorationKindFactory(name="Tapestry")
        placed = place_decoration(self.yard_profile, kind)
        self.assertEqual(self.room_payload()["decorations"], ["Tapestry"])

        remove_decoration(placed)
        self.assertEqual(self.room_payload()["decorations"], [])

    def test_a_bar_keeps_one_character_out_until_it_is_lifted(self) -> None:
        self.walk_the_loop()
        sheet = self.ysmay.character_sheet
        self.assertIsNone(active_bar_for(self.yard, sheet))

        bar = ExpulsionBar.objects.create(
            room=self.yard_profile,
            barred_sheet=sheet,
            barred_persona=self.ysmay_persona,
            imposed_by=self.hobb_persona,
        )
        self.assertEqual(active_bar_for(self.yard, sheet), bar)
        self.assertIsNone(active_bar_for(self.yard, self.hobb.character_sheet))
        self.assertIn(BARRED_LINE, self.telnet(self.ysmay, "north"))
        self.assertEqual(self.ysmay.location, self.hall)

        self.assertTrue(lift_bar(actor=self.hobb, bar=bar)[0])
        self.assertIsNone(active_bar_for(self.yard, sheet))
        self.walk_north()
        self.assertEqual(self.ysmay.location, self.hall)
        self.assertNotIn(BARRED_LINE, self.telnet(self.ysmay, "north"))
        self.assertEqual(self.ysmay.location, self.yard)

    def post(self, role: str, functionary) -> NPCAssignment:
        return NPCAssignment.objects.create(
            source_type=NPCSourceType.FUNCTIONARY,
            functionary=functionary,
            room=self.yard_profile,
            assignment_role=role,
            assigned_by=self.hobb_persona,
        )

    def test_a_posted_guard_challenges_an_intruder_until_they_are_stood_down(self) -> None:
        self.walk_the_loop()
        self.assertNotIn(GUARD_LINE, self.walk_north())

        guard = self.post(AssignmentRole.GUARD, FunctionaryFactory(room=self.yard_profile))
        self.assertIn(GUARD_LINE, self.walk_north())

        guard.is_active = False
        guard.ended_at = timezone.now()
        guard.save(update_fields=["is_active", "ended_at"])
        self.assertNotIn(GUARD_LINE, self.walk_north())

    def test_a_posted_doorman_announces_arrivals_until_they_are_stood_down(self) -> None:
        self.walk_the_loop()
        self.telnet(self.hobb, "north")
        self.assertEqual(self.hobb.location, self.yard)
        self.watch(self.hobb)
        told_before = len(self.mailbox(self.hobb).lines)
        self.walk_north()
        self.assertNotIn(DOORMAN_LINE, "\n".join(self.mailbox(self.hobb).lines[told_before:]))

        doorman = self.post(AssignmentRole.DOORMAN, FunctionaryFactory(room=self.yard_profile))
        told_before = len(self.mailbox(self.hobb).lines)
        self.walk_north()
        self.assertIn(DOORMAN_LINE, "\n".join(self.mailbox(self.hobb).lines[told_before:]))

        doorman.delete()
        told_before = len(self.mailbox(self.hobb).lines)
        self.walk_north()
        self.assertNotIn(DOORMAN_LINE, "\n".join(self.mailbox(self.hobb).lines[told_before:]))

    def test_a_mission_board_is_marked_in_the_room_until_it_is_switched_off(self) -> None:
        self.walk_the_loop()
        notice = evennia_create.create_object(
            "typeclasses.objects.Object", key="notice board", location=self.yard
        )

        def board_marks() -> list[bool]:
            return [row["is_mission_board"] for row in self.room_payload()["objects"]]

        self.assertEqual(board_marks(), [False])
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=notice)
        self.assertEqual(board_marks(), [True])

        giver.is_active = False
        giver.save(update_fields=["is_active"])
        self.assertEqual(board_marks(), [False])

        giver.delete()
        self.assertEqual(board_marks(), [False])

    def test_an_exit_into_an_instance_is_hidden_from_a_stranger_until_it_ends(self) -> None:
        self.walk_the_loop()

        def exits_shown() -> list[str]:
            return [row["name"] for row in self.room_payload()["exits"]]

        self.telnet(self.ysmay, "north")
        self.assertEqual(exits_shown(), ["south"])

        run = InstancedRoomFactory(room=self.hall_profile, owner=self.hobb.character_sheet)
        self.assertEqual(exits_shown(), [])

        run.delete()
        self.assertEqual(exits_shown(), ["south"])

    def test_a_functionary_is_offered_in_the_room_until_they_leave(self) -> None:
        self.walk_the_loop()
        self.assertEqual(self.room_payload()["npc_givers"], [])

        clerk = FunctionaryFactory(room=self.yard_profile, name_override="Old Marta")
        self.assertEqual(
            self.room_payload()["npc_givers"],
            [{"role_id": clerk.role_id, "name": "Old Marta"}],
        )

        clerk.is_active = False
        clerk.save(update_fields=["is_active"])
        self.assertEqual(self.room_payload()["npc_givers"], [])

    def test_heat_rises_and_cools_in_the_area_it_was_earned(self) -> None:
        self.walk_the_loop()
        persona = self.ysmay_persona
        self.assertEqual(heat_value_for(persona, self.keep), 0)

        row = PersonaHeatFactory(persona=persona, area=self.keep, value=50)
        self.assertEqual(heat_value_for(persona, self.keep), 50)
        self.assertEqual(heat_value_for(self.hobb_persona, self.keep), 0)

        row.value = 80
        row.save(update_fields=["value"])
        self.assertEqual(heat_value_for(persona, self.keep), 80)

        row.delete()
        self.assertEqual(heat_value_for(persona, self.keep), 0)

    @tag("regression")
    def test_heat_that_cooled_overnight_is_the_heat_a_guard_reads(self) -> None:
        """Regression for #5557. The daily decay writes the table with one UPDATE, which left
        a heat row already in memory at its old value. A guard then read heat that had never
        cooled, and the next crime saved the old value back over the cooled one."""
        self.walk_the_loop()
        persona = self.ysmay_persona
        row = PersonaHeatFactory(persona=persona, area=self.keep, value=50)
        self.assertEqual(heat_value_for(persona, self.keep), 50)

        heat_decay_tick()

        self.assertEqual(heat_value_for(persona, self.keep), 50 - HEAT_DECAY_PER_DAY)
        self.assertEqual(row.value, 50 - HEAT_DECAY_PER_DAY)

    def test_an_exile_decree_stands_until_it_is_lifted_or_runs_out(self) -> None:
        self.walk_the_loop()
        persona = self.ysmay_persona
        self.assertIsNone(ExileDecree.active_for(persona, self.keep))

        decree = ExileDecreeFactory(persona=persona, area=self.keep)
        self.assertEqual(ExileDecree.active_for(persona, self.keep), decree)
        self.assertIsNone(ExileDecree.active_for(self.hobb_persona, self.keep))

        ExileDecree.objects.filter(pk=decree.pk).update_with_reason(
            reason="issue #3817: intentional atomic write", lifted_at=timezone.now()
        )
        self.assertIsNone(ExileDecree.active_for(persona, self.keep))

        decree.delete()
        for_an_hour = ExileDecreeFactory(
            persona=persona, area=self.keep, ends_at=timezone.now() + timedelta(hours=1)
        )
        self.assertEqual(ExileDecree.active_for(persona, self.keep), for_an_hour)
        with patch(
            "world.justice.models.timezone.now", return_value=timezone.now() + timedelta(hours=2)
        ):
            self.assertIsNone(ExileDecree.active_for(persona, self.keep))
