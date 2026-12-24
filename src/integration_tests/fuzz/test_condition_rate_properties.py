"""Fuzz: how fast a condition builds and fades on one person, and when its time runs out.

The arithmetic of a card's percent is ``test_condition_percent_properties``. This module
states where it applies (#5381, #5579, ``docs/systems/conditions.md``, "A card's percent on a
condition"): percents from several cards add; the lever "names its condition by a link", so a
renamed condition keeps it and a card for another condition does nothing; a gain that mirrors
another counter is exact; only the daily fade reads the fade rate; a penalty's percent never
touches a bonus; a bearer with no sheet has no cards.

The daily job (``decay_all_conditions_tick``) takes ``passive_decay_per_day``, skips a bearer
in an engagement when the condition says so, and leaves a condition above
``passive_decay_max_severity`` alone.

Time on the calendar (#2537): "real_duration = ic_duration / time_ratio". Rounds left when a
fight ends become ``settled_seconds_per_round`` each (#4120, ADR-4120), a settled effect deals
"one tick per run", and "health stays strictly above the knockout floor".
"""

from __future__ import annotations

from datetime import timedelta
from fractions import Fraction
import math
from unittest.mock import patch

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from flows.constants import EventName
from flows.emit import emit_event
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.conditions.constants import DurationType, StackBehavior
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionDamageOverTimeFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.intoxication_service import imbibe
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    bulk_apply_conditions,
    condition_contributions,
    decay_all_conditions_tick,
    decay_condition_severity,
    get_active_conditions,
    get_check_modifier,
    get_condition_control_percent_modifier,
    get_settle_config,
    opponent_condition_opposition,
    settle_round_effects,
    settled_effects_tick,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import BulkConditionApplication
