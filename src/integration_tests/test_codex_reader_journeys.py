"""Journeys for what a reader of the Codex is sent (#5700).

"The Buried King" is an entry that is not public. Ysmay knows it, Hobb does not, and Wren is
staff. Public texts link to it. Each journey reads one place that shows such a text as all
three: whoever can open the entry reads its name, and whoever cannot reads "???".
"""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any
from unittest.mock import patch

from django.test import tag
from evennia.objects.models import ObjectDB

from integration_tests.harness import JourneyCase
from web.tests.test_link_previews import FIXTURE_INDEX
from world.character_creation.factories import BeginningsFactory
from world.classes.models import PathStage
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import (
    BeginningsCodexGrantFactory,
    CharacterCodexKnowledgeFactory,
    CodexEntryFactory,
    TraditionCodexGrantFactory,
)
from world.magic.constants import MagicMilestoneKind
from world.magic.factories import MagicProgressionMilestoneFactory, TraditionFactory
from world.worship.factories import WorshipFeastDayFactory, WorshippedBeingFactory

NAME = "The Buried King"
LINK = f"[[{NAME}]]"
HIDDEN = "[[???]]"


class _TheReaders(JourneyCase):
    """Ysmay, who knows the entry, Hobb, who does not, and Wren, who is staff."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Reading Room")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        self.wren = self.make_player("Wren", room=room)
        staff = self.account_of(self.wren)
        staff.is_staff = True
        staff.save()
        self.king = CodexEntryFactory(
            name=NAME, summary="A crown.", lore_content="He sleeps in basalt.", is_public=False
        )
        CharacterCodexKnowledgeFactory(
            roster_entry=self.ysmay.sheet_data.roster_entry,
            entry=self.king,
            status=CodexKnowledgeStatus.KNOWN,
        )

    def read(self, reader: ObjectDB, path: str, **params: str) -> Any:
        """The path as the reader's own browser asks for it, playing that character."""
        response = self.api(self.account_of(reader)).get(
            path, params, headers={"X-Character-ID": str(reader.pk)}
        )
        self.assertEqual(response.status_code, 200, response.content)
        if reader == self.hobb:
            self.assertNotIn(NAME, response.content.decode())
        return response.json()

    def readers(self) -> tuple[tuple[ObjectDB, str], ...]:
        """Each reader, with the link as they should be sent it."""
        return ((self.ysmay, LINK), (self.hobb, HIDDEN), (self.wren, LINK))


