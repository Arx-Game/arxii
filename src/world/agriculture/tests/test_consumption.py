"""Tests for the weekly domain consumption tick."""

from django.test import TestCase, tag

from world.agriculture.services import domain_consumption_tick


class DomainConsumptionTickTests(TestCase):
    def test_no_domains_no_op(self):
        result = domain_consumption_tick()
        self.assertEqual(result["domains_processed"], 0)

    def test_sufficient_food_no_penalty(self):
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()
        domain = Domain.objects.create(
            area=AreaFactory(), name="Test", owner_org=org, population=100
        )
        FoodStockpile.objects.create(domain=domain, stored=200)

        result = domain_consumption_tick()
        self.assertEqual(result["shortages"], 0)

        stockpile = FoodStockpile.objects.get(domain=domain)
        self.assertEqual(stockpile.stored, 100)  # 200 - 100

    def test_shortage_raises_unrest_lowers_prosperity(self):
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()
        domain = Domain.objects.create(
            area=AreaFactory(), name="Test2", owner_org=org, population=100
        )
        FoodStockpile.objects.create(domain=domain, stored=50)

        result = domain_consumption_tick()
        self.assertEqual(result["shortages"], 1)

        domain.refresh_from_db()
        self.assertEqual(domain.unrest, 15)  # 10 default + 5 penalty
        self.assertEqual(domain.prosperity, 45)  # 50 default - 5 penalty

    def test_well_fed_week_recovers_prosperity_and_relaxes_unrest(self):
        # #2238 — a well-fed domain isn't permanently punished for one bad week.
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()
        domain = Domain.objects.create(
            area=AreaFactory(), name="Rec", owner_org=org, population=100, prosperity=40, unrest=20
        )
        FoodStockpile.objects.create(domain=domain, stored=200)

        domain_consumption_tick()

        domain.refresh_from_db()
        self.assertEqual(domain.unrest, 18)  # 20 - 2 relief
        self.assertEqual(domain.prosperity, 42)  # 40 + 2 gain, toward equilibrium 50

    def test_recovery_never_decays_prosperity_above_equilibrium(self):
        # Improvements that pushed prosperity above the baseline are left untouched.
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()
        domain = Domain.objects.create(
            area=AreaFactory(), name="Rec2", owner_org=org, population=100, prosperity=60, unrest=20
        )
        FoodStockpile.objects.create(domain=domain, stored=200)

        domain_consumption_tick()

        domain.refresh_from_db()
        self.assertEqual(domain.prosperity, 60)  # above equilibrium 50 → untouched
        self.assertEqual(domain.unrest, 18)  # unrest still relaxes

    def test_no_stockpile_treated_as_shortage(self):
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()
        domain = Domain.objects.create(
            area=AreaFactory(), name="Test3", owner_org=org, population=100
        )

        result = domain_consumption_tick()
        self.assertEqual(result["shortages"], 1)

        domain.refresh_from_db()
        self.assertEqual(domain.unrest, 15)
        self.assertEqual(domain.prosperity, 45)

    def test_high_unrest_can_open_a_crisis_on_the_tick(self):
        # #2238 — simmering unrest boils over on the weekly tick.
        from unittest.mock import patch

        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain, DomainCrisis

        org = OrganizationFactory()
        domain = Domain.objects.create(
            area=AreaFactory(), name="Powderkeg", owner_org=org, population=100, unrest=90
        )
        FoodStockpile.objects.create(domain=domain, stored=200)  # fed → no shortage

        with patch("random.random", return_value=0.0):  # force the crisis roll to fire
            result = domain_consumption_tick()

        self.assertEqual(result["crises_opened"], 1)
        self.assertEqual(DomainCrisis.objects.filter(domain=domain).count(), 1)


