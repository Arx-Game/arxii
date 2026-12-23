"""Creation offers a codex link only for an entry the reader can open (#5689).

Imre has an account and no character. The creation lists he reads each hold a choice
with a codex entry behind it, and most of those entries are not public. Every entry id
he is sent must open through the codex, and an entry he cannot open must not be
mentioned. Staff then make an entry public, and its link is there on his next read.

What each reader may open comes from ADR-0221: public entries, plus the entries any
character on the account knows. Staff may open every entry (#3775).
"""

from __future__ import annotations

from django.test import TestCase, tag
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.factories import (
    BeginningsFactory,
    BeginningTraditionFactory,
    CharacterDraftFactory,
)
from world.classes.factories import PathFactory
from world.classes.models import PathStage
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import (
    BeginningsCodexGrantFactory,
    CharacterCodexKnowledgeFactory,
    CodexEntryFactory,
    PathCodexGrantFactory,
    TraditionCodexGrantFactory,
)
from world.codex.models import CodexEntry
from world.magic.factories import (
    GiftFactory,
    PathGiftGrantFactory,
    TechniqueFactory,
    TraditionFactory,
)
from world.magic.seeds_cast import get_standalone_cast_template
from world.roster.factories import RosterTenureFactory
from world.species.factories import SpeciesFactory
from world.tarot.models import NamingRitualConfig

CREATION = "/api/character-creation"


