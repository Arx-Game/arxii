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
from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from flows.constants import EventName
from flows.emit import emit_event
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.test_helpers import set_size_worths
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
    get_condition_build_rate_percent_modifier,
    get_condition_control_percent_modifier,
    get_condition_fade_percent_modifier,
    get_condition_penalty_percent_modifier,
    opponent_condition_opposition,
    settle_round_effects,
    settled_effects_tick,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import ApplyConditionResult, BulkConditionApplication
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
from world.mechanics.test_helpers import (
    condition_percent_target,
    grant_condition_percent,
    grant_lever,
)
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals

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


#: Who reads a card's percent on a condition, by the category the card is in.
READERS = {
    BUILD: get_condition_build_rate_percent_modifier,
    CONTROL: get_condition_control_percent_modifier,
    FADE: get_condition_fade_percent_modifier,
    PENALTY: get_condition_penalty_percent_modifier,
}


def _read(sheet: CharacterSheet, condition: ConditionTemplate) -> dict[str, int]:
    return {category: reader(sheet, condition) for category, reader in READERS.items()}


def _severity(instance: ConditionInstance) -> int:
    """The severity the database holds."""
    return ConditionInstance.objects.values_list("severity", flat=True).get(pk=instance.pk)


class WhichCardsCount(HypothesisTestCase):
    """No game rule spends the control percent yet; ``world.mechanics.constants`` says so."""

    @FEWER
    @given(category=st.sampled_from(sorted(READERS)), percents=cards)
    @example(category=BUILD, percents=[100, 25])
    @example(category=CONTROL, percents=[100, 25])
    @example(category=CONTROL, percents=[100])
    @example(category=PENALTY, percents=[100])
    @example(category=FADE, percents=[-100, 50])
    def test_her_cards_on_one_condition_add(self, category: str, percents: list[int]) -> None:
        forget_rolled_back_rows()
        condition, sheet = _condition(), CharacterSheetFactory()
        for percent in percents:
            grant_condition_percent(sheet, category, condition, percent)

        self.assertEqual(READERS[category](sheet, condition), sum(percents))

    def test_with_no_card_of_her_own_every_reader_says_zero(self) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        for category in READERS:
            grant_condition_percent(CharacterSheetFactory(), category, condition, 100)

        self.assertEqual(_read(CharacterSheetFactory(), condition), dict.fromkeys(READERS, 0))

    def test_each_reader_totals_its_own_category(self) -> None:
        forget_rolled_back_rows()
        condition, sheet = _condition(), CharacterSheetFactory()
        held = {BUILD: 100, PENALTY: -50, CONTROL: 25, FADE: -25}
        for category, percent in held.items():
            grant_condition_percent(sheet, category, condition, percent)

        self.assertEqual(_read(sheet, condition), held)

    def test_a_renamed_condition_keeps_its_cards(self) -> None:
        forget_rolled_back_rows()
        condition, sheet = _condition(), CharacterSheetFactory()
        for category in READERS:
            grant_condition_percent(sheet, category, condition, 100)
        condition.name = f"{condition.name}, renamed"
        condition.save()

        self.assertEqual(_read(sheet, condition), dict.fromkeys(READERS, 100))

    def test_a_target_that_only_shares_the_conditions_name_reaches_nothing(self) -> None:
        forget_rolled_back_rows()
        condition, sheet = _condition(), CharacterSheetFactory()
        for category in READERS:
            grant_lever(sheet, category, condition.name, 100)

        self.assertEqual(_read(sheet, condition), dict.fromkeys(READERS, 0))
        landed = apply_condition(sheet.character, condition, severity=3)
        self.assertEqual(landed.instance.severity, 3)

    def test_a_card_on_another_condition_does_not_reach_this_one(self) -> None:
        forget_rolled_back_rows()
        condition, another, sheet = _condition(), _condition(), CharacterSheetFactory()
        for category in READERS:
            condition_percent_target(category, condition)
            grant_condition_percent(sheet, category, another, 100)

        self.assertEqual(_read(sheet, condition), dict.fromkeys(READERS, 0))
        landed = apply_condition(sheet.character, condition, severity=3)
        self.assertEqual(landed.instance.severity, 3)


