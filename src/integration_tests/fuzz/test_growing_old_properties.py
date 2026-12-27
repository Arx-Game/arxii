"""Fuzz: birthdays, the toll of old age, and the end of a dying window (#2756, #5612).

The rules, as ``world.vitals.aging`` and the settings' help text state them:

    The birthday tick "advances matured_years for every birthday that fell inside the elapsed
    IC window ... time skips simply process the whole elapsed range". "Feb 29 birthdays clamp
    to that year's last day of February." It ages "alive, non-paused sheets of species that
    age (null species = mortal)", and a base species can be ageless too.
    The decline check's "difficulty derives from biological age (never accumulated ticks)":
    the setting is "points per year of biological age past the species decline_start_age, in
    tenths of one level's width". Frailty is "gained on a failed aging check" and, by its own
    amount, "on a partial-success aging check".
    The dying window opens at the "fraction of base max health at which age-bled max health
    tips the character into the dying window" and lasts "IC days between the dying-window
    notification and death resolving"; the sweep resolves it "once get_ic_now() passes it".

The birthday oracle never lists candidate days: it counts the birthdays a character has had by
each end of the window, reading each date the way a person would, and subtracts.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from evennia.utils.idmapper.models import flush_cache
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import LifecycleState
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import DOUBLING_LADDER, force_check_outcome, seed_doubling_ladder
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionModifierEffect, ConditionTemplate
from world.mechanics.factories import max_health_modifier_target
from world.species.factories import SpeciesFactory
from world.traits.factories import CheckOutcomeFactory
from world.vitals.aging import run_birthday_tick, run_death_sweep, run_decline_checks
from world.vitals.constants import (
    AGING_CHECK_TYPE_NAME,
    FRAILTY_CONDITION_NAME,
    CharacterLifeState,
)
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals
from world.vitals.services import get_vitals_consequence_config

#: Any hour of the in-character years 1000 to 1080.
moments = st.integers(0, 80 * 365 * 24).map(
    lambda hours: datetime(1000, 1, 1, tzinfo=UTC) + timedelta(hours=hours)
)
#: Any day of a leap year, so 29 February is one of them.
birthdays = st.dates(date(1004, 1, 1), date(1004, 12, 31))

#: The width of level 1, the level of a character who is in no scene.
LEVEL_ONE_WIDTH = DOUBLING_LADDER[1] - DOUBLING_LADDER[0]


def birthdays_had_by(moment: datetime, month: int, day: int) -> int:
    """How many birthdays have come since year 0: this year's too, once its day is here."""
    here = (moment.month, moment.day) >= (month, day)
    if (month, day) == (2, 29):
        # The last day of February, whatever its number: tomorrow is March.
        here = here or (moment.month == 2 and (moment + timedelta(days=1)).month == 3)
    return moment.year - 1 + here


