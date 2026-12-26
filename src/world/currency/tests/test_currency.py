"""The weekly economy: wages through the roster tenure, and one failure stopping nothing else."""

from django.test import TestCase, tag

from world.currency.services import get_or_create_purse
from world.scenes.factories import PersonaFactory


class ProfessionTests(TestCase):
    """AP-locked wages and chore checks (#929)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.currency.models import CharacterEmployment, Profession

        cls.persona = PersonaFactory()
        cls.sheet = cls.persona.character_sheet
        cls.profession = Profession.objects.create(
            name="Dockhand", wage_per_ap=10, ap_reservation_weekly=40
        )
        cls.employment = CharacterEmployment.objects.create(
            character_sheet=cls.sheet, profession=cls.profession
        )

    def _pool(self, current=200):
        from world.action_points.models import ActionPointPool

        pool = ActionPointPool.get_or_create_for_character(self.sheet.character)
        ActionPointPool.objects.filter(pk=pool.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            current=current,
        )
        ActionPointPool.flush_instance_cache()
        return pool

    @tag("regression")
    def test_weekly_wages_reach_a_character_nobody_is_logged_in_as(self) -> None:
        """Regression for #5288. A player who logged in this week is paid for a character
        nobody is puppeting: the account comes from the roster tenure, not ``db_account``."""
        from django.utils import timezone

        from evennia_extensions.factories import AccountFactory
        from world.currency.services import run_weekly_economy
        from world.stories.tests.played_by import play_as

        account = AccountFactory()
        account.last_login = timezone.now()
        account.save(update_fields=["last_login"])
        play_as(account, self.sheet)
        assert self.sheet.character.db_account is None
        self._pool(200)

        run_weekly_economy()

        purse = get_or_create_purse(self.sheet)
        purse.refresh_from_db()
        assert purse.balance == 400


class WeeklyEconomyTests(TestCase):
    """The Sunday-rollover economy pass (#932)."""

    def test_unexpected_settlement_error_does_not_wedge_the_rollover(self) -> None:
        """Any failure in one org's settlement leaves the other orgs and later phases running."""
        from unittest import mock

        from world.currency import services
        from world.currency.models import OrgIncomeStream, OrgObligation
        from world.currency.services import process_income_stream, run_weekly_economy
        from world.societies.factories import OrganizationFactory

        liege = OrganizationFactory()
        orgs = [OrganizationFactory(), OrganizationFactory()]
        for org in orgs:
            stream = OrgIncomeStream.objects.create(
                organization=org, name="Land taxes", kind="domain_tax", gross_amount=1000
            )
            OrgObligation.objects.create(
                from_organization=org, to_organization=liege, name="Crown taxes", percent=20
            )
            process_income_stream(stream, 1000)
        real = services.settle_obligations

        def flaky(organization):
            if organization.pk == orgs[0].pk:
                msg = "boom"
                raise RuntimeError(msg)
            return real(organization)

        with mock.patch.object(services, "settle_obligations", side_effect=flaky):
            counts = run_weekly_economy()

        assert counts["obligations"] == 1
        assert "businesses" in counts
