"""Staff edits and thread deletions reach what a perk reads (#4458).

Perk rows are identity-mapped, so a list parked on one by an earlier page load or roll is
read again by every later one. Each test here loads the list first, as a running server has,
then makes the change.
"""

from __future__ import annotations

from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory, TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.covenants.factories import (
    VowSituationalPerkFactory,
    VowSituationalPerkRungFactory,
    VowSituationalPerkSituationFactory,
)
from world.covenants.perks.constants import PerkEffectKind, Situation
from world.covenants.perks.services import applicable_perks
from world.magic.admin import ThreadAdmin, ThreadPerkAdmin
from world.magic.factories import (
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    ThreadPerkLimitFactory,
)
from world.magic.models import Thread
from world.magic.models.perks import ThreadPerk
from world.magic.services.perks import perk_cost, sync_thread_perks


def _staff_request():
    request = RequestFactory().get("/admin/")
    request.user = AccountFactory(is_staff=True, is_superuser=True)
    return request


@tag("regression")
class ALimitAddedAfterThePerkListWasReadLowersTheCostTests(TestCase):
    def test_the_cost_halves_once_a_half_time_limit_is_added(self) -> None:
        """Regression for #4458. The admin list parked the old limits on the perk for good.

        A TARGET limit met half the time halves a perk's cost, so a perk of 8 costs 4.
        """
        perk = ThreadPerkFactory(value=8)
        listed = list(ThreadPerkAdmin(ThreadPerk, AdminSite()).get_queryset(_staff_request()))
        self.assertIn(perk, listed)
        self.assertEqual(perk_cost(perk), 8)

        ThreadPerkLimitFactory(perk=perk, frequency_tenths=5)

        self.assertEqual(perk_cost(perk), 4)


@tag("regression")
class ASituationAddedAfterARollGatesTheRowTests(TestCase):
    def test_a_row_stops_firing_once_it_needs_a_situation_that_does_not_hold(self) -> None:
        """Regression for #4458. A roll parked the row's old situations on it for good.

        The holder is in no fight, so "at range" does not hold for her.
        """
        thread = ThreadFactory(level=20)
        perk = ThreadPerkFactory()
        ThreadPerkHoldingFactory(thread=thread, perk=perk)
        row = VowSituationalPerkFactory(
            covenant_role=None, focus_pick=perk, effect_kind=PerkEffectKind.POWER_BONUS
        )

        def fired() -> list:
            found = applicable_perks(
                thread.owner, effect_kind=PerkEffectKind.POWER_BONUS, resolution=None, target=None
            )
            return [firing.perk for firing in found]

        self.assertEqual(fired(), [row])

        VowSituationalPerkSituationFactory(perk=row, situation=Situation.AT_RANGE)

        self.assertEqual(fired(), [])


@tag("regression")
class ARungAddedAfterARollIsReadByTheNextRollTests(TestCase):
    def test_the_row_lists_a_rung_added_after_it_was_rolled(self) -> None:
        """Regression for #4458. A roll parked the row's old rungs on it for good."""
        thread = ThreadFactory(level=20)
        perk = ThreadPerkFactory()
        ThreadPerkHoldingFactory(thread=thread, perk=perk)
        row = VowSituationalPerkFactory(
            covenant_role=None, focus_pick=perk, effect_kind=PerkEffectKind.POWER_BONUS
        )
        found = applicable_perks(
            thread.owner, effect_kind=PerkEffectKind.POWER_BONUS, resolution=None, target=None
        )
        self.assertEqual([firing.perk for firing in found], [row])
        self.assertEqual(row.cached_rungs, [])

        VowSituationalPerkRungFactory(
            perk=row, rung_number=1, extra_situation=Situation.AT_RANGE, magnitude_tenths=30
        )

        self.assertEqual([rung.rung_number for rung in row.cached_rungs], [1])


@tag("regression")
class ADeletedThreadTakesItsPerkConditionsWithItTests(TestCase):
    def test_the_condition_is_gone_once_staff_delete_the_thread(self) -> None:
        """Regression for #4458. The holding went with the thread and the condition stayed."""
        template = ConditionTemplateFactory()
        thread = ThreadFactory()
        ThreadPerkHoldingFactory(thread=thread, perk=ThreadPerkFactory(condition_template=template))
        sync_thread_perks(thread.owner)
        character = thread.owner.character
        self.assertTrue(
            ConditionInstance.objects.filter(target=character, condition=template).exists()
        )

        ThreadAdmin(Thread, AdminSite()).delete_model(_staff_request(), thread)

        self.assertFalse(
            ConditionInstance.objects.filter(target=character, condition=template).exists()
        )
