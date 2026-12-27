"""Fuzz: a credited writer is found by name on any database (#2980, ADR-0196).

From ``world.contributors.models``: a ``ContentContributor`` "exports to the lore repo and
loads on any database by natural key, which is what lets a fixture row name one without
depending on an account existing there", and its name is "free of an account on purpose".
"A null ``written_by`` means the prose is still a placeholder".
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core_management.content_fixtures import build_all, load_entries
from evennia_extensions.models import PlayerData
from world.contributors.factories import ContentContributorFactory
from world.roster.factories import PlayerDataFactory
from world.traits.models import Trait

#: A name as a person writes it: letters of any script, with spaces and marks inside.
names = st.from_regex(r"\A[^\W\d_](?:[^\W\d_]|[ '.-][^\W\d_]){0,30}\Z")


def _load_performance(credit_line: str) -> tuple[int, list]:
    """Load one skill entry, with ``credit_line`` in its header; (rows created, rows skipped)."""
    with tempfile.TemporaryDirectory() as folder:
        entry = Path(folder) / "skills" / "performance.md"
        entry.parent.mkdir()
        entry.write_text(
            "---\nname: Performance\ncategory: social\n"
            f"{credit_line}---\nCaptivating an audience.\n",
            encoding="utf-8",
        )
        result = build_all(Path(folder))
        created, _updated, _deferred = load_entries(result)
    return created, result.skipped


class ACreditNamesAPerson(HypothesisTestCase):
    @settings(max_examples=25)
    @given(name=names)
    @example(name="Tehom")
    @example(name="Mary-Ann O'Dell")
    def test_a_loaded_row_is_credited_to_the_contributor_of_that_name(self, name: str) -> None:
        """No account stands behind the name, and nothing else on the row is lost."""
        writer = ContentContributorFactory(name=name)
        ContentContributorFactory(name="Somebody Else Entirely")
        credit = json.dumps(name, ensure_ascii=False)

        self.assertEqual(_load_performance(f"written_by: {credit}\n"), (1, []))

        trait = Trait.objects.get(name="Performance")
        self.assertEqual(trait.written_by, writer)
        self.assertEqual(trait.description, "Captivating an audience.")
        self.assertFalse(PlayerData.objects.filter(contributor=writer).exists())

    def test_a_row_nobody_claims_loads_as_a_placeholder(self) -> None:
        """No writer and no reviewer is a state a row may be in, and so is a player who has
        no credit of their own."""
        self.assertEqual(_load_performance(""), (1, []))

        trait = Trait.objects.get(name="Performance")
        self.assertEqual(
            (trait.written_by, trait.written_on, trait.reviewed_by, trait.reviewed_on),
            (None, None, None, None),
        )
        self.assertIsNone(PlayerDataFactory().contributor)