from world.game_clock.models import GameClock
from world.mechanics.constants import (
    CONDITION_CONTROL_PERCENT_CATEGORY_NAME as CONTROL,
    CONDITION_FADE_PERCENT_CATEGORY_NAME as FADE,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME as BUILD,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME as PENALTY,
)
from world.mechanics.factories import (
    CharacterEngagementFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.mechanics.test_helpers import condition_percent_target, grant_condition_percent
from world.vitals.factories import CharacterVitalsFactory

#: Each example builds its own people and rows, so half the usual number are drawn; the
#: written examples pin the boundaries.
FEWER = settings(max_examples=25)

#: What her cards on one condition say, one number a card.
cards = st.lists(st.sampled_from((-150, -100, -50, -25, 25, 50, 100)), max_size=3)


def _at_rate(amount: int, percents: list[int]) -> int:
    """``amount`` after every card: their sum first, the share rounded up, never below 0."""
    return max(0, math.ceil(Fraction(amount * (100 + sum(percents)), 100)))


def _condition(name: str | None = None, **fields: object) -> ConditionTemplate:
    if name is not None:
        fields["name"] = name
    return ConditionTemplateFactory(
        **{
            "default_duration_type": DurationType.UNTIL_CURED,
            "default_duration_value": 0,
            **fields,
        }
    )


def _card_holder(
    category: str, condition: ConditionTemplate, percents: list[int]
) -> CharacterSheet:
    """Someone with these cards on ``condition``, and a strong one on some other condition.

    The condition is then renamed, and a target that only shares its old name is authored:
    neither may matter, because a lever is a link.
    """
    sheet = CharacterSheetFactory()
    condition_percent_target(category, condition)
    for percent in percents:
        grant_condition_percent(sheet, category, condition, percent)
    grant_condition_percent(sheet, category, ConditionTemplateFactory(), 100)
    ModifierTargetFactory(category=ModifierCategoryFactory(name=category), name=condition.name)
    condition.name = f"{condition.name}, renamed"
    condition.save()
    return sheet


class HowFastItBuilds(HypothesisTestCase):
    @FEWER
    @given(
        percents=cards,
        gain=st.integers(1, 40),
        seam=st.sampled_from(("one", "batch", "dose", "mirror")),
    )
    @example(percents=[100], gain=3, seam="one")
    @example(percents=[-100], gain=5, seam="one")
    @example(percents=[-100, 50], gain=4, seam="batch")
    @example(percents=[-50], gain=1, seam="one")
    @example(percents=[-100], gain=2, seam="dose")
    @example(percents=[-100], gain=3, seam="mirror")
    @example(percents=[], gain=3, seam="one")
    def test_what_lands_first(self, percents: list[int], gain: int, seam: str) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(BUILD, condition, percents).character

        if seam == "one":
            landed = apply_condition(character, condition, severity=gain).success
        elif seam == "mirror":  # a severity that mirrors another counter lands as it is
            landed = apply_condition(
                character, condition, severity=gain, apply_build_rate=False
            ).success
        elif seam == "batch":
            (result,) = bulk_apply_conditions(
                [BulkConditionApplication(character, condition, severity=gain)]
            )
            landed = result.success
        else:
            landed = imbibe(character, potency=gain, condition_template=condition).applied

        built = gain if seam == "mirror" else _at_rate(gain, percents)
        self.assertEqual(landed, built > 0)
        rows = ConditionInstance.objects.filter(target=character, condition=condition)
        self.assertEqual(list(rows.values_list("severity", flat=True)), [built] if built else [])

    @FEWER
    @given(
        percents=cards,
        held=st.integers(1, 40),
        gain=st.integers(1, 40),
        how=st.sampled_from(("gain", "dose", "mirror", "ease")),
    )
    @example(percents=[100], held=2, gain=3, how="gain")
    @example(percents=[-100], held=2, gain=5, how="gain")
    @example(percents=[100], held=4, gain=2, how="dose")
    @example(percents=[100], held=2, gain=3, how="mirror")
    @example(percents=[100], held=6, gain=2, how="ease")
    def test_what_a_held_one_gains(
        self, percents: list[int], held: int, gain: int, how: str
    ) -> None:
        """Only a gain is scaled: a mirrored counter and an easing move by their own amount."""
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(BUILD, condition, percents).character
        instance = ConditionInstanceFactory(target=character, condition=condition, severity=held)

        if how == "gain":
            advance_condition_severity(instance, gain)
        elif how == "dose":
            imbibe(character, potency=gain, condition_template=condition)
        elif how == "mirror":
            advance_condition_severity(instance, gain, apply_build_rate=False)
        else:
            decay_condition_severity(instance, gain)

        after = {"mirror": held + gain, "ease": max(0, held - gain)}.get(
            how, held + _at_rate(gain, percents)
        )
        row = ConditionInstance.objects.filter(pk=instance.pk)
        self.assertEqual(row.values_list("severity", flat=True)[0], after)

    @FEWER
    @given(gain=st.integers(1, 40))
    def test_a_thing_with_no_sheet_takes_it_in_full(self, gain: int) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        condition_percent_target(BUILD, condition)
        thing = ObjectDBFactory(db_key="a thing with no sheet")

        self.assertEqual(apply_condition(thing, condition, severity=gain).instance.severity, gain)


class HowMuchControlItCosts(HypothesisTestCase):
    @FEWER
    @given(percents=cards)
    @example(percents=[100])
    @example(percents=[100, 25])
    def test_her_cards_add_up_on_the_condition_they_name(self, percents: list[int]) -> None:
        """No game rule spends this percent yet; ``world.mechanics.constants`` says so."""
        forget_rolled_back_rows()
        condition = _condition()
        sheet = _card_holder(CONTROL, condition, percents)

        read = get_condition_control_percent_modifier(sheet, condition)

        self.assertEqual(read, sum(percents))


class HowHardItPenalises(HypothesisTestCase):
    @FEWER
    @given(
        percents=st.lists(st.sampled_from((-150, -100, -50, 50, 100)), max_size=3),
        half=st.integers(-15, 15),
    )
    @example(percents=[-50], half=-5)
    @example(percents=[100], half=-5)
    @example(percents=[-100, -50], half=-5)
    @example(percents=[-50], half=5)
    @example(percents=[], half=-5)
    def test_a_card_scales_a_penalty_and_never_a_bonus(
        self, percents: list[int], half: int
    ) -> None:
        forget_rolled_back_rows()
        condition, check = _condition(), CheckTypeFactory()
        value = 2 * half
        ConditionCheckModifierFactory(condition=condition, check_type=check, modifier_value=value)
        sheet = _card_holder(PENALTY, condition, percents)
        body = ObjectDBFactory(db_key="an opponent with no sheet")
        for target in (sheet.character, body):
            ConditionInstanceFactory(target=target, condition=condition)

        left = -_at_rate(-value, percents) if value < 0 else value
        self.assertEqual(get_check_modifier(sheet, check).total_modifier, left)
        # The line her roll shows says the scaled number too.
        self.assertEqual(sum(row.value for row in condition_contributions(sheet, check)), left)
        self.assertEqual(opponent_condition_opposition(body, check), value)


class TheDailyFade(HypothesisTestCase):
    @FEWER
    @given(
        per_day=st.integers(0, 12),
        severity=st.integers(1, 30),
        most=st.none() | st.integers(1, 30),
        blocked=st.booleans(),
        engaged=st.booleans(),
        percents=cards,
    )
    @example(per_day=1, severity=3, most=None, blocked=False, engaged=False, percents=[-100])
    @example(per_day=10, severity=30, most=None, blocked=False, engaged=False, percents=[100])
    @example(per_day=10, severity=30, most=None, blocked=False, engaged=True, percents=[-100, 50])
    @example(per_day=1, severity=3, most=None, blocked=True, engaged=True, percents=[])
    @example(per_day=1, severity=6, most=5, blocked=False, engaged=False, percents=[])
    @example(per_day=0, severity=3, most=None, blocked=False, engaged=False, percents=[100])
    def test_one_day_takes_its_amount_unless_the_condition_or_a_card_says_no(  # noqa: PLR0913
        self,
        per_day: int,
        severity: int,
        most: int | None,
        blocked: bool,
        engaged: bool,
        percents: list[int],
    ) -> None:
        forget_rolled_back_rows()
        condition = _condition(
            passive_decay_per_day=per_day,
            passive_decay_max_severity=most,
            passive_decay_blocked_in_engagement=blocked,
        )
        sheet = _card_holder(FADE, condition, percents)
        # A build rate card on the same condition does not slow its fade.
        grant_condition_percent(sheet, BUILD, condition, -100)
        if engaged:
            CharacterEngagementFactory(character=sheet)
        hers = ConditionInstanceFactory(
            target=sheet.character, condition=condition, severity=severity
        )
        statues = ConditionInstanceFactory(
            target=ObjectDBFactory(db_key="A statue"), condition=condition, severity=severity
        )

        summary = decay_all_conditions_tick()

        too_deep = most is not None and severity > most
        fade = _at_rate(per_day, percents)
        held_back = (blocked and engaged) or too_deep
        after = severity if held_back else max(0, severity - fade)
        plain = severity if too_deep else max(0, severity - per_day)
        for instance, expected in ((hers, after), (statues, plain)):
            row = ConditionInstance.objects.filter(pk=instance.pk)
            self.assertEqual(row.values_list("severity", flat=True)[0], expected)
        self.assertEqual(summary.examined, 2 if per_day else 0)
        self.assertEqual(summary.ticked, (after < severity) + (plain < severity))


RATIOS = (1.0, 3.0, 6.0)
A_MOMENT = timedelta(seconds=30)


class TimeOnTheCalendar(HypothesisTestCase):
    def _clock(self, ratio: float) -> None:
        GameClock.flush_instance_cache(force=True)
        GameClock.objects.all().delete()
        now = timezone.now()
        GameClock.objects.create(anchor_real_time=now, anchor_ic_time=now, time_ratio=ratio)

    @FEWER
    @given(hours=st.integers(0, 96), ratio=st.none() | st.sampled_from(RATIOS))
    @example(hours=24, ratio=3.0)
    @example(hours=0, ratio=3.0)
    @example(hours=24, ratio=None)
    def test_in_game_hours_end_on_the_game_clock(self, hours: int, ratio: float | None) -> None:
        """24 in-game hours at 3 to 1 are 8 real ones; with no clock or no hours it stays."""
        forget_rolled_back_rows()
        GameClock.objects.all().delete()
        if ratio is not None:
            self._clock(ratio)
        curse = _condition(
            default_duration_type=DurationType.INGAME_TIME, default_duration_value=hours
        )
        character = CharacterSheetFactory().character

        held = apply_condition(character, curse).instance

        if ratio is None or not hours:
            self.assertIsNone(held.expires_at)
            return
        lasts = timedelta(hours=hours) / ratio
        self.assertAlmostEqual(held.expires_at, timezone.now() + lasts, delta=A_MOMENT)
        # Landing again starts its time over.
        held.expires_at -= lasts / 2
        held.save(update_fields=["expires_at"])
        apply_condition(character, curse)
        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertAlmostEqual(held.expires_at, timezone.now() + lasts, delta=A_MOMENT)

    @FEWER
    @given(
        kind=st.sampled_from((DurationType.INGAME_TIME, DurationType.UNTIL_CURED)),
        minutes=st.none() | st.integers(-600, 600).filter(bool),
    )
    @example(kind=DurationType.INGAME_TIME, minutes=-60)
    @example(kind=DurationType.UNTIL_CURED, minutes=-60)
    def test_a_read_after_its_hour_finds_it_gone(self, kind: str, minutes: int | None) -> None:
        """Only an in-game-time condition ends so: the wake deadline of an unconscious
        person uses the same field and is the wake system's own to act on (#2287)."""
        forget_rolled_back_rows()
        until = timezone.now() + timedelta(minutes=minutes) if minutes else None
        held = ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=_condition(default_duration_type=kind),
            expires_at=until,
        )

        ended = kind == DurationType.INGAME_TIME and minutes is not None and minutes < 0
        # Nothing takes it off until somebody reads.
        self.assertTrue(ConditionInstance.objects.filter(pk=held.pk).exists())
        self.assertEqual(list(get_active_conditions(held.target)), [] if ended else [held])
        self.assertEqual(ConditionInstance.objects.filter(pk=held.pk).exists(), not ended)