class HowFastItBuilds(HypothesisTestCase):
    def _land(
        self, seam: str, character: ObjectDB, condition: ConditionTemplate, gain: int
    ) -> ApplyConditionResult:
        """One application, on its own or as a batch of one."""
        if seam == "one":
            return apply_condition(character, condition, severity=gain)
        (result,) = bulk_apply_conditions(
            [BulkConditionApplication(character, condition, severity=gain)]
        )
        return result

    def _severities(self, character: ObjectDB, condition: ConditionTemplate) -> list[int]:
        rows = ConditionInstance.objects.filter(target=character, condition=condition)
        return list(rows.values_list("severity", flat=True))

    @FEWER
    @given(percents=cards, gain=st.integers(1, 40), seam=st.sampled_from(("one", "batch")))
    @example(percents=[100], gain=3, seam="one")
    @example(percents=[-100, 50], gain=4, seam="one")
    @example(percents=[-50], gain=1, seam="one")
    @example(percents=[], gain=3, seam="one")
    @example(percents=[100], gain=2, seam="batch")
    def test_a_card_scales_what_lands_once(self, percents: list[int], gain: int, seam: str) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(BUILD, condition, percents).character

        landed = self._land(seam, character, condition, gain).success

        built = _at_rate(gain, percents)
        self.assertEqual(landed, built > 0)
        self.assertEqual(self._severities(character, condition), [built] if built else [])

    def test_at_minus_100_or_lower_nothing_lands_by_any_way(self) -> None:
        for percents in ([-100], [-100, -100]):
            for way in ("one", "batch", "dose"):
                with self.subTest(percents=percents, way=way):
                    condition = _condition()
                    character = _card_holder(BUILD, condition, percents).character

                    if way == "dose":
                        drunk = imbibe(character, potency=2, condition_template=condition)
                        self.assertEqual((drunk.applied, drunk.passed_out), (False, False))
                    else:
                        result = self._land(way, character, condition, 5)
                        self.assertEqual((result.success, result.instance), (False, None))

                    self.assertEqual(self._severities(character, condition), [])

    @FEWER
    @given(percents=cards, first=st.integers(1, 20), second=st.integers(1, 20))
    @example(percents=[100], first=2, second=2)
    def test_each_dose_of_a_drink_is_scaled_once(
        self, percents: list[int], first: int, second: int
    ) -> None:
        """The first dose is an application and every later one a gain."""
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(BUILD, condition, percents).character

        doses = [
            imbibe(character, potency=potency, condition_template=condition).severity
            for potency in (first, second)
        ]

        after_one = _at_rate(first, percents)
        after_two = after_one + _at_rate(second, percents)
        self.assertEqual(doses, [after_one, after_two])
        self.assertEqual(self._severities(character, condition), [after_two] if after_two else [])

    @FEWER
    @given(percents=cards, held=st.integers(1, 40), gain=st.integers(1, 40))
    @example(percents=[100], held=2, gain=3)
    @example(percents=[-100], held=2, gain=5)
    @example(percents=[], held=3, gain=2)
    def test_a_card_scales_a_later_gain(self, percents: list[int], held: int, gain: int) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(BUILD, condition, percents).character
        instance = ConditionInstanceFactory(target=character, condition=condition, severity=held)

        advance_condition_severity(instance, gain)

        self.assertEqual(_severity(instance), held + _at_rate(gain, percents))

    @FEWER
    @given(percents=cards, held=st.integers(1, 40), gain=st.integers(1, 40))
    @example(percents=[100], held=2, gain=3)
    @example(percents=[-100], held=2, gain=3)
    def test_a_severity_that_mirrors_a_counter_lands_and_gains_as_it_is(
        self, percents: list[int], held: int, gain: int
    ) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(BUILD, condition, percents).character

        landed = apply_condition(character, condition, severity=held, apply_build_rate=False)
        self.assertEqual(landed.instance.severity, held)
        advance_condition_severity(landed.instance, gain, apply_build_rate=False)

        self.assertEqual(self._severities(character, condition), [held + gain])

    @FEWER
    @given(gain=st.integers(1, 40))
    @example(gain=3)
    def test_a_thing_with_no_sheet_takes_it_in_full(self, gain: int) -> None:
        forget_rolled_back_rows()
        condition = _condition()
        grant_condition_percent(CharacterSheetFactory(), BUILD, condition, 100)
        thing = ObjectDBFactory(db_key="a thing with no sheet")

        self.assertEqual(apply_condition(thing, condition, severity=gain).instance.severity, gain)


