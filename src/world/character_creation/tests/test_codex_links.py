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
        cls.imre = AccountFactory()
        cls.beginning_lore = CodexEntryFactory(name="The Weir at Low Water")
        cls.open_lore = CodexEntryFactory(name="Bread of the Ford", is_public=True)
        cls.tradition_lore = CodexEntryFactory(name="What the Wardens Keep")
        cls.path_lore = CodexEntryFactory(name="Walking the Reeds")
        cls.species_lore = CodexEntryFactory(name="The Reedfolk")
        cls.gift_lore = CodexEntryFactory(name="Speech of Rivers")
        cls.technique_lore = CodexEntryFactory(name="The First Current")
        cls.ritual_lore = CodexEntryFactory(name="The Mirrormasks")

        cls.beginning = BeginningsFactory(name="Ford-born")
        BeginningsCodexGrantFactory(beginnings=cls.beginning, entry=cls.beginning_lore)
        BeginningsCodexGrantFactory(beginnings=cls.beginning, entry=cls.open_lore)
        cls.tradition = TraditionFactory(name="Wardens of the Ford")
        BeginningTraditionFactory(beginning=cls.beginning, tradition=cls.tradition)
        TraditionCodexGrantFactory(tradition=cls.tradition, entry=cls.tradition_lore)
        cls.path = PathFactory(name="Path of Reeds", stage=PathStage.PROSPECT, is_active=True)
        PathCodexGrantFactory(path=cls.path, entry=cls.path_lore)
        cls.species = SpeciesFactory(name="Reedfolk", codex_entry=cls.species_lore)
        cls.gift = GiftFactory(name="River Tongue", codex_entry=cls.gift_lore)
        cls.technique = TechniqueFactory(
            gift=cls.gift,
            codex_entry=cls.technique_lore,
            action_template=get_standalone_cast_template(),
        )
        PathGiftGrantFactory(path=cls.path, gift=cls.gift).starter_techniques.add(cls.technique)
        NamingRitualConfig.objects.create(flavor_text="A draw.", codex_entry=cls.ritual_lore)

    def _client(self, account=None) -> APIClient:
        client = APIClient()
        if account is not None:
            client.force_authenticate(user=account)
        return client

    def _row(self, client: APIClient, url: str, pk: int) -> dict:
        response = client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return next(row for row in response.json() if row["id"] == pk)

    def _draft_of(self, account) -> int:
        return CharacterDraftFactory(
            account=account,
            selected_beginnings=self.beginning,
            selected_species=self.species,
            selected_path=self.path,
            selected_tradition=self.tradition,
        ).pk

    def _sent(self, account) -> dict[str, list[int]]:
        """The entry ids each part of creation sends this account, by the card it is on."""
        client = self._client(account)
        draft_id = self._draft_of(account)
        gifts = f"{CREATION}/gifts/?draft_id={draft_id}"
        techniques = f"{CREATION}/technique-options/?draft_id={draft_id}&gift_id={self.gift.pk}"
        traditions = f"{CREATION}/traditions/?beginning_id={self.beginning.pk}"
        draft = client.get(f"{CREATION}/drafts/{draft_id}/").json()
        single = {
            "species": self._row(client, f"{CREATION}/species/", self.species.pk),
            "gift": self._row(client, gifts, self.gift.pk),
            "technique": self._row(client, techniques, self.technique.pk),
            "ritual": client.get(f"{CREATION}/naming-ritual-config/").json(),
            "draft species": draft["selected_species"],
        }
        several = {
            "beginning": self._row(client, f"{CREATION}/beginnings/", self.beginning.pk),
            "tradition": self._row(client, traditions, self.tradition.pk),
            "path": self._row(client, f"{CREATION}/paths/", self.path.pk),
            "draft beginning": draft["selected_beginnings"],
            "draft tradition": draft["selected_tradition"],
            "draft path": draft["selected_path"],
        }
        sent = {card: list(row["codex_entry_ids"]) for card, row in several.items()}
        for card, row in single.items():
            entry_id = row["codex_entry_id"]
            sent[card] = [] if entry_id is None else [entry_id]
        return sent

    def _opens(self, account, entry_id: int) -> bool:
        return self._client(account).get(f"/api/codex/entries/{entry_id}/").status_code == 200

    def test_a_player_with_no_character_is_sent_only_entries_that_open(self) -> None:
        """Regression for #5689."""
        sent = self._sent(self.imre)

        dead = {
            card: ids
            for card, ids in sent.items()
            if any(not self._opens(self.imre, entry_id) for entry_id in ids)
        }
        self.assertEqual(dead, {})
        # The public entry the Beginning grants is still offered.
        self.assertEqual(sent["beginning"], [self.open_lore.pk])
        self.assertEqual(sent["draft beginning"], [self.open_lore.pk])

    def test_a_link_returns_when_staff_make_its_entry_public(self) -> None:
        """Regression for #5689."""
        url = f"{CREATION}/traditions/?beginning_id={self.beginning.pk}"
        client = self._client(self.imre)
        self.assertEqual(self._row(client, url, self.tradition.pk)["codex_entry_ids"], [])

        self.tradition_lore.is_public = True
        self.tradition_lore.save()

        self.assertEqual(
            self._row(client, url, self.tradition.pk)["codex_entry_ids"],
            [self.tradition_lore.pk],
        )

    def test_a_players_own_character_opens_the_link_for_that_player_alone(self) -> None:
        """Regression for #5689."""
        tenure = RosterTenureFactory()
        CharacterCodexKnowledgeFactory(
            roster_entry=tenure.roster_entry,
            entry=self.tradition_lore,
            status=CodexKnowledgeStatus.KNOWN,
        )

        # The one who knows it reads first, so nothing kept from that read reaches Imre.
        knows = self._sent(tenure.player_data.account)
        self.assertEqual(knows["tradition"], [self.tradition_lore.pk])
        self.assertEqual(knows["draft tradition"], [self.tradition_lore.pk])
        self.assertEqual(knows["path"], [])

        self.assertEqual(self._sent(self.imre)["tradition"], [])

    def test_staff_are_sent_every_entry_and_a_visitor_only_the_public_one(self) -> None:
        """Regression for #5689."""
        sent = self._sent(AccountFactory(is_staff=True))
        self.assertEqual(sent["species"], [self.species_lore.pk])
        self.assertEqual(sent["path"], [self.path_lore.pk])
        self.assertEqual(sent["gift"], [self.gift_lore.pk])
        self.assertEqual(sent["technique"], [self.technique_lore.pk])
        self.assertEqual(sent["ritual"], [self.ritual_lore.pk])
        self.assertCountEqual(sent["beginning"], [self.beginning_lore.pk, self.open_lore.pk])

        visitor = self._row(self._client(), f"{CREATION}/beginnings/", self.beginning.pk)
        self.assertEqual(visitor["codex_entry_ids"], [self.open_lore.pk])