class Birthdays(HypothesisTestCase):
    """A year older for each birthday the clock passed, and for nobody ageless."""

    def _sheet(self, month: int, day: int, **fields: object) -> CharacterSheet:
        return CharacterSheetFactory(
            birthday_month=month, birthday_day=day, matured_years=24, **fields
        )

    @settings(max_examples=60)
    @given(birthday=birthdays, ends=st.lists(moments, min_size=3, max_size=3).map(sorted))
    @example(  # the leap day in a common year, on its clamped day
        birthday=date(1004, 2, 29),
        ends=[
            datetime(1005, 2, 27, tzinfo=UTC),
            datetime(1005, 2, 28, tzinfo=UTC),
            datetime(1005, 3, 1, tzinfo=UTC),
        ],
    )
    @example(  # a window that ends on the birthday and one that begins on it
        birthday=date(1004, 6, 12),
        ends=[
            datetime(1020, 6, 1, tzinfo=UTC),
            datetime(1020, 6, 12, tzinfo=UTC),
            datetime(1023, 6, 30, tzinfo=UTC),
        ],
    )
    def test_every_birthday_that_passed_counts_once_however_the_clock_moved(
        self, birthday: date, ends: list[datetime]
    ) -> None:
        flush_cache()
        start, middle, end = ends
        month, day = birthday.month, birthday.day
        sheet = self._sheet(month, day)

        run_birthday_tick(ic_start=start, ic_end=middle)
        sheet.refresh_from_db()
        assert sheet.matured_years - 24 == (
            birthdays_had_by(middle, month, day) - birthdays_had_by(start, month, day)
        )

        # The rest of the time in a second window: none missed, none counted twice.
        run_birthday_tick(ic_start=middle, ic_end=end)
        sheet.refresh_from_db()
        assert sheet.matured_years - 24 == (
            birthdays_had_by(end, month, day) - birthdays_had_by(start, month, day)
        )

    @settings(max_examples=40)
    @given(
        species=st.sampled_from(["none", "mortal", "ageless"]),
        base=st.sampled_from(["none", "mortal", "ageless"]),
        paused=st.booleans(),
        alive=st.booleans(),
        dated=st.booleans(),
        years=st.integers(1, 4),
    )
    @example(species="none", base="none", paused=False, alive=True, dated=True, years=1)
    @example(species="mortal", base="ageless", paused=False, alive=True, dated=True, years=1)
    @example(species="mortal", base="none", paused=True, alive=True, dated=True, years=1)
    def test_only_the_living_mortal_and_unpaused_grow_older(  # noqa: PLR0913
        self, species: str, base: str, paused: bool, alive: bool, dated: bool, years: int
    ) -> None:
        flush_cache()
        kinds = {
            "none": None,
            "mortal": SpeciesFactory(name="Growing Old Mortal"),
            "ageless": SpeciesFactory(
                name="Growing Old Ageless", eternal_youth=True, decline_start_age=None
            ),
        }
        sheet = self._sheet(6, 12, aging_paused=paused)
        sheet.species = kinds[species]
        sheet.base_species = kinds[base]
        if not alive:
            sheet.lifecycle_state = LifecycleState.DEAD
        if not dated:
            sheet.birthday_month = sheet.birthday_day = None
        sheet.save()

        aged = run_birthday_tick(
            ic_start=datetime(1020, 6, 1, tzinfo=UTC),
            ic_end=datetime(1019 + years, 6, 30, tzinfo=UTC),
        )

        ages = "ageless" not in (species, base) and not paused and alive and dated
        sheet.refresh_from_db()
        assert aged == int(ages)
        assert sheet.matured_years == 24 + years * ages


