"""Module tests for how fatigue comes back (#5381 step 6): the regain, Sleep and Rest.

The rules these read from, in the owner's words and the confirmed calls:

    56. "Every 8 in-character hours a character regains 30% of capacity."
    57. "Sleep is free. The first sleep of an in-character day wipes all fatigue. Sleeping
        again that day only leaves the character unconscious until they wake."
    60. "Rest costs 25 action points and wipes all fatigue. It has no daily limit. It no
        longer gives a larger capacity the next day."
    66. "While the condition is on a character, the character regains 25%, 50% or 100%
        less mental fatigue. That covers the 8-hour regain, Sleep and Rest."
    99. "The game stores the in-character date of a character's last Sleep wipe."
    106. "The Sleep wipe does not happen in a fight."

Every expected number is worked from those sentences. A character here has a stamina, a
composure and a stability of 100: 10 points of each stat, 10 capacity for each point, so
100 capacity in every pool and a regain of 30.

Dismay is authored content, so a test writes the rows staff would: three levels, each
carrying a percent on the mental pool's regain target. Nothing in the code names Dismay.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings

from actions.constants import ActionCategory
from actions.definitions.dreams import SleepAction
from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CombatParticipantFactory
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionTemplate
from world.conditions.services import has_condition
from world.fatigue.models import FatiguePool
from world.fatigue.services import (
    fatigue_regain_percent,
    get_or_create_fatigue_pool,
    recovered_fatigue,
    regain_fatigue,
    rest,
    wipe_fatigue,
    wipe_fatigue_on_sleep,
)
from world.fatigue.tests import setup_stat
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock
from world.mechanics.constants import FATIGUE_POOL_TARGET_NAMES, FATIGUE_REGAIN_CATEGORY_NAME
from world.mechanics.test_helpers import grant_lever, lever_target
from world.traits.models import TraitCategory
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.seeds import ensure_foundational_capabilities, ensure_sleeping_condition

MORNING = datetime(1012, 3, 14, 6, 0, tzinfo=UTC)


class RecoveryCase(TestCase):
    """One character with 100 capacity in every pool."""

    def setUp(self) -> None:
        FatiguePool.flush_instance_cache()
        ActionPointPool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        setup_stat(self.character, "stamina", 100, TraitCategory.PHYSICAL)
        setup_stat(self.character, "composure", 100, TraitCategory.SOCIAL)
        setup_stat(self.character, "stability", 100, TraitCategory.MENTAL)

    def tire(self, *, physical: int = 0, social: int = 0, mental: int = 0) -> None:
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = physical
        pool.social_current = social
        pool.mental_current = mental
        pool.save()

    def fatigue(self) -> tuple[int, int, int]:
        """The character's (physical, social, mental) fatigue."""
        pool = FatiguePool.objects.get(character_sheet=self.sheet)
        pool.refresh_from_db()
        return (pool.physical_current, pool.social_current, pool.mental_current)

    def author_dismay(self) -> tuple[ConditionTemplate, list]:
        """Dismay as staff author it: Alas, Alack and Woe cut mental regain by 25, 50, 100."""
        dismay = ConditionTemplateFactory(name="Dismay")
        mental_regain = lever_target(FATIGUE_REGAIN_CATEGORY_NAME, ActionCategory.MENTAL)
        levels = []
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
            levels.append(level)
        return dismay, levels

    def give_dismay(self, level_index: int, points: int) -> None:
        dismay, levels = self.author_dismay()
        ConditionInstanceFactory(
            target=self.character,
            condition=dismay,
            current_stage=levels[level_index],
            severity=points,
        )


class ThePoolNames(TestCase):
    def test_a_pools_lever_target_is_named_for_the_pool(self) -> None:
        """The names spelled in the mechanics constants are the fatigue pools' own."""
        assert set(FATIGUE_POOL_TARGET_NAMES) == {category.value for category in ActionCategory}


class TheArithmetic(TestCase):
    """``recovered_fatigue(amount, percent, current)``."""

    def test_nothing_authored_gives_the_amount(self) -> None:
        assert recovered_fatigue(30, 0, 100) == 30

    def test_a_cut_takes_its_share(self) -> None:
        assert recovered_fatigue(30, -25, 100) == 22
        assert recovered_fatigue(30, -50, 100) == 15

    def test_a_cut_of_all_of_it_gives_nothing(self) -> None:
        assert recovered_fatigue(30, -100, 100) == 0

    def test_a_cut_past_all_of_it_never_adds_fatigue(self) -> None:
        assert recovered_fatigue(30, -250, 100) == 0

    def test_never_more_than_the_pool_holds(self) -> None:
        assert recovered_fatigue(30, 0, 12) == 12
        assert recovered_fatigue(30, 300, 50) == 50


