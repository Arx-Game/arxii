"""Non-discretionary house allowance (#2540): a share of surplus auto-splits among members.

Only *active piloted* members share — a member whose account logged in within
``ACTIVE_WEEK_LOGIN_DAYS``. Pure NPCs (no ``db_account``) and stale members are excluded.
"""

from datetime import timedelta

from django.test import TestCase, tag
from django.utils import timezone

from evennia_extensions.factories import AccountFactory
from world.currency.services import (
    distribute_allowance,
    get_or_create_purse,
    get_or_create_treasury,
)
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.stories.tests.played_by import play_as


def _pilot(persona, *, days_ago: int) -> None:
    """Attach an account to the persona's character with a login ``days_ago`` days back."""
    account = AccountFactory()
    account.last_login = timezone.now() - timedelta(days=days_ago)
    account.save(update_fields=["last_login"])
    play_as(account, persona.character_sheet)


class DistributeAllowanceTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.org = OrganizationFactory()
        cls.active = PersonaFactory()
        cls.stale = PersonaFactory()
        cls.npc = PersonaFactory()  # no account → never piloted
        for persona in (cls.active, cls.stale, cls.npc):
            OrganizationMembershipFactory(persona=persona, organization=cls.org, rank=2)
        _pilot(cls.active, days_ago=1)
        _pilot(cls.stale, days_ago=60)

    def setUp(self) -> None:
        self.treasury = get_or_create_treasury(self.org)
        self.treasury.balance = 1000
        self.treasury.save(update_fields=["balance"])

    def _purse(self, persona) -> int:
        purse = get_or_create_purse(persona.character_sheet)
        purse.refresh_from_db()
        return purse.balance

    @tag("regression")
    def test_a_member_nobody_is_logged_in_as_is_paid_through_the_tenure(self) -> None:
        """Regression for #5288. The allowance reads the member's account from the roster
        tenure, so a character with no puppeting session (``db_account`` None) is paid."""
        assert self.active.character_sheet.character.db_account is None
        result = distribute_allowance(organization=self.org, surplus=1000)
        self.assertEqual(result.member_count, 1)
        self.assertEqual(self._purse(self.active), 500)
