"""A read that overlaps a write never leaves the old rows in a shared list (#5370).

One character's sheet, and two requests that overlap on it. The order of every step is fixed:
the write runs from inside the read, on a thread of its own that the read waits for, so nothing
here depends on timing. Both threads use the test's own database connection. Where a read stands
for one on another connection, the rows that connection could not see yet are named.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest import mock

from django.db import connections, transaction
from django.db.models import Prefetch, prefetch_related_objects
from django.test import TestCase, tag
from evennia.utils.idmapper.models import flush_cache
from rest_framework.test import APIClient

from evennia_extensions.cached_property import fill_cold_lists
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.serializers import get_character_sheet_queryset
from world.classes.factories import CharacterClassLevelFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import CharacterDistinction, Distinction
from world.goals.factories import CharacterGoalFactory
from world.magic.constants import GlimpseTagAxis
from world.magic.factories import CharacterAuraFactory, GlimpseTagFactory
from world.magic.models import CharacterGlimpseTag, GlimpseTag
from world.magic.services.glimpse import set_glimpse_tags

#: What the character sheet's serializer reads its cards and its Glimpse picks with.
CARDS = Prefetch(
    "distinctions",
    queryset=CharacterDistinction.objects.select_related("distinction"),
    to_attr="cached_distinctions",
)
PICKS = Prefetch(
    "glimpse_tags",
    queryset=CharacterGlimpseTag.objects.select_related("tag"),
    to_attr="cached_glimpse_tags",
)


def on_another_thread(work: Callable[[], object]) -> None:
    """Run ``work`` to its end on another thread, as a second request the server handles."""
    shared = connections["default"]

    def request() -> None:
        connections["default"] = shared
        work()

    shared.inc_thread_sharing()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(request).result()
    finally:
        shared.dec_thread_sharing()


def overlapped(
    lookup: Prefetch,
    meanwhile: Callable[[], object] = lambda: None,
    *,
    unseen: Collection[int] = (),
) -> Prefetch:
    """``lookup``, with ``meanwhile`` run after its query and before its rows are kept.

    ``unseen`` are rows another transaction has written and not committed, which a read on a
    connection of its own does not get.
    """

    class Overlapped(type(lookup.queryset)):
        def _fetch_all(self) -> None:
            is_first = self._result_cache is None
            super()._fetch_all()
            if is_first:
                self._result_cache = [row for row in self._result_cache if row.pk not in unseen]
                meanwhile()

    queryset = lookup.queryset.all()
    queryset.__class__ = Overlapped
    return Prefetch(lookup.prefetch_through, queryset=queryset, to_attr=lookup.to_attr)


@tag("regression")
class AReadThatOverlapsAWrite(TestCase):
    """The sheet lists what is stored after the write, and a repeat look reads nothing."""

    @classmethod
    def setUpTestData(cls) -> None:
        sheet = CharacterSheetFactory()
        CharacterAuraFactory(character=sheet)
        cls.sheet_pk = sheet.pk
        cls.card_pk = DistinctionFactory(name="Bereft").pk
        cls.pick_pk = GlimpseTagFactory(axis=GlimpseTagAxis.TONE).pk
        flush_cache()

    def setUp(self) -> None:
        self.sheet = CharacterSheet.objects.get(pk=self.sheet_pk)

    def commit(self, write: Callable[[], object]) -> None:
        """Run ``write`` on another thread, in a transaction of its own that commits."""

        def request() -> None:
            with self.captureOnCommitCallbacks(execute=True):
                write()

        on_another_thread(request)

    def grant_card(self) -> CharacterDistinction:
        return CharacterDistinctionFactory(
            character=self.sheet, distinction=Distinction.objects.get(pk=self.card_pk)
        )

    def assert_listed(self, owner: Any, name: str, expected: list[int]) -> None:
        """The list holds ``expected``, and a look after that asks the database nothing."""
        self.assertEqual([row.pk for row in getattr(owner, name)], expected)
        with self.assertNumQueries(0):
            self.assertEqual([row.pk for row in getattr(owner, name)], expected)

    def cards_held(self) -> list[int]:
        return list(
            CharacterDistinction.objects.filter(character=self.sheet).values_list("pk", flat=True)
        )

    def cards_on_the_page(self) -> list[str]:
        """The names of the cards the character sheet page answers staff with."""
        client = APIClient()
        client.force_authenticate(AccountFactory(is_staff=True))
        page = client.get(f"/api/character-sheets/{self.sheet_pk}/")
        self.assertEqual(page.status_code, 200)
        return [card["name"] for card in page.data["distinctions"]]

    def test_a_card_granted_while_the_sheet_page_is_read(self) -> None:
        """Regression for #5370. The page queried before the grant and kept its rows after it,
        so the pages read later listed the old cards."""
        page_rows = get_character_sheet_queryset()
        page_rows._prefetch_related_lookups = tuple(
            overlapped(lookup, lambda: self.commit(self.grant_card))
            if isinstance(lookup, Prefetch) and lookup.to_attr == CARDS.to_attr
            else lookup
            for lookup in page_rows._prefetch_related_lookups
        )
        with mock.patch(
            "world.character_sheets.views.get_character_sheet_queryset", return_value=page_rows
        ):
            self.cards_on_the_page()

        self.assertEqual(self.cards_on_the_page(), ["Bereft"])
        self.assert_listed(self.sheet, "cached_distinctions", self.cards_held())

    def test_a_page_read_that_ends_after_the_grant_commits(self) -> None:
        """Regression for #5370. The page began while the grant was waiting to commit, on a
        connection that could not see it, and kept its rows after the commit."""
        with self.captureOnCommitCallbacks() as on_commit:
            on_another_thread(self.grant_card)

        def commit_the_grant() -> None:
            for hook in on_commit:
                on_another_thread(hook)

        prefetch_related_objects(
            [self.sheet], overlapped(CARDS, commit_the_grant, unseen=self.cards_held())
        )

        self.assertEqual(len(self.cards_held()), 1)
        self.assert_listed(self.sheet, "cached_distinctions", self.cards_held())

    def test_a_page_read_that_ends_before_the_picks_commit(self) -> None:
        """Regression for #5370. The page kept the old Glimpse picks before the save of the
        new ones committed, and the commit did not drop them."""
        aura = self.sheet.aura
        pick = GlimpseTag.objects.get(pk=self.pick_pk)
        with self.captureOnCommitCallbacks(execute=True):
            on_another_thread(lambda: set_glimpse_tags(aura, [pick], axis=GlimpseTagAxis.TONE))
            saved = list(CharacterGlimpseTag.objects.filter(aura=aura).values_list("pk", flat=True))
            prefetch_related_objects([aura], overlapped(PICKS, unseen=saved))

        self.assertEqual(len(saved), 1)
        self.assert_listed(aura, "cached_glimpse_tags", saved)

    def test_a_page_read_after_a_grant_was_rolled_back(self) -> None:
        """The page keeps the rows it reads after the rollback, so the next look asks nothing."""
        with transaction.atomic():
            self.grant_card()
            transaction.set_rollback(True)

        prefetch_related_objects([self.sheet], overlapped(CARDS))

        with self.assertNumQueries(0):
            self.assertEqual(self.sheet.cached_distinctions, [])

    def test_a_goal_saved_while_the_sheet_reads_its_own_list(self) -> None:
        """Regression for #5370. A list cleared through ``related_cache_fields`` kept the rows
        it had asked for before the goal was saved."""
        read = CharacterSheet.goal_rows.func

        def read_then_overlap(sheet: CharacterSheet) -> list:
            rows = read(sheet)
            self.commit(lambda: CharacterGoalFactory(character=sheet))
            return rows

        with mock.patch.object(CharacterSheet.goal_rows, "func", read_then_overlap):
            self.assertEqual(self.sheet.goal_rows, [])

        self.assertEqual(self.sheet.goals.count(), 1)
        self.assert_listed(self.sheet, "goal_rows", [self.sheet.goals.get().pk])

    def test_a_level_gained_while_the_level_is_read(self) -> None:
        """Regression for #5370. The level worked out from the old rows was kept after the rows
        themselves were dropped."""
        read = CharacterSheet.cached_character_class_levels.func

        def read_then_overlap(sheet: CharacterSheet) -> list:
            rows = read(sheet)
            self.commit(lambda: CharacterClassLevelFactory(character=sheet, level=5))
            return rows

        with mock.patch.object(
            CharacterSheet.cached_character_class_levels, "func", read_then_overlap
        ):
            self.assertEqual(self.sheet.current_level, 0)

        self.assertEqual(self.sheet.current_level, 5)
        with self.assertNumQueries(0):
            self.assertEqual(self.sheet.current_level, 5)

    def test_a_card_granted_while_many_sheets_are_read_together(self) -> None:
        """Regression for #5370. A batch read of one list for several owners kept the rows it
        had asked for before the grant."""

        def load(pks: list[int]) -> list[tuple[int, CharacterDistinction]]:
            rows = list(CharacterDistinction.objects.filter(character_id__in=pks))
            self.commit(self.grant_card)
            return [(row.character_id, row) for row in rows]

        fill_cold_lists([self.sheet], "cached_distinctions", load)

        self.assertEqual(len(self.cards_held()), 1)
        self.assert_listed(self.sheet, "cached_distinctions", self.cards_held())
