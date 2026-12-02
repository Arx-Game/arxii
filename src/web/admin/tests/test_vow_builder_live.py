"""The vow page's reads: who holds each pick and what an unsaved edit does to holders (#4880).

A holder is a vow thread holding the perk (``ThreadPerkHolding``, #4458), built straight
from factories. Built in ``setUp``: the sheet factories create Evennia objects, which
``setUpTestData`` cannot deepcopy.
"""

from __future__ import annotations

from django.test import TestCase
from django.utils import timezone

from web.admin.vow_builder import live
from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.constants import FocusPickLimitKind
from world.covenants.factories import (
    CovenantFactory,
    CovenantRoleFactory,
    VowFocusPickFactory,
    VowFocusPickLimitFactory,
    engage_vow_with_thread,
)
from world.magic.factories import ThreadPerkHoldingFactory
from world.magic.models import Thread


class _HolderCase(TestCase):
    def setUp(self) -> None:
        self.role = CovenantRoleFactory(name="Fulmination")
        self.kneel = VowFocusPickFactory(
            target_covenant_role=self.role, min_thread_level=30, name="Kneel", value=4
        )
        VowFocusPickLimitFactory(
            perk=self.kneel, kind=FocusPickLimitKind.TARGET, frequency_tenths=5
        )  # price 2
        self.halo = VowFocusPickFactory(
            target_covenant_role=self.role, min_thread_level=30, name="Static Halo", value=2
        )
        self.ysolde = self._holder("Ysolde")
        self.corvin = self._holder("Corvin")
        self.ysolde_kneel = self._hold(self.ysolde, self.kneel, points=2)
        self._hold(self.corvin, self.kneel, points=2)
        self._hold(self.corvin, self.halo, points=2)

    def _holder(self, key: str):
        sheet = CharacterSheetFactory(character__db_key=key)
        engage_vow_with_thread(
            sheet,
            self.role,
            covenant=CovenantFactory(covenant_type=self.role.covenant_type),
            thread_level=30,
        )
        return sheet

    def _hold(self, sheet, pick, *, points: int):
        thread = Thread.objects.get(owner=sheet, target_covenant_role=self.role)
        return ThreadPerkHoldingFactory(thread=thread, perk=pick, points_spent=points)


class HolderImpactTests(_HolderCase):
    def _by_name(self, impacts: list[live.HolderImpact]) -> dict[str, live.HolderImpact]:
        return {impact.holder_name: impact for impact in impacts}

    def test_an_unchanged_price_moves_nobody(self) -> None:
        self.assertEqual(live.holder_impact(self.role, {self.kneel.pk: 2}), [])

    def test_a_reprice_reaches_each_holder_with_what_they_hold(self) -> None:
        impacts = self._by_name(live.holder_impact(self.role, {self.kneel.pk: 3}))
        self.assertEqual(set(impacts), {"Ysolde", "Corvin"})
        self.assertEqual(
            [name for _, name, _ in impacts["Corvin"].chosen], ["Kneel", "Static Halo"]
        )

    def test_a_holder_with_a_retired_thread_is_not_counted(self) -> None:
        thread = Thread.objects.get(owner=self.ysolde, target_covenant_role=self.role)
        thread.retired_at = timezone.now()
        thread.save(update_fields=["retired_at"])
        impacts = self._by_name(live.holder_impact(self.role, {self.kneel.pk: 3}))
        self.assertEqual(set(impacts), {"Corvin"})

    def test_a_refunded_holding_is_not_counted(self) -> None:
        holding = self.ysolde_kneel
        holding.refunded_at = timezone.now()
        holding.save(update_fields=["refunded_at"])
        impacts = self._by_name(live.holder_impact(self.role, {self.kneel.pk: 3}))
        self.assertEqual(set(impacts), {"Corvin"})

    def test_holders_by_pick_counts_live_held_threads(self) -> None:
        self.assertEqual(live.holders_by_pick(self.role), {self.kneel.pk: 2, self.halo.pk: 1})

    def test_a_held_pick_cannot_be_deleted(self) -> None:
        names = live.undeletable_pick_names({self.kneel.pk, self.halo.pk})
        self.assertEqual(names, ["Kneel", "Static Halo"])
        self.assertEqual(live.undeletable_pick_names(set()), [])


class PickChangesTests(_HolderCase):
    def test_a_raise_names_the_pick_and_what_each_holder_paid(self) -> None:
        (change,) = live.pick_changes(self.role, {self.kneel.pk: 3, self.halo.pk: 2})
        self.assertEqual(
            change.headline, "Kneel's cost goes from 2 to 3 perk points. Two characters hold it."
        )
        lines = {line.impact.holder_name: line.text for line in change.holders}
        self.assertEqual(lines["Ysolde"], "2 points paid stay spent.")
        self.assertEqual(lines["Corvin"], "also holds Static Halo. 2 points paid stay spent.")

    def test_a_delete_names_the_holders_it_reaches(self) -> None:
        (change,) = live.pick_changes(self.role, {self.kneel.pk: None})
        self.assertEqual(change.headline, "Deleting Kneel reaches 2 holders.")


class DescriptionClauseTests(TestCase):
    def test_first_clause_lower_cased(self) -> None:
        self.assertEqual(live.description_clause("Ranged damage. Strikes far."), "ranged damage")

    def test_a_long_clause_is_cut_at_a_word(self) -> None:
        clause = live.description_clause("A" + " very" * 20)
        self.assertTrue(clause.endswith("..."))
        self.assertLessEqual(len(clause), live.CLAUSE_LENGTH + 3)

    def test_blank_stays_blank(self) -> None:
        self.assertEqual(live.description_clause(""), "")
