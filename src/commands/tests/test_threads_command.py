"""Tests for the threads namespace command (#1993)."""

from __future__ import annotations

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext


def _list_threads(sheet) -> str:
    """What the listing action says for this sheet's character."""
    from actions.definitions.thread_perks import ListThreadsAction

    return ListThreadsAction().run(actor=sheet.character).message


class CmdThreadsListTests(TestCase):
    """threads list shows the caller's active threads."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory, ThreadFactory
        from world.traits.factories import TraitFactory

        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.trait = TraitFactory()
        cls.thread = ThreadFactory(
            owner=cls.sheet,
            resonance=cls.resonance,
            target_kind="TRAIT",
            target_trait=cls.trait,
            level=10,
        )

    def test_list_shows_threads(self) -> None:
        msg = _list_threads(self.sheet)
        self.assertIn("TRAIT", msg.upper())

    def test_list_no_threads(self) -> None:
        from world.magic.models import Thread

        Thread.objects.filter(owner=self.sheet).delete()
        self.assertIn("no active threads", _list_threads(self.sheet).lower())


class CmdThreadsListRelationshipLabelQueryCountTests(TestCase):
    """`threads list` prefetches RELATIONSHIP_TRACK anchor labels (#3957 review Important 4).

    `anchor_label_for` used to call `side.open_labels().first()` per thread — a fresh
    filtered query per RELATIONSHIP_TRACK thread listed. Pins the query count flat
    across N such threads.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory, ThreadFactory
        from world.relationships.factories import RelationshipLabelFactory, RelationshipTypeFactory

        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.rel_type = RelationshipTypeFactory(name="Loyalty")
        cls.threads = []
        for _ in range(3):
            thread = ThreadFactory(
                owner=cls.sheet,
                resonance=cls.resonance,
                as_track_thread=True,
                level=2,
            )
            RelationshipLabelFactory(relationship=thread.target_relationship, type=cls.rel_type)
            cls.threads.append(thread)

    def _queries_for_list(self) -> tuple[int, str]:
        with CaptureQueriesContext(connection) as queries:
            msg = _list_threads(self.sheet)
        return len(queries), msg

    def test_query_count_flat_across_relationship_threads(self) -> None:
        from world.magic.factories import ThreadFactory
        from world.magic.models import Thread
        from world.relationships.factories import RelationshipLabelFactory

        Thread.objects.filter(owner=self.sheet).exclude(pk=self.threads[0].pk).delete()
        _list_threads(self.sheet)  # the first run warms the character's own caches
        count_one, msg_one = self._queries_for_list()
        self.assertIn(self.rel_type.name, msg_one)

        # Restore three threads and confirm the query count doesn't scale with N.
        Thread.objects.filter(owner=self.sheet).delete()
        for _ in range(3):
            thread = ThreadFactory(
                owner=self.sheet,
                resonance=self.resonance,
                as_track_thread=True,
                level=2,
            )
            RelationshipLabelFactory(relationship=thread.target_relationship, type=self.rel_type)
        count_many, msg_many = self._queries_for_list()
        self.assertEqual(msg_many.count(self.rel_type.name), 3)
        self.assertEqual(count_many, count_one)