class TheRegain(RecoveryCase):
    def test_thirty_percent_of_capacity_comes_back(self) -> None:
        self.tire(physical=80, social=80, mental=80)

        assert regain_fatigue(self.sheet) == {"physical": 30, "social": 30, "mental": 30}

        assert self.fatigue() == (50, 50, 50)

    def test_alas_cuts_the_mental_regain_by_a_quarter(self) -> None:
        """30 less 25 percent is 22.5, and the part of a point is dropped: 22."""
        self.give_dismay(0, 12)
        self.tire(physical=80, social=80, mental=80)

        regain_fatigue(self.sheet)

        assert self.fatigue() == (50, 50, 58)

    def test_alack_halves_the_mental_regain(self) -> None:
        self.give_dismay(1, 35)
        self.tire(physical=80, social=80, mental=80)

        regain_fatigue(self.sheet)

        assert self.fatigue() == (50, 50, 65)

    def test_woe_stops_the_mental_regain(self) -> None:
        self.give_dismay(2, 95)
        self.tire(physical=80, social=80, mental=80)

        regain_fatigue(self.sheet)

        assert self.fatigue() == (50, 50, 80)

    def test_a_card_and_a_condition_add_their_percentages(self) -> None:
        """A card at -25 on mental regain with Alas's -25 is -50: 15 of the 30."""
        self.give_dismay(0, 12)
        grant_lever(self.sheet, FATIGUE_REGAIN_CATEGORY_NAME, ActionCategory.MENTAL, -25)
        self.tire(mental=80)

        assert fatigue_regain_percent(self.sheet, ActionCategory.MENTAL) == -50
        regain_fatigue(self.sheet)

        assert self.fatigue() == (0, 0, 65)

    def test_a_card_can_raise_one_pools_regain(self) -> None:
        """A card at +50 on physical regain gets 45 back, and the other pools 30."""
        grant_lever(self.sheet, FATIGUE_REGAIN_CATEGORY_NAME, ActionCategory.PHYSICAL, 50)
        self.tire(physical=80, social=80)

        regain_fatigue(self.sheet)

        assert self.fatigue() == (35, 50, 0)

    def test_a_cut_past_all_of_it_leaves_fatigue_as_it_was(self) -> None:
        """Woe's -100 and a card's -50 make -150: nothing back, and nothing added."""
        self.give_dismay(2, 95)
        grant_lever(self.sheet, FATIGUE_REGAIN_CATEGORY_NAME, ActionCategory.MENTAL, -50)
        self.tire(mental=80)

        assert regain_fatigue(self.sheet) == {}

        assert self.fatigue() == (0, 0, 80)

    def test_with_no_target_authored_nothing_changes_the_regain(self) -> None:
        assert fatigue_regain_percent(self.sheet, ActionCategory.MENTAL) == 0

    def test_a_condition_with_no_regain_row_changes_nothing(self) -> None:
        """Only a condition that carries a row on the regain target slows the regain."""
        lever_target(FATIGUE_REGAIN_CATEGORY_NAME, ActionCategory.MENTAL)
        ConditionInstanceFactory(target=self.character, condition=ConditionTemplateFactory())
        self.tire(mental=80)

        regain_fatigue(self.sheet)

        assert self.fatigue() == (0, 0, 50)


class TheWipe(RecoveryCase):
    def test_alas_leaves_a_quarter_of_the_mental_fatigue(self) -> None:
        """Ruling 66 covers Sleep and Rest: 40 mental fatigue, 30 back, 10 left."""
        self.give_dismay(0, 12)
        self.tire(physical=40, social=40, mental=40)

        assert wipe_fatigue(self.sheet) == {"physical": 40, "social": 40, "mental": 30}

        assert self.fatigue() == (0, 0, 10)

    def test_alack_leaves_half(self) -> None:
        self.give_dismay(1, 35)
        self.tire(physical=40, social=40, mental=40)

        wipe_fatigue(self.sheet)

        assert self.fatigue() == (0, 0, 20)

    def test_woe_leaves_all_of_it(self) -> None:
        """With Woe a wipe restores no mental fatigue."""
        self.give_dismay(2, 95)
        self.tire(physical=40, social=40, mental=40)

        wipe_fatigue(self.sheet)

        assert self.fatigue() == (0, 0, 40)

    def test_fatigue_past_capacity_is_wiped_too(self) -> None:
        self.tire(physical=250)

        wipe_fatigue(self.sheet)

        assert self.fatigue() == (0, 0, 0)

    def test_rest_wipes_with_the_same_cut(self) -> None:
        self.give_dismay(1, 35)
        self.tire(physical=40, mental=40)
        ActionPointPool.objects.create(character=self.sheet, current=200, maximum=200)

        assert rest(self.sheet).success is True

        assert self.fatigue() == (0, 0, 20)


