"""Journeys: a tired character gets her fatigue back (#5381 step 6).

Ysmay is worn out. Three things bring her fatigue back, and nothing wipes it for her at
dawn any more:

- every 8 in-character hours she regains 30 percent of each pool's capacity (ruling 56);
- the first Sleep of an in-character day wipes all her fatigue, a second Sleep that day
  only sleeps, and a Sleep in a fight wipes nothing (ruling 57, calls 99 and 106);
- Rest, at home, costs 25 action points, wipes all her fatigue and may be taken again at
  once (ruling 60).

While she is dismayed she regains less mental fatigue by each of the three: 25, 50 or 100
percent less at Alas, Alack and Woe (ruling 66). Dismay is authored content, so the
journey writes the rows staff would: the condition's three levels and a percent on the
mental pool's regain target on each.

The seams: Rest, Sleep and Wake go through ``web()`` (the registry dispatch the web
client uses) and once through ``telnet()``; the regain runs through the scheduler's own
tick, ``run_due_tasks`` given the in-character time, with every other task switched off.
Her stamina, composure and stability are 100, which is 100 capacity in each pool, so a
regain is 30.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.test import override_settings

from actions.constants import ActionCategory
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.combat.factories import CombatParticipantFactory
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionTemplate
from world.conditions.services import has_condition
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.services import get_fatigue_capacities, get_or_create_fatigue_pool
from world.fatigue.tests import setup_stat
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock, ScheduledTaskRecord
from world.game_clock.services import get_ic_now
from world.game_clock.task_registry import clear_registry, get_registered_tasks, run_due_tasks
from world.game_clock.tasks import register_all_tasks
from world.mechanics.constants import FATIGUE_REGAIN_CATEGORY_NAME
from world.mechanics.test_helpers import lever_target
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.models import TraitCategory
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.seeds import ensure_foundational_capabilities, ensure_sleeping_condition

#: The 14th of Thawing, 1012, at six in the morning.
MORNING = datetime(1012, 3, 14, 6, 0, tzinfo=UTC)
REGAIN_TASK = "fatigue.regain"


@override_settings(SEED_SAMPLE_CONTENT=True)
class _YsmayAtHome(JourneyCase):
    """Ysmay at home in the Lantern, with a clock that reads the 14th of Thawing."""

    def setUp(self) -> None:
        super().setUp()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        self.sleeping = ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.ysmay.home = self.lantern
        self.ysmay.save()
        self.sheet = self.ysmay.sheet_data
        setup_stat(self.ysmay, "stamina", 100, TraitCategory.PHYSICAL)
        setup_stat(self.ysmay, "composure", 100, TraitCategory.SOCIAL)
        setup_stat(self.ysmay, "stability", 100, TraitCategory.MENTAL)
        self.purse = ActionPointPool.get_or_create_for_character(self.ysmay)
        self.purse.current = 60
        self.purse.save()
        GameClock.objects.flush_singleton_cache()
        self.addCleanup(GameClock.objects.flush_singleton_cache)
        self.clock = GameClockFactory(anchor_ic_time=MORNING, paused=True)
        self.watch(self.ysmay)

    def at(self, ic_time: datetime) -> None:
        """The clock now reads ``ic_time``."""
        self.clock.anchor_ic_time = ic_time
        self.clock.save()

    def stop_keeping_time(self) -> None:
        """A game with no clock, so with no in-character date."""
        self.clock.delete()
        GameClock.objects.flush_singleton_cache()

    def tire(self, *, physical: int = 0, social: int = 0, mental: int = 0) -> None:
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = physical
        pool.social_current = social
        pool.mental_current = mental
        pool.save()

    def fatigue(self) -> tuple[int, int, int]:
        """Her (physical, social, mental) fatigue."""
        return FatiguePool.objects.filter(character_sheet=self.sheet).values_list(
            "physical_current", "social_current", "mental_current"
        )[0]

    def action_points(self) -> int:
        self.purse.refresh_from_db()
        return self.purse.current

    def dismay_at(self, level_name: str, points: int) -> None:
        """Ysmay holds Dismay at one of its three levels, as staff author them."""
        dismay = ConditionTemplateFactory(name="Dismay")
        mental_regain = lever_target(FATIGUE_REGAIN_CATEGORY_NAME, ActionCategory.MENTAL)
        levels = {}
        for order, (name, threshold, cut) in enumerate(
            (("Alas", 10, -25), ("Alack", 30, -50), ("Woe", 90, -100)), start=1
        ):
            level = ConditionStageFactory(
                condition=dismay,
                stage_order=order,
                name=name,
                severity_threshold=threshold,
                rounds_to_next=None,
                severity_multiplier=1,
            )
            ConditionModifierEffectFactory(
                condition=None, stage=level, modifier_target=mental_regain, value=cut
            )
            levels[name] = level
        ConditionInstanceFactory(
            target=self.ysmay,
            condition=dismay,
            current_stage=levels[level_name],
            severity=points,
        )


class TheRegainEveryEightHours(_YsmayAtHome):
    def setUp(self) -> None:
        super().setUp()
        clear_registry()
        self.addCleanup(clear_registry)
        register_all_tasks()
        # The tick runs every task that is due; this journey is about one of them.
        for task in get_registered_tasks():
            ScheduledTaskRecord.objects.create(
                task_key=task.task_key, enabled=task.task_key == REGAIN_TASK
            )

    def tick(self) -> list[str]:
        """One tick of the scheduler, as ``GameTickScript.at_repeat`` runs it."""
        return run_due_tasks(ic_now=get_ic_now())

    def test_thirty_percent_of_capacity_comes_back_every_eight_in_character_hours(self) -> None:
        # The regain is the only task that touches fatigue: no wipe comes at dawn (ruling 55).
        self.assertEqual(
            [task.task_key for task in get_registered_tasks() if "fatigue" in task.task_key],
            [REGAIN_TASK],
        )
        # The task's first run, before she is tired, starts its 8 hours.
        self.assertEqual(self.tick(), [REGAIN_TASK])
        self.tire(physical=80, social=45, mental=20)
        rested = self.make_player("Corin", room=self.lantern)
        # Hobb is in a scene that is being played; the regain does not wait for it to end.
        hobb = self.make_player("Hobb", room=self.lantern)
        setup_stat(hobb, "stamina", 100, TraitCategory.PHYSICAL)
        FatiguePool.objects.create(character_sheet=hobb.sheet_data, physical_current=50)
        SceneParticipationFactory(scene=SceneFactory(is_active=True), account=self.account_of(hobb))

        # No in-character time has passed, then a minute short of eight hours: nothing yet.
        self.assertEqual(self.tick(), [])
        self.at(MORNING + timedelta(hours=7, minutes=59))
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.fatigue(), (80, 45, 20))

        # Eight hours: 30 of each pool's 100 capacity, and never below nothing.
        self.at(MORNING + timedelta(hours=8))
        self.assertEqual(self.tick(), [REGAIN_TASK])
        self.assertEqual(self.fatigue(), (50, 15, 0))
        self.assertEqual(FatiguePool.objects.get(pk=hobb.pk).physical_current, 20)
        # Corin has never been tired, and the regain writes nothing for him.
        self.assertFalse(FatiguePool.objects.filter(pk=rested.pk).exists())

        # A minute short of eight hours more: nothing. Eight: another 30.
        self.at(MORNING + timedelta(hours=15, minutes=59))
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.fatigue(), (50, 15, 0))
        self.at(MORNING + timedelta(hours=16))
        self.assertEqual(self.tick(), [REGAIN_TASK])
        self.assertEqual(self.fatigue(), (20, 0, 0))

    def test_a_month_that_passes_at_once_is_one_regain(self) -> None:
        self.assertEqual(self.tick(), [REGAIN_TASK])
        self.tire(physical=80)

        self.at(MORNING + timedelta(days=30))

        self.assertEqual(self.tick(), [REGAIN_TASK])
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.fatigue(), (50, 0, 0))

    def test_with_no_clock_nothing_comes_back(self) -> None:
        self.tire(physical=80)
        self.stop_keeping_time()

        self.assertEqual(self.tick(), [])

        self.assertEqual(self.fatigue(), (80, 0, 0))

    def test_dismay_slows_the_mental_regain(self) -> None:
        self.assertEqual(self.tick(), [REGAIN_TASK])
        self.dismay_at("Alack", 35)
        self.tire(physical=80, mental=80)

        self.at(MORNING + timedelta(hours=8))
        self.assertEqual(self.tick(), [REGAIN_TASK])

        # Half of the 30 for her mind; her body regains in full.
        self.assertEqual(self.fatigue(), (50, 0, 65))


class SleepOnceADay(_YsmayAtHome):
    def sleep(self) -> None:
        result = self.web(self.ysmay, "sleep")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "You drift into sleep...")
        self.assertTrue(has_condition(self.ysmay, self.sleeping))

    def wake(self) -> None:
        result = self.web(self.ysmay, "wake")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertFalse(has_condition(self.ysmay, self.sleeping))

    def test_the_first_sleep_of_a_day_wipes_her_fatigue_and_the_second_only_sleeps(self) -> None:
        self.tire(physical=80, social=45, mental=20)

        self.sleep()

        self.assertEqual(self.fatigue(), (0, 0, 0))
        self.wake()

        # That evening she is tired again and sleeps again: she sleeps, and wakes as tired.
        self.at(MORNING + timedelta(hours=14))
        self.tire(physical=30, social=10, mental=5)
        self.sleep()
        self.assertEqual(self.fatigue(), (30, 10, 5))
        self.wake()

        # Past midnight it is a new in-character day.
        self.at(MORNING + timedelta(hours=19))
        self.sleep()
        self.assertEqual(self.fatigue(), (0, 0, 0))

    def test_sleep_on_telnet_wipes_too(self) -> None:
        self.tire(physical=80)

        self.assertIn("You drift into sleep...", self.telnet(self.ysmay, "sleep"))

        self.assertEqual(self.fatigue(), (0, 0, 0))

    def test_a_sleep_in_a_fight_wipes_nothing(self) -> None:
        self.tire(physical=80, social=45, mental=20)
        fight = CombatParticipantFactory(character_sheet=self.sheet)

        self.sleep()

        self.assertEqual(self.fatigue(), (80, 45, 20))
        self.wake()

        # The fight over, the day's first wipe is still hers.
        fight.delete()
        self.sleep()
        self.assertEqual(self.fatigue(), (0, 0, 0))

    def test_a_clock_staff_set_back_does_not_hold_the_next_days_wipe(self) -> None:
        self.sleep()
        self.wake()
        self.tire(physical=30)

        self.at(MORNING - timedelta(days=40))
        self.sleep()

        self.assertEqual(self.fatigue(), (0, 0, 0))

    def test_with_no_clock_there_is_no_day_and_no_wipe(self) -> None:
        self.stop_keeping_time()
        self.tire(physical=80)

        self.sleep()

        self.assertEqual(self.fatigue(), (80, 0, 0))

    def test_with_woe_a_sleep_restores_no_mental_fatigue(self) -> None:
        self.dismay_at("Woe", 95)
        self.tire(physical=80, social=45, mental=20)

        self.sleep()

        self.assertEqual(self.fatigue(), (0, 0, 20))


class RestAsOftenAsSheCanPay(_YsmayAtHome):
    def rest(self) -> object:
        return self.web(self.ysmay, "rest").detail

    def test_rest_twice_is_two_wipes_and_fifty_action_points(self) -> None:
        self.tire(physical=80, social=45, mental=20)

        first = self.rest()

        self.assertTrue(first.success, first.message)
        self.assertEqual(first.message, "You rest and feel refreshed.")
        self.assertEqual(self.fatigue(), (0, 0, 0))
        self.assertEqual(self.action_points(), 35)
        # A Rest "no longer gives a larger capacity the next day" (ruling 60).
        self.assertEqual(
            get_fatigue_capacities(self.sheet), {"physical": 100, "social": 100, "mental": 100}
        )

        # No daily limit: tired again, she rests again at once.
        self.tire(physical=30, social=10, mental=5)
        second = self.rest()

        self.assertTrue(second.success, second.message)
        self.assertEqual(self.fatigue(), (0, 0, 0))
        self.assertEqual(self.action_points(), 10)

        # Ten points do not buy a third, and nothing is wiped.
        self.tire(physical=30)
        third = self.rest()

        self.assertFalse(third.success)
        self.assertEqual(third.message, "Not enough action points. Resting costs 25 AP.")
        self.assertEqual(self.fatigue(), (30, 0, 0))
        self.assertEqual(self.action_points(), 10)

    def test_the_status_panels_rest_button_charges_the_cost_staff_set(self) -> None:
        FatigueConfig.objects.update_or_create(pk=1, defaults={"rest_ap_cost": 40})
        self.tire(physical=80, social=45, mental=20)
        browser = self.api(self.account_of(self.ysmay))

        first = browser.post("/api/fatigue/rest/")

        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["detail"], "You rest and feel refreshed.")
        self.assertEqual(self.fatigue(), (0, 0, 0))
        self.assertEqual(self.action_points(), 20)

        self.tire(physical=30)
        second = browser.post("/api/fatigue/rest/")

        self.assertEqual(second.status_code, 400)
        self.assertEqual(second.data["detail"], "Not enough action points. Resting costs 40 AP.")
        self.assertEqual(self.fatigue(), (30, 0, 0))
        self.assertEqual(self.action_points(), 20)

    def test_a_rest_does_not_use_up_the_days_sleep(self) -> None:
        self.tire(physical=80)
        self.assertTrue(self.rest().success)
        self.tire(physical=30)

        result = self.web(self.ysmay, "sleep")

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.fatigue(), (0, 0, 0))

    def test_alas_leaves_a_quarter_of_her_mental_fatigue_after_a_rest(self) -> None:
        self.dismay_at("Alas", 12)
        self.tire(physical=40, social=40, mental=40)

        self.assertTrue(self.rest().success)

        self.assertEqual(self.fatigue(), (0, 0, 10))

    def test_rest_is_for_home(self) -> None:
        self.tire(physical=80)
        self.ysmay.location = self.make_room("The Market")
        self.ysmay.save()

        told = self.telnet(self.ysmay, "rest")

        self.assertIn("You can only rest at home.", told)
        self.assertEqual(self.fatigue(), (80, 0, 0))
        self.assertEqual(self.action_points(), 60)