class EasingItOnPurpose(HypothesisTestCase):
    @FEWER
    @given(
        category=st.sampled_from((BUILD, FADE)),
        percents=cards,
        held=st.integers(1, 40),
        eased=st.integers(1, 40),
    )
    @example(category=BUILD, percents=[100], held=6, eased=2)
    @example(category=FADE, percents=[-100], held=3, eased=2)
    def test_it_goes_down_by_the_whole_amount_whatever_her_cards(
        self, category: str, percents: list[int], held: int, eased: int
    ) -> None:
        """A build rate scales gains, and only the daily job reads a fade rate."""
        forget_rolled_back_rows()
        condition = _condition()
        character = _card_holder(category, condition, percents).character
        instance = ConditionInstanceFactory(target=character, condition=condition, severity=held)

        decay_condition_severity(instance, eased)

        self.assertEqual(_severity(instance), max(0, held - eased))


class HowHardItPenalises(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        # A rank costs 10 points at every level, so a tenth of a rank reads as one point.
        set_size_worths()

    def _penalised(self, value: int) -> tuple[ConditionTemplate, CheckType]:
        condition, check = _condition(), CheckTypeFactory()
        ConditionCheckModifierFactory(condition=condition, check_type=check, modifier_value=value)
        return condition, check

    def _on_her_roll(self, sheet: CharacterSheet, check: CheckType) -> int:
        """What her roll takes from it, which the line her roll shows must say too."""
        total = get_check_modifier(sheet, check).total_modifier
        self.assertEqual(sum(row.value for row in condition_contributions(sheet, check)), total)
        return total

    @FEWER
    @given(
        percents=st.lists(st.sampled_from((-150, -100, -50, 50, 100)), max_size=3),
        half=st.integers(1, 15),
    )
    @example(percents=[], half=5)
    @example(percents=[-50], half=5)
    @example(percents=[100], half=5)
    @example(percents=[-100], half=5)
    @example(percents=[-100, -50], half=5)
    def test_her_cards_scale_a_penalty_down_to_none(self, percents: list[int], half: int) -> None:
        forget_rolled_back_rows()
        condition, check = self._penalised(-2 * half)
        sheet = _card_holder(PENALTY, condition, percents)
        ConditionInstanceFactory(target=sheet.character, condition=condition)

        self.assertEqual(self._on_her_roll(sheet, check), -_at_rate(2 * half, percents))

    @FEWER
    @given(percents=cards, value=st.integers(1, 30))
    @example(percents=[-50], value=10)
    def test_her_cards_never_touch_a_bonus(self, percents: list[int], value: int) -> None:
        forget_rolled_back_rows()
        condition, check = self._penalised(value)
        sheet = _card_holder(PENALTY, condition, percents)
        ConditionInstanceFactory(target=sheet.character, condition=condition)

        self.assertEqual(self._on_her_roll(sheet, check), value)

    def test_a_card_on_another_condition_leaves_this_penalty_alone(self) -> None:
        forget_rolled_back_rows()
        condition, check = self._penalised(-10)
        sheet = CharacterSheetFactory()
        condition_percent_target(PENALTY, condition)
        grant_condition_percent(sheet, PENALTY, _condition(), -50)
        ConditionInstanceFactory(target=sheet.character, condition=condition)

        self.assertEqual(self._on_her_roll(sheet, check), -10)

    def test_a_body_with_no_sheet_takes_the_penalty_as_written(self) -> None:
        forget_rolled_back_rows()
        condition, check = self._penalised(-10)
        grant_condition_percent(CharacterSheetFactory(), PENALTY, condition, -50)
        body = ObjectDBFactory(db_key="an opponent with no sheet")
        ConditionInstanceFactory(target=body, condition=condition)

        self.assertEqual(opponent_condition_opposition(body, check, level=1), -10)


class TheDailyFade(HypothesisTestCase):
    def _bear(
        self, bearer: ObjectDB, condition: ConditionTemplate, severity: int
    ) -> ConditionInstance:
        return ConditionInstanceFactory(target=bearer, condition=condition, severity=severity)

    @FEWER
    @given(per_day=st.integers(1, 12), severity=st.integers(1, 50), percents=cards)
    @example(per_day=1, severity=3, percents=[-100])
    @example(per_day=10, severity=50, percents=[100])
    @example(per_day=10, severity=50, percents=[-50])
    @example(per_day=10, severity=50, percents=[-100, 50])
    @example(per_day=1, severity=3, percents=[])
    def test_a_day_takes_its_amount_at_her_own_rate(
        self, per_day: int, severity: int, percents: list[int]
    ) -> None:
        forget_rolled_back_rows()
        condition = _condition(passive_decay_per_day=per_day)
        sheet = _card_holder(FADE, condition, percents)
        hers = self._bear(sheet.character, condition, severity)
        anothers = self._bear(CharacterSheetFactory().character, condition, severity)

        summary = decay_all_conditions_tick()

        fade = _at_rate(per_day, percents)
        self.assertEqual(_severity(hers), max(0, severity - fade))
        self.assertEqual(_severity(anothers), max(0, severity - per_day))
        self.assertEqual((summary.examined, summary.ticked), (2, 1 + (fade > 0)))
        self.assertEqual(summary.fade_held, int(fade == 0))

    def test_only_a_condition_written_to_fade_is_looked_at(self) -> None:
        forget_rolled_back_rows()
        bearer = CharacterSheetFactory().character
        fades = self._bear(bearer, _condition(passive_decay_per_day=1), 3)
        stays = self._bear(bearer, _condition(passive_decay_per_day=0), 3)

        summary = decay_all_conditions_tick()

        self.assertEqual((_severity(fades), _severity(stays)), (2, 3))
        self.assertEqual((summary.examined, summary.ticked), (1, 1))

    def test_an_engagement_holds_it_only_where_the_condition_says_so(self) -> None:
        for engaged in (True, False):
            with self.subTest(engaged=engaged):
                ConditionInstance.objects.all().delete()
                sheet = CharacterSheetFactory()
                if engaged:
                    CharacterEngagementFactory(character=sheet)
                waits, runs = (
                    _condition(passive_decay_per_day=1, passive_decay_blocked_in_engagement=blocked)
                    for blocked in (True, False)
                )
                rows = [
                    self._bear(sheet.character, waits, 3),
                    self._bear(sheet.character, runs, 3),
                    self._bear(RoomProfileFactory().objectdb, waits, 3),
                ]

                summary = decay_all_conditions_tick()

                # Hers that waits, hers that does not, and the room's, which nobody engages.
                self.assertEqual([_severity(row) for row in rows], [3 if engaged else 2, 2, 2])
                self.assertEqual(
                    (summary.examined, summary.ticked, summary.engagement_blocked),
                    (3, 2 if engaged else 3, int(engaged)),
                )

    @FEWER
    @given(most=st.integers(1, 30), severity=st.integers(1, 30))
    @example(most=5, severity=6)
    @example(most=5, severity=5)
    def test_one_deeper_than_it_fades_from_stays(self, most: int, severity: int) -> None:
        forget_rolled_back_rows()
        condition = _condition(passive_decay_per_day=1, passive_decay_max_severity=most)
        held = self._bear(CharacterSheetFactory().character, condition, severity)

        summary = decay_all_conditions_tick()

        too_deep = severity > most
        self.assertEqual(_severity(held), severity if too_deep else severity - 1)
        self.assertEqual(
            (summary.examined, summary.ticked, summary.severity_gated),
            (1, int(not too_deep), int(too_deep)),
        )

    def test_a_card_holds_only_the_condition_it_names(self) -> None:
        forget_rolled_back_rows()
        spotless, dismay = (_condition(passive_decay_per_day=amount) for amount in (1, 10))
        sheet = CharacterSheetFactory()
        condition_percent_target(FADE, dismay)
        grant_condition_percent(sheet, FADE, spotless, -100)
        hers = [self._bear(sheet.character, spotless, 3), self._bear(sheet.character, dismay, 40)]

        decay_all_conditions_tick()

        self.assertEqual([_severity(row) for row in hers], [3, 30])

    def test_a_build_rate_card_does_not_slow_the_fade(self) -> None:
        forget_rolled_back_rows()
        condition, sheet = _condition(passive_decay_per_day=1), CharacterSheetFactory()
        grant_condition_percent(sheet, BUILD, condition, -100)
        hers = self._bear(sheet.character, condition, 3)

        decay_all_conditions_tick()

        self.assertEqual(_severity(hers), 2)

    def test_a_thing_with_no_sheet_fades_whatever_cards_others_hold(self) -> None:
        forget_rolled_back_rows()
        condition = _condition(passive_decay_per_day=1)
        grant_condition_percent(CharacterSheetFactory(), FADE, condition, -100)
        statues = self._bear(ObjectDBFactory(db_key="A statue"), condition, 3)

        decay_all_conditions_tick()

        self.assertEqual(_severity(statues), 2)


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
    @example(hours=12, ratio=3.0)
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

    def test_only_a_condition_timed_in_game_hours_is_given_an_hour_to_end(self) -> None:
        forget_rolled_back_rows()
        self._clock(3.0)
        for kind in (DurationType.ROUNDS, DurationType.SCENE, DurationType.UNTIL_CURED):
            with self.subTest(kind=kind):
                curse = _condition(default_duration_type=kind, default_duration_value=3)

                held = apply_condition(CharacterSheetFactory().character, curse).instance

                self.assertIsNone(held.expires_at)

    @FEWER
    @given(
        kind=st.sampled_from(
            (DurationType.INGAME_TIME, DurationType.UNTIL_CURED, DurationType.ROUNDS)
        ),
        minutes=st.none() | st.integers(-600, 600).filter(bool),
    )
    @example(kind=DurationType.INGAME_TIME, minutes=-60)
    @example(kind=DurationType.INGAME_TIME, minutes=60)
    @example(kind=DurationType.UNTIL_CURED, minutes=-60)
    @example(kind=DurationType.ROUNDS, minutes=None)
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


#: Knocked out at a fifth of full health; ``SettleConfig``'s default pace ("default 300").
KNOCKOUT_SHARE = Fraction(20, 100)
SECONDS_A_ROUND = 300


class AfterTheFight(HypothesisTestCase):
    """A round-counted condition outlives its fight and runs on in real time."""

    @FEWER
    @given(rounds=st.integers(0, 12))
    @example(rounds=4)
    @example(rounds=2)
    @example(rounds=0)
    def test_rounds_left_become_minutes_once(self, rounds: int) -> None:
        forget_rolled_back_rows()
        held = ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=_condition(default_duration_type=DurationType.ROUNDS),
            rounds_remaining=rounds,
        )
        now = timezone.now()

        self.assertEqual(settle_round_effects([held.target]), [held])

        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertIsNone(held.rounds_remaining)
        ends = held.expires_at
        self.assertAlmostEqual(
            ends, now + timedelta(seconds=rounds * SECONDS_A_ROUND), delta=A_MOMENT
        )
        self.assertAlmostEqual(held.last_settled_tick_at, now, delta=A_MOMENT)
        # A second settling finds nothing left to turn, and moves nothing.
        self.assertEqual(settle_round_effects([held.target]), [])
        self.assertEqual(ConditionInstance.objects.get(pk=held.pk).expires_at, ends)

    def test_a_condition_not_counted_in_rounds_is_left_alone(self) -> None:
        forget_rolled_back_rows()
        held = ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=_condition(default_duration_type=DurationType.SCENE),
            rounds_remaining=None,
        )

        self.assertEqual(settle_round_effects([held.target]), [])

        self.assertIsNone(ConditionInstance.objects.get(pk=held.pk).expires_at)

    @FEWER
    @given(
        behavior=st.sampled_from((StackBehavior.INTENSITY, StackBehavior.DURATION)),
        rounds=st.integers(0, 6),
        again=st.integers(1, 6),
    )
    @example(behavior=StackBehavior.INTENSITY, rounds=4, again=6)
    @example(behavior=StackBehavior.DURATION, rounds=4, again=5)
    def test_landing_again_counts_it_in_rounds_again(
        self, behavior: str, rounds: int, again: int
    ) -> None:
        forget_rolled_back_rows()
        condition = _condition(
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=3,
            stack_behavior=behavior,
            max_stacks=3 if behavior == StackBehavior.DURATION else 1,
        )
        held = ConditionInstanceFactory(
            target=CharacterSheetFactory().character, condition=condition, rounds_remaining=rounds
        )
        settle_round_effects([held.target])
        held = ConditionInstance.objects.get(pk=held.pk)
        held.lapse_warned_at = timezone.now()
        held.save(update_fields=["lapse_warned_at"])

        apply_condition(held.target, condition, duration_rounds=again)

        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertEqual((held.rounds_remaining, held.expires_at), (again, None))
        self.assertEqual((held.last_settled_tick_at, held.lapse_warned_at), (None, None))
        summary = settled_effects_tick()
        self.assertEqual((summary.removed, summary.ticked), (0, 0))
        self.assertTrue(ConditionInstance.objects.filter(pk=held.pk).exists())

    def _poisoned(
        self, *, damage: int, since: int = 0, left: int = 0, converted: bool = True
    ) -> ConditionInstance:
        """A poison on someone with 100 of 100 health, ``left`` seconds from its end."""
        condition = _condition(default_duration_type=DurationType.ROUNDS)
        if damage:
            ConditionDamageOverTimeFactory(condition=condition, base_damage=damage)
        sheet = CharacterSheetFactory()
        sheet.character.location = RoomProfileFactory().objectdb
        CharacterVitalsFactory(character_sheet=sheet, health=100, max_health=100)
        now = timezone.now()
        return ConditionInstanceFactory(
            target=sheet.character,
            condition=condition,
            rounds_remaining=None if converted else 3,
            expires_at=now + timedelta(seconds=left) if converted else None,
            last_settled_tick_at=now - timedelta(seconds=since) if converted else None,
        )

    def _vitals(self, held: ConditionInstance) -> tuple[int, str]:
        rows = CharacterVitals.objects.filter(character_sheet_id=held.target_id)
        return rows.values_list("health", "life_state")[0]

    @FEWER
    @given(
        damage=st.integers(0, 200),
        since=st.integers(0, 1500),
        left=st.integers(61, 3000),
        converted=st.booleans(),
    )
    @example(damage=10, since=301, left=3000, converted=True)
    @example(damage=10_000, since=301, left=3000, converted=True)
    @example(damage=10, since=10, left=3000, converted=True)
    @example(damage=10, since=301, left=3000, converted=False)
    def test_a_settled_poison_ticks_once_a_period_and_never_fells_her(
        self, damage: int, since: int, left: int, converted: bool
    ) -> None:
        forget_rolled_back_rows()
        held = self._poisoned(damage=damage, since=since, left=left, converted=converted)
        ticked = held.last_settled_tick_at

        summary = settled_effects_tick()

        due = converted and since >= SECONDS_A_ROUND
        floor = int(100 * KNOCKOUT_SHARE) + 1
        health = max(floor, 100 - damage) if due else 100
        self.assertEqual(self._vitals(held), (health, CharacterLifeState.ALIVE))
        self.assertEqual((summary.removed, summary.ticked), (0, int(due and damage > 0)))
        # Later runs catch up, one period at a time.
        after = ticked + timedelta(seconds=SECONDS_A_ROUND) if due else ticked
        self.assertEqual(ConditionInstance.objects.get(pk=held.pk).last_settled_tick_at, after)

    @FEWER
    @given(damage=st.sampled_from((0, 10)), past=st.integers(1, 6000))
    @example(damage=10, past=5)
    @example(damage=0, past=5)
    def test_one_past_its_end_is_removed_as_any_removal_is(self, damage: int, past: int) -> None:
        """So whatever waits on the ending hears of it, and it deals no last tick."""
        forget_rolled_back_rows()
        held = self._poisoned(damage=damage, since=301, left=-past)

        with patch("world.conditions.services.emit_event", side_effect=emit_event) as emitted:
            summary = settled_effects_tick()

        self.assertFalse(ConditionInstance.objects.filter(pk=held.pk).exists())
        self.assertEqual((summary.removed, summary.ticked), (1, 0))
        self.assertEqual(self._vitals(held), (100, CharacterLifeState.ALIVE))
        heard = [call.args[0] for call in emitted.call_args_list]
        self.assertEqual(heard.count(EventName.CONDITION_REMOVED), 1)