class DomainConsumptionTickQueryCountTests(TestCase):
    @tag("regression")
    def test_query_count_does_not_grow_with_the_number_of_domains(self):
        """Regression for #5575. The tick costs the same queries for eight domains as for two.

        The weekly rollover runs on the server's main thread, so a cost for each domain
        is time in which nothing else is answered. Every domain here changes on every
        tick (a fed one eats and calms, an unfed one grows restless), so each run does
        both of the tick's writes. None is restless enough to roll for a crisis.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()

        def add_domains(count: int) -> None:
            for number in range(count):
                domain = Domain.objects.create(
                    area=AreaFactory(), name="", owner_org=org, population=100
                )
                if number % 2 == 0:
                    FoodStockpile.objects.create(domain=domain, stored=10_000)

        add_domains(2)
        domain_consumption_tick()  # the first run also makes the food config row
        with CaptureQueriesContext(connection) as two_domains:
            result = domain_consumption_tick()
        self.assertEqual(result["domains_processed"], 2)

        add_domains(6)
        with CaptureQueriesContext(connection) as eight_domains:
            result = domain_consumption_tick()
        self.assertEqual(result["domains_processed"], 8)
        self.assertEqual(result["crises_opened"], 0)

        self.assertEqual(len(eight_domains), len(two_domains))


class DomainConsumptionTickFailureTests(TestCase):
    """What the tick leaves behind when part of it fails (#5575)."""

    def setUp(self):
        from world.agriculture.models import FoodStockpile
        from world.areas.factories import AreaFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Domain

        org = OrganizationFactory()
        self.fed = Domain.objects.create(
            area=AreaFactory(), name="Fed", owner_org=org, population=100, unrest=20
        )
        self.stockpile = FoodStockpile.objects.create(domain=self.fed, stored=10_000)
        self.unfed = Domain.objects.create(
            area=AreaFactory(), name="Unfed", owner_org=org, population=100, unrest=20
        )

    def _stored_rows(self):
        from world.agriculture.models import FoodStockpile
        from world.societies.houses.models import Domain

        return (
            sorted(Domain.objects.values_list("pk", "unrest", "prosperity")),
            sorted(FoodStockpile.objects.values_list("pk", "stored")),
        )

    def _fail_the_domain_write(self):
        """Let the stockpile write through and refuse the domain write after it."""
        from unittest.mock import patch

        from django.db import DatabaseError

        from core.managers import ArxSharedMemoryQuerySet
        from world.societies.houses.models import Domain

        real = ArxSharedMemoryQuerySet.bulk_update_with_reason

        def refuse_domains(queryset, objs, fields, *args, **kwargs):
            if queryset.model is Domain:
                msg = "the domain write was refused"
                raise DatabaseError(msg)
            return real(queryset, objs, fields, *args, **kwargs)

        return patch.object(ArxSharedMemoryQuerySet, "bulk_update_with_reason", refuse_domains)

    def test_a_failed_write_leaves_the_database_and_the_cached_rows_as_they_were(self):
        from django.db import DatabaseError

        before = self._stored_rows()

        with self._fail_the_domain_write(), self.assertRaises(DatabaseError):
            domain_consumption_tick()

        # The stockpile write went through first and was rolled back with the domains'.
        self.assertEqual(self._stored_rows(), before)
        # The cached rows hold what the database holds, not the week that was not written.
        self.assertEqual(self.stockpile.stored, 10_000)
        self.assertEqual((self.fed.unrest, self.fed.prosperity), (20, 50))
        self.assertEqual((self.unfed.unrest, self.unfed.prosperity), (20, 50))

    def test_the_rollover_logs_a_failed_food_step_and_runs_the_steps_after_it(self):
        from world.game_clock.tasks import weekly_rollover_task

        with (
            self._fail_the_domain_write(),
            self.assertLogs("world.game_clock.tasks", level="INFO") as logs,
        ):
            weekly_rollover_task()

        lines = [record.getMessage() for record in logs.records]
        failed = lines.index("Weekly rollover: domain food consumption failed")
        self.assertIn("Weekly rollover: house stature recompute complete", lines[failed + 1 :])

    def test_a_domain_whose_step_raises_is_logged_and_the_others_are_written(self):
        from unittest.mock import patch

        from world.agriculture.services import consumption

        real = consumption._consume_domain

        def raise_for_the_fed_domain(domain, *args):
            if domain.pk == self.fed.pk:
                msg = "this domain's week cannot be worked out"
                raise ValueError(msg)
            return real(domain, *args)

        with (
            patch.object(consumption, "_consume_domain", raise_for_the_fed_domain),
            self.assertLogs("world.agriculture.services.consumption", level="ERROR") as logs,
        ):
            result = domain_consumption_tick()

        self.assertEqual(
            [record.getMessage() for record in logs.records],
            [f"Weekly food tick: consumption failed for domain {self.fed.pk}; continuing."],
        )
        self.assertEqual(result["domains_processed"], 1)
        self.assertEqual(
            self._stored_rows(),
            (
                sorted([(self.fed.pk, 20, 50), (self.unfed.pk, 25, 45)]),
                [(self.stockpile.pk, 10_000)],
            ),
        )