@tag("regression")
class ALinkToAnEntryNotEveryoneCanOpen(_TheReaders):
    """One link, on each page that shows a Codex text."""

    def test_the_entry_and_the_list_of_entries(self) -> None:
        """Regression for #5700."""
        roads = CodexEntryFactory(
            name="Old Roads",
            summary=f"To {LINK}.",
            lore_content=f"They end at {LINK}.",
            mechanics_content=f"Ask of {LINK}.",
            quote=f"I saw {LINK}.",
            is_public=True,
        )
        for reader, link in self.readers():
            with self.subTest(reader=reader.key):
                page = self.read(reader, f"/api/codex/entries/{roads.pk}/")
                self.assertEqual(page["summary"], f"To {link}.")
                self.assertEqual(page["lore_content"], f"They end at {link}.")
                self.assertEqual(page["mechanics_content"], f"Ask of {link}.")
                self.assertEqual(page["quote"], f"I saw {link}.")
                can_open = link == LINK
                ref = {
                    "match_text": link,
                    "entry_id": self.king.pk if can_open else None,
                    "display_text": NAME if can_open else "???",
                    "accessible": can_open,
                }
                self.assertEqual(page["lore_links"], [ref])
                self.assertEqual(page["mechanics_links"], [ref])
                rows = {row["name"]: row for row in self.read(reader, "/api/codex/entries/")}
                self.assertEqual(rows["Old Roads"]["summary"], f"To {link}.")
                opened = self.api(self.account_of(reader)).get(
                    f"/api/codex/entries/{self.king.pk}/"
                )
                self.assertEqual(opened.status_code, 200 if can_open else 404)

    def test_the_stories_on_a_deitys_page(self) -> None:
        """Regression for #5700."""
        entry = CodexEntryFactory(name="The Reaper", is_public=True)
        WorshipFeastDayFactory(
            being=WorshippedBeingFactory(name="The Reaper", codex_entry=entry),
            ic_month=11,
            ic_day=2,
            name="Ash Night",
            lore=f"{LINK} burned.",
        )
        for reader, link in self.readers():
            with self.subTest(reader=reader.key):
                page = self.read(reader, f"/api/codex/entries/{entry.pk}/")
                stories = {part["name"]: part["body"] for part in page["companion"]["sections"]}
                self.assertEqual(stories["Ash Night"], f"{link} burned.")

    def test_the_perspectives_in_character_creation(self) -> None:
        """Regression for #5700."""
        opinion = CodexEntryFactory(
            name="Doorways", summary=f"Of {LINK}.", lore_content=f"They fear {LINK}."
        )
        beginnings = BeginningsFactory()
        tradition = TraditionFactory(is_active=True)
        BeginningsCodexGrantFactory(beginnings=beginnings, entry=opinion, is_perspective=True)
        TraditionCodexGrantFactory(tradition=tradition, entry=opinion, is_perspective=True)
        for kind, pk in (("beginnings", beginnings.pk), ("traditions", tradition.pk)):
            for reader, link in self.readers():
                with self.subTest(kind=kind, reader=reader.key):
                    (row,) = self.read(reader, f"/api/character-creation/{kind}/{pk}/perspectives/")
                    self.assertEqual(row["summary"], f"Of {link}.")
                    self.assertEqual(row["lore_content"], f"They fear {link}.")

    def test_the_magic_milestones(self) -> None:
        """Regression for #5700. Staff read every name here, as they did before."""
        MagicProgressionMilestoneFactory(
            stage=PathStage.PROSPECT,
            kind=MagicMilestoneKind.MOTIF,
            codex_entry=CodexEntryFactory(
                name="The Sign", summary=f"The sign of {LINK}.", is_public=True
            ),
        )
        for reader, link in self.readers():
            with self.subTest(reader=reader.key):
                stages = self.read(reader, "/api/magic/progression/")["stages"]
                summaries = [mark["summary"] for stage in stages for mark in stage["milestones"]]
                self.assertEqual(summaries, [f"The sign of {link}."])

    def test_the_preview_of_a_shared_link_is_the_same_for_every_player(self) -> None:
        """Regression for #5700. Anyone may be sent the link, so only staff read the name."""
        lore = CodexEntryFactory(name="Tombs", lore_content=f"Of {LINK}.", is_public=True)
        summary = CodexEntryFactory(
            name="Songs", summary=f"For {LINK}.", lore_content=None, is_public=True
        )
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        index = Path(folder.name) / "index.html"
        index.write_text(FIXTURE_INDEX, encoding="utf-8")
        with patch("web.views.INDEX_PATH", index):
            for reader, link in (
                (None, HIDDEN),
                (self.ysmay, HIDDEN),
                (self.hobb, HIDDEN),
                (self.wren, LINK),
            ):
                self.client.logout()
                if reader is not None:
                    self.client.force_login(self.account_of(reader))
                for entry, text in ((lore, f"Of {link}."), (summary, f"For {link}.")):
                    with self.subTest(reader=reader and reader.key, entry=entry.name):
                        page = self.client.get(f"/codex?entry={entry.pk}").content.decode()
                        self.assertIn(f'property="og:description" content="{text}"', page)
                        self.assertEqual(NAME in page, link == LINK)


@tag("regression")
class SearchingTheCodex(_TheReaders):
    """A search finds a word only where the reader can read it."""

    def found(self, reader: ObjectDB, word: str) -> list[str]:
        rows = self.read(reader, "/api/codex/entries/", search=word)
        return sorted(row["name"] for row in rows)

    def test_a_word_is_found_only_by_those_who_can_read_it(self) -> None:
        """Regression for #5700."""
        CodexEntryFactory(
            name="Old Roads", lore_content=f"The cobbles end at {LINK}.", is_public=True
        )
        learning = CodexEntryFactory(
            name="The Ninth Bell",
            summary="It is rung at dusk.",
            lore_content="It was cast from verdigris.",
            mechanics_content="It gives a tremor.",
            is_public=False,
        )
        CharacterCodexKnowledgeFactory(
            roster_entry=self.hobb.sheet_data.roster_entry,
            entry=learning,
            status=CodexKnowledgeStatus.UNCOVERED,
        )
        for word, hobbs in (
            # Hidden from Hobb: a linked entry's name, and the text of one he is learning.
            ("Buried", []),
            ("basalt", []),
            ("verdigris", []),
            ("tremor", []),
            # Read by Hobb: a public text, and what he is shown of the one he is learning.
            ("cobbles", ["Old Roads"]),
            ("dusk", ["The Ninth Bell"]),
            ("Ninth", ["The Ninth Bell"]),
        ):
            with self.subTest(word=word):
                self.assertEqual(self.found(self.hobb, word), hobbs)

        self.assertEqual(self.found(self.ysmay, "Buried"), ["Old Roads", NAME])
        self.assertEqual(self.found(self.ysmay, "basalt"), [NAME])
        self.assertEqual(self.found(self.wren, "Buried"), ["Old Roads", NAME])
        self.assertEqual(self.found(self.wren, "verdigris"), ["The Ninth Bell"])

        learnt = self.hobb.sheet_data.roster_entry.codex_knowledge.get(entry=learning)
        learnt.status = CodexKnowledgeStatus.KNOWN
        learnt.save()
        self.assertEqual(self.found(self.hobb, "verdigris"), ["The Ninth Bell"])