class TheSleepWipe(RecoveryCase):
    """``wipe_fatigue_on_sleep``: once on each in-character date, and never in a fight."""

    def setUp(self) -> None:
        super().setUp()
        GameClock.flush_instance_cache()
        GameClock.objects.flush_singleton_cache()
        self.addCleanup(GameClock.objects.flush_singleton_cache)
        self.clock = GameClockFactory(anchor_ic_time=MORNING, paused=True)

    def at(self, ic_time: datetime) -> None:
        self.clock.anchor_ic_time = ic_time
        self.clock.save()

    def test_the_first_sleep_of_a_day_wipes_all_fatigue(self) -> None:
        self.tire(physical=40, social=30, mental=20)

        assert wipe_fatigue_on_sleep(self.sheet) is True

        assert self.fatigue() == (0, 0, 0)
        pool = FatiguePool.objects.get(character_sheet=self.sheet)
        assert pool.last_sleep_wipe_ic_date == MORNING.date()

    def test_a_second_sleep_that_day_wipes_nothing(self) -> None:
        self.tire(physical=40)
        wipe_fatigue_on_sleep(self.sheet)
        self.tire(physical=25)
        self.at(MORNING + timedelta(hours=14))

        assert wipe_fatigue_on_sleep(self.sheet) is False

        assert self.fatigue() == (25, 0, 0)

    def test_the_next_in_character_day_wipes_again(self) -> None:
        self.tire(physical=40)
        wipe_fatigue_on_sleep(self.sheet)
        self.tire(physical=25)
        # 23:00 the same day to 00:30 the next: a new in-character date.
        self.at(MORNING + timedelta(hours=18, minutes=30))

        assert wipe_fatigue_on_sleep(self.sheet) is True

        assert self.fatigue() == (0, 0, 0)

    def test_a_sleep_in_a_fight_wipes_nothing_and_keeps_the_days_wipe(self) -> None:
        self.tire(physical=40)
        participant = CombatParticipantFactory(character_sheet=self.sheet)

        assert wipe_fatigue_on_sleep(self.sheet) is False
        assert self.fatigue() == (40, 0, 0)
        pool = FatiguePool.objects.get(character_sheet=self.sheet)
        assert pool.last_sleep_wipe_ic_date is None

        # The fight ends; the same day's first wipe is still hers.
        participant.delete()
        assert wipe_fatigue_on_sleep(self.sheet) is True
        assert self.fatigue() == (0, 0, 0)

    def test_dismay_cuts_the_sleep_wipe(self) -> None:
        """Ruling 66: with Woe a Sleep restores no mental fatigue."""
        self.give_dismay(2, 95)
        self.tire(physical=40, mental=40)

        assert wipe_fatigue_on_sleep(self.sheet) is True

        assert self.fatigue() == (0, 0, 40)

    def test_a_rest_does_not_use_up_the_days_sleep(self) -> None:
        ActionPointPool.objects.create(character=self.sheet, current=200, maximum=200)
        self.tire(physical=40)
        rest(self.sheet)
        self.tire(physical=25)

        assert wipe_fatigue_on_sleep(self.sheet) is True

        assert self.fatigue() == (0, 0, 0)

    def test_a_clock_set_back_does_not_hold_the_wipe(self) -> None:
        """The stored date is compared for difference: an earlier date is a new day."""
        wipe_fatigue_on_sleep(self.sheet)
        self.tire(physical=25)
        self.at(MORNING - timedelta(days=40))

        assert wipe_fatigue_on_sleep(self.sheet) is True

        assert self.fatigue() == (0, 0, 0)

    def test_with_no_clock_there_is_no_day_and_no_wipe(self) -> None:
        self.clock.delete()
        GameClock.objects.flush_singleton_cache()
        self.tire(physical=40)

        assert wipe_fatigue_on_sleep(self.sheet) is False

        assert self.fatigue() == (40, 0, 0)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SleepTheAction(RecoveryCase):
    """``SleepAction`` through ``run``: it sleeps every time and wipes once a day."""

    def setUp(self) -> None:
        super().setUp()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        GameClock.flush_instance_cache()
        GameClock.objects.flush_singleton_cache()
        self.addCleanup(GameClock.objects.flush_singleton_cache)
        self.clock = GameClockFactory(anchor_ic_time=MORNING, paused=True)

    def test_sleep_wipes_then_only_sleeps(self) -> None:
        sleeping = ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        self.tire(physical=40, social=30, mental=20)

        first = SleepAction().run(self.character)

        assert first.success
        assert first.message == "You drift into sleep..."
        assert has_condition(self.character, sleeping)
        assert self.fatigue() == (0, 0, 0)

        self.tire(physical=25)
        second = SleepAction().run(self.character)

        assert second.success
        assert has_condition(self.character, sleeping)
        assert self.fatigue() == (25, 0, 0)

    def test_a_sleep_that_does_not_land_wipes_nothing(self) -> None:
        """Something keeps her awake: the Sleeping condition is prevented, so no wipe is
        given and the day's wipe is still hers."""
        self.tire(physical=40)

        with patch("world.conditions.services.apply_condition"):
            SleepAction().run(self.character)

        assert self.fatigue() == (40, 0, 0)
        pool = FatiguePool.objects.get(character_sheet=self.sheet)
        assert pool.last_sleep_wipe_ic_date is None