@tag("regression")
class CreationCodexLinkTests(TestCase):
    """Regression for #5689."""

    @classmethod
    def setUpTestData(cls) -> None:
        lore = {
            "open": CodexEntryFactory(name="Bread of the Ford", is_public=True),
            "beginning": CodexEntryFactory(name="The Weir at Low Water"),
            "tradition": CodexEntryFactory(name="What the Wardens Keep"),
            "path": CodexEntryFactory(name="Walking the Reeds"),
            "species": CodexEntryFactory(name="The Reedfolk"),
            "layered species": CodexEntryFactory(name="The Drowned"),
            "gift": CodexEntryFactory(name="Speech of Rivers"),
            "technique": CodexEntryFactory(name="The First Current"),
            "ritual": CodexEntryFactory(name="The Mirrormasks"),
        }
        beginning = BeginningsFactory(name="Ford-born")
        BeginningsCodexGrantFactory(beginnings=beginning, entry=lore["beginning"])
        BeginningsCodexGrantFactory(beginnings=beginning, entry=lore["open"])
        tradition = TraditionFactory(name="Wardens of the Ford")
        BeginningTraditionFactory(beginning=beginning, tradition=tradition)
        TraditionCodexGrantFactory(tradition=tradition, entry=lore["tradition"])
        path = PathFactory(name="Path of Reeds", stage=PathStage.PROSPECT, is_active=True)
        PathCodexGrantFactory(path=path, entry=lore["path"])
        species = SpeciesFactory(name="Reedfolk", codex_entry=lore["species"])
        drowned = SpeciesFactory(
            name="Drowned", is_layered=True, codex_entry=lore["layered species"]
        )
        gift = GiftFactory(name="River Tongue", codex_entry=lore["gift"])
        technique = TechniqueFactory(
            gift=gift,
            codex_entry=lore["technique"],
            action_template=get_standalone_cast_template(),
        )
        PathGiftGrantFactory(path=path, gift=gift).starter_techniques.add(technique)
        NamingRitualConfig.objects.create(flavor_text="A draw.", codex_entry=lore["ritual"])
        # Maren's character knows what the Wardens keep. Imre plays no character.
        maren = RosterTenureFactory()
        CharacterCodexKnowledgeFactory(
            roster_entry=maren.roster_entry,
            entry=lore["tradition"],
            status=CodexKnowledgeStatus.KNOWN,
        )
        readers = {
            "imre": AccountFactory(),
            "maren": maren.player_data.account,
            "staff": AccountFactory(is_staff=True),
        }
        drafts = {
            name: CharacterDraftFactory(
                account=account,
                selected_beginnings=beginning,
                selected_species=drowned,
                selected_base_species=species,
                selected_path=path,
                selected_tradition=tradition,
            )
            for name, account in readers.items()
        }
        cls.lore_ids = {card: entry.pk for card, entry in lore.items()}
        cls.reader_ids = {name: account.pk for name, account in readers.items()}
        cls.draft_ids = {name: draft.pk for name, draft in drafts.items()}
        cls.beginning_id = beginning.pk
        cls.tradition_id = tradition.pk
        cls.path_id = path.pk
        cls.species_id = species.pk
        cls.gift_id = gift.pk
        cls.technique_id = technique.pk
        flush_cache()

    def _client(self, reader: str) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=AccountDB.objects.get(pk=self.reader_ids[reader]))
        return client

    def _row(self, client: APIClient, url: str, pk: int) -> dict:
        response = client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return next(row for row in response.json() if row["id"] == pk)

    def _tradition_ids(self, reader: str) -> list[int]:
        """The entry ids the Tradition list sends this reader for the Wardens."""
        url = f"{CREATION}/traditions/?beginning_id={self.beginning_id}"
        return self._row(self._client(reader), url, self.tradition_id)["codex_entry_ids"]

    def _sent(self, reader: str) -> dict[str, list[int]]:
        """The entry ids each part of creation sends this reader, by the card it is on."""
        client = self._client(reader)
        draft_id = self.draft_ids[reader]
        gifts = f"{CREATION}/gifts/?draft_id={draft_id}"
        techniques = f"{CREATION}/technique-options/?draft_id={draft_id}&gift_id={self.gift_id}"
        draft = client.get(f"{CREATION}/drafts/{draft_id}/").json()
        several = {
            "beginning": self._row(client, f"{CREATION}/beginnings/", self.beginning_id),
            "path": self._row(client, f"{CREATION}/paths/", self.path_id),
            "draft beginning": draft["selected_beginnings"],
            "draft tradition": draft["selected_tradition"],
            "draft path": draft["selected_path"],
        }
        single = {
            "species": self._row(client, f"{CREATION}/species/", self.species_id),
            "gift": self._row(client, gifts, self.gift_id),
            "technique": self._row(client, techniques, self.technique_id),
            "ritual": client.get(f"{CREATION}/naming-ritual-config/").json(),
            "draft species": draft["selected_species"],
            "draft base species": draft["selected_base_species"],
        }
        sent = {card: sorted(row["codex_entry_ids"]) for card, row in several.items()}
        sent["tradition"] = self._tradition_ids(reader)
        for card, row in single.items():
            entry_id = row["codex_entry_id"]
            sent[card] = [] if entry_id is None else [entry_id]
        return sent

    def test_a_player_with_no_character_is_sent_only_entries_that_open(self) -> None:
        """Regression for #5689."""
        sent = self._sent("imre")

        client = self._client("imre")
        dead = {
            card: ids
            for card, ids in sent.items()
            if any(client.get(f"/api/codex/entries/{pk}/").status_code != 200 for pk in ids)
        }
        self.assertEqual(dead, {})
        # The one public entry is still offered, and nothing else is.
        offered = {card: ids for card, ids in sent.items() if ids}
        public = [self.lore_ids["open"]]
        self.assertEqual(offered, {"beginning": public, "draft beginning": public})

    def test_a_link_returns_when_staff_make_its_entry_public(self) -> None:
        """Regression for #5689."""
        self.addCleanup(flush_cache)
        self.assertEqual(self._tradition_ids("imre"), [])

        entry = CodexEntry.objects.get(pk=self.lore_ids["tradition"])
        entry.is_public = True
        entry.save()

        self.assertEqual(self._tradition_ids("imre"), [entry.pk])

    def test_a_players_own_character_opens_the_link_for_that_player_alone(self) -> None:
        """Regression for #5689."""
        # Maren reads first, so anything kept from that read would reach Imre.
        maren = self._sent("maren")
        known = [self.lore_ids["tradition"]]
        self.assertEqual(maren["tradition"], known)
        self.assertEqual(maren["draft tradition"], known)
        self.assertEqual(maren["path"], [])

        self.assertEqual(self._tradition_ids("imre"), [])

    def test_staff_are_sent_every_entry_and_a_visitor_only_the_public_one(self) -> None:
        """Regression for #5689."""
        lore = self.lore_ids
        both = sorted([lore["beginning"], lore["open"]])
        self.assertEqual(
            self._sent("staff"),
            {
                "beginning": both,
                "tradition": [lore["tradition"]],
                "path": [lore["path"]],
                "species": [lore["species"]],
                "gift": [lore["gift"]],
                "technique": [lore["technique"]],
                "ritual": [lore["ritual"]],
                "draft beginning": both,
                "draft tradition": [lore["tradition"]],
                "draft path": [lore["path"]],
                "draft species": [lore["layered species"]],
                "draft base species": [lore["species"]],
            },
        )

        visitor = self._row(APIClient(), f"{CREATION}/beginnings/", self.beginning_id)
        self.assertEqual(visitor["codex_entry_ids"], [lore["open"]])
