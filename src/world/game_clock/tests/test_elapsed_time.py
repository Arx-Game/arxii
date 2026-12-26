"""What a pause, a resume and a speed change do to things that count in-game time (#5674).

One world is built once: a clock running three in-game days to a real one, a county with
half the people its land can feed, a character the sun burns, somebody who has just left an
organization, and somebody who has just died. Each test changes the clock through its
services and reads what players read: the county's people, the burn, the tie, the ghost.
"""

from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
import math
from unittest.mock import patch

from django.test import TestCase, tag
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache

from actions.prerequisites import GhostWindowPrerequisite
from evennia_extensions.factories import AccountFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.conditions.factories import ConditionInstanceFactory
from world.conditions.models import ConditionInstance
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock
from world.game_clock.services import pause_clock, set_time_ratio, unpause_clock
from world.societies.association import association_with_org
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.demography import population_now
from world.societies.houses.models import Domain, DominionConfig
from world.societies.houses.services import create_domain
from world.societies.models import Organization
from world.species.factories import ensure_sunlight_exposure_content
from world.species.services import reconcile_sunlight_exposure
from world.species.sun_exposure import SunExposure
from world.species.sun_sensitivity import SunSensitivity
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory

#: The real moment the scenario begins, and the in-game midnight the clock shows then.
START = datetime(2026, 1, 1, tzinfo=UTC)
IC_START = datetime(1000, 1, 1, tzinfo=UTC)

PEOPLE = 500
CAPACITY = 1000
RATE_PCT = 10

#: Sun that burns an allergic character at severity 1 before any time passes.
WEAK_SUN = SunExposure(
    base=10,
    shade=0,
    coverage=6,
    authored_sun=0,
    resonance_sun=0,
    magic=0,
    residual=4,
    shade_only_residual=10,
)


def _real_time(moment: datetime) -> AbstractContextManager[object]:
    return patch("django.utils.timezone.now", return_value=moment)


def _people_after(ic_months: float) -> int:
    """The county's people after so many in-game months: ten percent of the room left goes
    each month (#5069 rule 2). At three in-game days to a real one, ten real days are one."""
    return round(CAPACITY - (CAPACITY - PEOPLE) * math.exp(-RATE_PCT / 100 * ic_months))


class ClockChangesAndCountedTimeTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        with _real_time(START):
            cls.staff_pk = AccountFactory(is_staff=True).pk
            GameClockFactory(anchor_real_time=START, anchor_ic_time=IC_START, time_ratio=3.0)
            config = DominionConfig.load()
            config.population_rate_pct_per_month = RATE_PCT
            config.save()

            org = OrganizationFactory(name="PLACEHOLDER Vale")
            domain = create_domain(
                area=AreaFactory(level=AreaLevel.COUNTY), name="PLACEHOLDER Vale", owner_org=org
            )
            domain.population = PEOPLE
            domain.population_capacity = CAPACITY
            domain.population_rebased_at = START
            domain.save()

            sheet = CharacterSheetFactory()
            burn = ConditionInstanceFactory(
                target=sheet.character, condition=ensure_sunlight_exposure_content(), severity=1
            )
            membership = OrganizationMembershipFactory(
                persona=sheet.primary_persona, organization=org
            )
            membership.left_at = START
            membership.save()
            CharacterVitalsFactory(
                character_sheet=sheet, life_state=CharacterLifeState.DEAD, died_at=START
            )
            cls.org_pk, cls.domain_pk = org.pk, domain.pk
            cls.sheet_pk, cls.burn_pk = sheet.pk, burn.pk
        flush_cache()

    # -- the clock -------------------------------------------------------

    @property
    def staff(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.staff_pk)

    def _pause(self, after: timedelta) -> None:
        with _real_time(START + after):
            pause_clock(changed_by=self.staff)

    def _resume(self, after: timedelta) -> None:
        with _real_time(START + after):
            unpause_clock(changed_by=self.staff)

    # -- what players read -----------------------------------------------

    def _people(self, after: timedelta) -> int:
        with _real_time(START + after):
            return population_now(Domain.objects.get(pk=self.domain_pk))

    def _burn(self, after: timedelta) -> int:
        """The burn's severity once the sun has been read again."""
        character = CharacterSheet.objects.get(pk=self.sheet_pk).character
        with (
            _real_time(START + after),
            patch(
                "world.species.sun_sensitivity.sun_sensitivity_for",
                return_value=SunSensitivity.ALLERGY,
            ),
            patch("world.species.sun_exposure.felt_sun_exposure", return_value=WEAK_SUN),
        ):
            reconcile_sunlight_exposure(character, None)
        return ConditionInstance.objects.get(pk=self.burn_pk).severity

    def _is_tied(self, after: timedelta) -> bool:
        persona = CharacterSheet.objects.get(pk=self.sheet_pk).primary_persona
        with _real_time(START + after):
            reason = association_with_org(persona, Organization.objects.get(pk=self.org_pk))
        return reason is not None

    def _ghost_may_speak(self, after: timedelta) -> bool:
        character = CharacterSheet.objects.get(pk=self.sheet_pk).character
        with _real_time(START + after):
            may_speak, _ = GhostWindowPrerequisite().is_met(character)
        return may_speak

    # -- a pause ---------------------------------------------------------

    @tag("regression")
    def test_a_pause_neither_grows_a_county_nor_undoes_its_growth(self) -> None:
        """Regression for #5674. A month passes, then the clock stands still for a month."""
        self._pause(timedelta(days=10))
        self.assertEqual(self._people(timedelta(days=25)), _people_after(1), "while paused")

        self._resume(timedelta(days=40))

        self.assertEqual(self._people(timedelta(days=40)), _people_after(1), "on resume")
        self.assertEqual(self._people(timedelta(days=50)), _people_after(2), "running again")

    @tag("regression")
    def test_a_clock_created_paused_counts_nothing_until_it_is_resumed(self) -> None:
        """Regression for #5674. Creating a clock writes no history row, so nothing says
        "paused" but the resume itself. The production clock is in this state."""
        clock = GameClock.get_active()
        clock.paused = True
        clock.save()

        self._resume(timedelta(days=30))

        self.assertEqual(self._people(timedelta(days=30)), PEOPLE)
        self.assertEqual(self._people(timedelta(days=40)), _people_after(1))

    @tag("regression")
    def test_a_pause_adds_nothing_to_the_time_spent_in_the_sun(self) -> None:
        """Regression for #5674. Forty real minutes are two in-game hours, one step of the
        burn; the day the clock then stands still adds none."""
        self._pause(timedelta(minutes=40))
        self.assertEqual(self._burn(timedelta(hours=12)), 2, "while paused")

        self._resume(timedelta(days=1))

        self.assertEqual(self._burn(timedelta(days=1)), 2, "on resume")
        self.assertEqual(self._burn(timedelta(days=1, minutes=40)), 3, "running again")

    @tag("regression")
    def test_a_pause_does_not_use_up_a_former_members_tie(self) -> None:
        """Regression for #5674. A tie lasts two in-game years; thirty in-game days passed."""
        self._pause(timedelta(days=10))
        self._resume(timedelta(days=400))

        self.assertTrue(self._is_tied(timedelta(days=400)))

    @tag("regression")
    def test_a_ghosts_day_neither_ends_nor_begins_again_in_a_pause(self) -> None:
        """Regression for #5674. The dead may speak until the in-game day they died on ends."""
        with self.subTest("paused on that day, resumed ten real days later"):
            self._pause(timedelta(hours=2))
            self._resume(timedelta(days=10))
            self.assertTrue(self._ghost_may_speak(timedelta(days=10, hours=1)))
        with self.subTest("paused long after that day"):
            self._pause(timedelta(days=20))
            self.assertFalse(self._ghost_may_speak(timedelta(days=21)))

    # -- a change of speed -----------------------------------------------

    @tag("regression")
    def test_a_speed_change_counts_only_the_time_after_it_at_the_new_speed(self) -> None:
        """Regression for #5674. Ten real days at three to one, then thirty at one to one,
        are an in-game month each."""
        with _real_time(START + timedelta(days=10)):
            set_time_ratio(ratio=1.0, changed_by=self.staff)

        self.assertEqual(self._people(timedelta(days=10)), _people_after(1))
        self.assertEqual(self._people(timedelta(days=40)), _people_after(2))
