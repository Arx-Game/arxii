"""Journeys for moving a thread to another facet for gold (#6164).

Seren's style changes. She has a thread woven into the Spider facet, and pays to move it to the
Wolf facet, by the command and on the web.

A move costs 500 gold for every ten levels, never less than 500.
"""

from __future__ import annotations

from django.utils import timezone

from integration_tests.harness import JourneyCase
from world.currency.constants import COPPERS_PER_GOLD
from world.currency.services import get_or_create_purse, transfer
from world.magic.constants import TargetKind
from world.magic.factories import (
    FacetFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import Thread


class AThreadMovesForGold(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.seren = self.make_player("Seren", room=self.make_room("Seren's Room"))
        self.sheet = self.seren.sheet_data
        self.spider, self.wolf, self.crow = (
            FacetFactory(name=name) for name in ("Spider", "Wolf", "Crow")
        )
        self.thread = self._thread_on(self.spider, level=20)

    def _thread_on(self, facet, *, level: int) -> Thread:
        thread = ThreadFactory(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.FACET,
            target_facet=facet,
            target_trait=None,
            level=level,
        )
        self.seren.threads.invalidate()
        return thread

    def _gold(self, amount: int) -> None:
        purse = get_or_create_purse(self.sheet)
        transfer(amount=amount * COPPERS_PER_GOLD, reason="a purse", to_purse=purse)

    def _purse(self) -> int:
        purse = get_or_create_purse(self.sheet)
        purse.refresh_from_db()
        return purse.balance // COPPERS_PER_GOLD

    def test_a_level_20_thread_costs_1000_gold_to_move(self) -> None:
        self._gold(999)
        short = "Moving this thread costs 1000g, more than you have."
        self.assertIn(short, self.telnet(self.seren, "threads move Spider to Wolf"))
        refused = self.api_as(self.seren).post(
            f"/api/magic/threads/{self.thread.pk}/move/", {"facet": self.wolf.pk}, format="json"
        )
        self.assertEqual((refused.status_code, refused.json()["detail"]), (400, short))
        self.assertEqual(self._purse(), 999)
        self._gold(501)
        said = self.telnet(self.seren, "threads move Spider to Wolf")
        self.assertIn("Your thread moves from Spider to Wolf for 1000g.", said)
        self.thread.refresh_from_db()
        self.assertEqual((self.thread.target_facet, self.thread.level), (self.wolf, 20))
        self.assertEqual(self._purse(), 500)
        self.assertTrue(self.seren.threads.threads_of_kind(TargetKind.FACET))

    def test_the_web_moves_it_too_and_a_taken_facet_is_refused(self) -> None:
        self._gold(3000)
        self._thread_on(self.crow, level=0)
        client = self.api_as(self.seren)
        url = f"/api/magic/threads/{self.thread.pk}/"
        self.assertEqual(client.get(url).json()["move_cost"], 1000 * COPPERS_PER_GOLD)

        taken = client.post(f"{url}move/", {"facet": self.crow.pk}, format="json")
        self.assertEqual(taken.status_code, 400)
        self.assertEqual(self._purse(), 3000)

        moved = client.post(f"{url}move/", {"facet": self.wolf.pk}, format="json")
        self.assertEqual(moved.status_code, 200, moved.content)
        self.thread.refresh_from_db()
        self.assertEqual((self.thread.target_facet, self._purse()), (self.wolf, 2000))

    def test_the_price_follows_the_level_and_the_resonances_stay(self) -> None:
        self._gold(2000)
        client = self.api_as(self.seren)
        for facet, level, gold in ((self.crow, 9, 500), (self.wolf, 30, 1500)):
            self.thread.level = level
            self.thread.save(update_fields=["level"])
            before = client.get(f"/api/magic/threads/{self.thread.pk}/").json()["resonances"]
            self.assertTrue(before)
            purse = self._purse()
            said = self.telnet(self.seren, f"threads move {self.thread.pk} to {facet.name}")
            self.assertIn(f"to {facet.name} for {gold}g.", said)
            after = client.get(f"/api/magic/threads/{self.thread.pk}/").json()["resonances"]
            self.assertEqual(after, before)
            self.thread.refresh_from_db()
            self.assertEqual(self.thread.target_facet, facet)
            self.assertEqual(purse - self._purse(), gold)

    def test_a_thread_woven_a_moment_ago_holds_its_facet(self) -> None:
        self._gold(3000)
        self.assertTrue(self.seren.threads.threads_of_kind(TargetKind.FACET))
        ThreadFactory(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.FACET,
            target_facet=self.wolf,
            target_trait=None,
        )
        self.telnet(self.seren, "threads move Spider to Wolf")
        self.thread.refresh_from_db()
        self.assertEqual((self.thread.target_facet, self._purse()), (self.spider, 3000))

    def test_a_perk_made_for_its_facet_holds_it_there(self) -> None:
        self._gold(3000)
        perk = ThreadPerkFactory(target_kind=TargetKind.FACET, target_facet=self.spider)
        ThreadPerkHoldingFactory(thread=self.thread, perk=perk)
        self.seren.threads.invalidate()
        said = self.telnet(self.seren, "threads move Spider to Wolf")
        self.assertIn("This thread has a perk made for Spider. Refund that perk first.", said)
        self.assertEqual(self._purse(), 3000)

    def test_a_retired_thread_or_a_stranger_cannot_move_it(self) -> None:
        self._gold(3000)
        orrin = self.make_player("Orrin", room=self.seren.location)
        url = f"/api/magic/threads/{self.thread.pk}/move/"
        self.assertEqual(
            self.api_as(orrin).post(url, {"facet": self.wolf.pk}, format="json").status_code, 404
        )
        self.thread.retired_at = timezone.now()
        self.thread.save(update_fields=["retired_at"])
        self.seren.threads.invalidate()
        retired = self.api_as(self.seren).post(url, {"facet": self.wolf.pk}, format="json")
        self.assertIn(retired.status_code, (400, 404))
        self.thread.refresh_from_db()
        self.assertEqual((self.thread.target_facet, self._purse()), (self.spider, 3000))