KNOCKOUT_SHARE = Fraction(20, 100)


class AfterTheFight(HypothesisTestCase):
    """A round-counted condition outlives its fight and runs on in real time."""

    @FEWER
    @given(
        rounds=st.integers(0, 6),
        kind=st.sampled_from((DurationType.ROUNDS, DurationType.SCENE)),
        behavior=st.sampled_from((StackBehavior.INTENSITY, StackBehavior.DURATION)),
        again=st.integers(1, 6),
    )
    @example(rounds=4, kind="rounds", behavior="intensity", again=6)
    @example(rounds=4, kind="rounds", behavior="duration", again=5)
    @example(rounds=0, kind="rounds", behavior="intensity", again=1)
    def test_rounds_left_become_minutes_and_landing_again_brings_rounds_back(
        self, rounds: int, kind: str, behavior: str, again: int
    ) -> None:
        forget_rolled_back_rows()
        stacks = behavior == StackBehavior.DURATION
        condition = _condition(
            default_duration_type=kind,
            default_duration_value=3,
            stack_behavior=behavior,
            max_stacks=3 if stacks else 1,
        )
        character = CharacterSheetFactory().character
        counted = kind == DurationType.ROUNDS
        held = ConditionInstanceFactory(
            target=character, condition=condition, rounds_remaining=rounds if counted else None
        )
        seconds = get_settle_config().settled_seconds_per_round

        settled = settle_round_effects([character])

        self.assertEqual(settled, [held] if counted else [])
        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertIsNone(held.rounds_remaining)
        if not counted:
            self.assertIsNone(held.expires_at)
            return
        ends = held.expires_at
        self.assertAlmostEqual(
            ends, timezone.now() + timedelta(seconds=rounds * seconds), delta=A_MOMENT
        )
        self.assertEqual(settle_round_effects([character]), [])
        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertEqual(held.expires_at, ends)
        held.lapse_warned_at = timezone.now()
        held.save(update_fields=["lapse_warned_at"])

        apply_condition(character, condition, duration_rounds=again)

        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertEqual((held.rounds_remaining, held.expires_at), (again, None))
        self.assertEqual((held.last_settled_tick_at, held.lapse_warned_at), (None, None))
        settled_effects_tick()
        self.assertTrue(ConditionInstance.objects.filter(pk=held.pk).exists())

    @FEWER
    @given(
        damage=st.integers(0, 200),
        since=st.integers(0, 1500),
        left=st.integers(-600, 3000).filter(lambda left: left < 0 or left > 60),
        converted=st.booleans(),
    )
    @example(damage=10, since=301, left=3000, converted=True)
    @example(damage=10_000, since=301, left=3000, converted=True)
    @example(damage=10, since=10, left=3000, converted=True)
    @example(damage=10, since=301, left=-5, converted=True)
    @example(damage=10, since=301, left=3000, converted=False)
    def test_a_settled_poison_ticks_once_a_period_and_never_fells_her(
        self, damage: int, since: int, left: int, converted: bool
    ) -> None:
        forget_rolled_back_rows()
        seconds = get_settle_config().settled_seconds_per_round
        condition = _condition(default_duration_type=DurationType.ROUNDS)
        if damage:
            ConditionDamageOverTimeFactory(condition=condition, base_damage=damage)
        sheet = CharacterSheetFactory()
        vitals = CharacterVitalsFactory(character_sheet=sheet, health=100, max_health=100)
        now = timezone.now()
        ticked = now - timedelta(seconds=since)
        held = ConditionInstanceFactory(
            target=sheet.character,
            condition=condition,
            rounds_remaining=None if converted else 3,
            expires_at=now + timedelta(seconds=left) if converted else None,
            last_settled_tick_at=ticked if converted else None,
        )

        sheet.character.location = RoomProfileFactory().objectdb

        with patch("world.conditions.services.emit_event", side_effect=emit_event) as emitted:
            summary = settled_effects_tick()

        runs_out = converted and left < 0
        due = converted and not runs_out and since >= seconds
        floor = int(100 * KNOCKOUT_SHARE) + 1
        vitals.refresh_from_db()
        self.assertEqual(vitals.health, max(floor, 100 - damage) if due else 100)
        self.assertEqual(ConditionInstance.objects.filter(pk=held.pk).exists(), not runs_out)
        # It ends as any removal does, so whatever waits on the ending hears of it.
        heard = [call.args[0] for call in emitted.call_args_list]
        self.assertEqual(heard.count(EventName.CONDITION_REMOVED), int(runs_out))
        self.assertEqual(
            (summary.removed, summary.ticked), (int(runs_out), int(due and damage > 0))
        )
        if due:
            # Later runs catch up, one period at a time.
            held = ConditionInstance.objects.get(pk=held.pk)
            self.assertEqual(held.last_settled_tick_at, ticked + timedelta(seconds=seconds))