class TheTollOfAge(HypothesisTestCase):
    """The monthly check, what it costs, and the window it opens."""

    NOW = datetime(1020, 1, 1, tzinfo=UTC)

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_doubling_ladder()
        CheckTypeFactory(name=AGING_CHECK_TYPE_NAME)
        ConditionModifierEffect.objects.create(
            condition=ConditionTemplateFactory(name=FRAILTY_CONDITION_NAME),
            modifier_target=max_health_modifier_target(),
            value=-1,
            scales_with_severity=True,
        )
        flush_cache()

    def _tune(self, **knobs: int) -> None:
        config = get_vitals_consequence_config()
        for field, value in knobs.items():
            setattr(config, field, value)
        config.save(update_fields=list(knobs))

    @settings(max_examples=60)
    @given(
        matured=st.integers(18, 90),
        withered=st.integers(0, 30),
        starts_at=st.one_of(st.none(), st.integers(40, 90)),
        grade=st.integers(-3, 3),
        base=st.integers(5, 120),
        frail=st.integers(0, 60),
        tenths=st.integers(1, 30),
        costs=st.tuples(st.integers(1, 9), st.integers(1, 9)),
        window=st.integers(1, 90),
    )
    @example(  # the shipped settings, ten years past
        matured=70,
        withered=0,
        starts_at=60,
        grade=-1,
        base=100,
        frail=0,
        tenths=14,
        costs=(2, 1),
        window=30,
    )
    @example(  # the last year before the toll begins
        matured=60,
        withered=0,
        starts_at=60,
        grade=-1,
        base=100,
        frail=0,
        tenths=14,
        costs=(2, 1),
        window=30,
    )
    @example(  # a failure that crosses the floor
        matured=70,
        withered=0,
        starts_at=60,
        grade=-1,
        base=10,
        frail=7,
        tenths=14,
        costs=(2, 1),
        window=30,
    )
    def test_a_check_past_the_age_costs_frailty_and_the_floor_opens_the_window(  # noqa: PLR0913
        self,
        matured: int,
        withered: int,
        starts_at: int | None,
        grade: int,
        base: int,
        frail: int,
        tenths: int,
        costs: tuple[int, int],
        window: int,
    ) -> None:
        flush_cache()
        # A character already at the floor had a window from the check that took her there.
        assume(5 * (base - frail) > base)
        failed, partial = costs
        self._tune(
            aging_difficulty_per_year_tenths=tenths,
            frailty_fail_severity=failed,
            frailty_partial_severity=partial,
            aging_death_window_ic_days=window,
        )
        sheet = CharacterSheetFactory(matured_years=matured, withered_years=withered)
        sheet.species = SpeciesFactory(name="Growing Old Elder")
        sheet.species.decline_start_age = starts_at
        sheet.species.save()
        sheet.save()
        CharacterVitalsFactory(
            character_sheet=sheet, base_max_health=base, max_health=base - frail, health=1
        )
        frailty = ConditionTemplate.objects.get(name=FRAILTY_CONDITION_NAME)
        if frail:
            ConditionInstanceFactory(target=sheet.character, condition=frailty, severity=frail)
        outcome = CheckOutcomeFactory(name=f"Growing Old {grade}", success_level=grade)

        with force_check_outcome(outcome) as rolled:
            checked = run_decline_checks(ic_now=self.NOW)

        years_past = 0 if starts_at is None else max(0, matured + withered - starts_at)
        cost = 0
        if years_past:
            cost = failed if grade < 0 else partial if grade == 0 else 0
            # The width is 20 points, so any number of tenths of it is whole.
            assert rolled.target_difficulty == years_past * tenths * LEVEL_ONE_WIDTH // 10
        assert checked == int(years_past > 0)

        held = ConditionInstance.objects.filter(target=sheet.character, condition=frailty).first()
        assert (held.severity if held else 0) == frail + cost
        vitals = CharacterVitals.objects.get(character_sheet=sheet)
        vitals.refresh_from_db()
        left = max(0, base - frail - cost)
        assert vitals.max_health == left
        opened = self.NOW + timedelta(days=window) if cost and 5 * left <= base else None
        assert vitals.aging_death_ic_deadline == opened

        # Next month's check never moves a window that is already open.
        with force_check_outcome(outcome):
            run_decline_checks(ic_now=self.NOW + timedelta(days=30))
        vitals.refresh_from_db()
        if opened is not None:
            assert vitals.aging_death_ic_deadline == opened

    @settings(max_examples=30)
    @given(days_left=st.one_of(st.none(), st.integers(-60, 60)))
    @example(days_left=0)
    @example(days_left=1)
    @example(days_left=None)
    def test_the_sweep_ends_a_life_only_when_its_window_is_over(
        self, days_left: int | None
    ) -> None:
        flush_cache()
        deadline = None if days_left is None else self.NOW + timedelta(days=days_left)
        vitals = CharacterVitalsFactory(aging_death_ic_deadline=deadline)

        deaths = run_death_sweep(ic_now=self.NOW)

        over = days_left is not None and days_left <= 0
        vitals.refresh_from_db()
        assert deaths == int(over)
        assert (vitals.life_state == CharacterLifeState.DEAD) == over
        # The dead are not killed again.
        assert run_death_sweep(ic_now=self.NOW) == 0
