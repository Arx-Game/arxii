"""Journeys: a character with no family takes a surname from a tarot card.

Marcus's player picks the Upbringing with no family. The Lineage stage asks for a card,
the browser shows each card with the surname it gives upright and reversed, and the
finished character carries that surname. Staff author the cards and the ritual's words.

The surnames come from ``TarotCard.get_surname``'s stated rule: a Major Arcana card gives
its Latin name, or ``N'`` and the Latin name when reversed; a Minor Arcana card gives its
suit in the singular, or ``Down`` and the suit in lower case when reversed.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.character_creation.constants import Stage
from world.character_creation.models import DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet
from world.tarot.constants import ArcanaType, TarotSuit
from world.tarot.models import NamingRitualConfig, TarotCard

PICK_A_CARD = "Select a tarot card for your surname"
CARDS_URL = "/api/character-creation/tarot-cards/"
RITUAL_URL = "/api/character-creation/naming-ritual-config/"

#: Each card's surname upright and reversed, by the rule in the module docstring.
SURNAMES = {
    "Draw Fool": ("Fatui", "N'Fatui"),
    "Three of Swords": ("Sword", "Downsword"),
    "Ace of Cups": ("Cup", "Downcup"),
    "Seven of Wands": ("Wand", "Downwand"),
    "King of Coins": ("Coin", "Downcoin"),
}


class DrawingASurname(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory()
        # The base makes "Draw Fool", a Major Arcana card whose Latin name is Fatui.
        self._setup_finalization_base(self, prefix="Draw", height_min=700, height_max=800)
        for name, suit, rank in (
            ("Three of Swords", TarotSuit.SWORDS, 3),
            ("Ace of Cups", TarotSuit.CUPS, 1),
            ("Seven of Wands", TarotSuit.WANDS, 7),
            ("King of Coins", TarotSuit.COINS, 14),
        ):
            TarotCard.objects.create(name=name, arcana_type=ArcanaType.MINOR, suit=suit, rank=rank)
        self.client = self.api(self.account)

    def _lineage_errors(self, draft) -> list[str]:
        body = self.client.get(f"/api/character-creation/drafts/{draft.pk}/").json()
        return body["stage_errors"].get(str(int(Stage.LINEAGE)), [])

    def _pick(self, draft, card_name: str, *, is_reversed: bool) -> str:
        """Pick a card on the Lineage stage; the surname the side panel then shows."""
        picked = self.client.patch(
            f"/api/character-creation/drafts/{draft.pk}/",
            {"draft_data": {"tarot_card_name": card_name, "tarot_reversed": is_reversed}},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        return picked.json()["surname"]

    def test_the_browser_shows_every_card_with_both_surnames(self) -> None:
        response = self.client.get(CARDS_URL)
        self.assertEqual(response.status_code, 200, response.content)
        shown = {
            row["name"]: (row["surname_upright"], row["surname_reversed"])
            for row in response.json()
        }
        self.assertEqual(shown, SURNAMES)

    def _marcus_with_no_card(self):
        draft = self._create_base_draft(first_name="Marcus")
        draft.draft_data.pop("tarot_card_name")
        draft.save()
        return draft

    def test_a_card_is_asked_for_and_completes_the_stage(self) -> None:
        draft = self._marcus_with_no_card()
        self.assertEqual(self._lineage_errors(draft), [PICK_A_CARD])
        for is_reversed in (False, True):
            self._pick(draft, "Three of Swords", is_reversed=is_reversed)
            self.assertEqual(self._lineage_errors(draft), [])

    def test_a_reversed_card_turns_the_surname(self) -> None:
        draft = self._marcus_with_no_card()
        for card_name, (upright, turned) in SURNAMES.items():
            self.assertEqual(self._pick(draft, card_name, is_reversed=False), upright)
            self.assertEqual(self._pick(draft, card_name, is_reversed=True), turned)

    def test_the_finished_character_carries_the_card(self) -> None:
        draft = self._marcus_with_no_card()
        self._pick(draft, "King of Coins", is_reversed=True)
        submitted = self.client.post(f"/api/character-creation/drafts/{draft.pk}/submit/")
        self.assertEqual(submitted.status_code, 201, submitted.content)
        application = DraftApplication.objects.get(draft=draft)
        staff = self.api(AccountFactory(is_staff=True))
        for step in ("claim", "approve"):
            told = staff.post(f"/api/character-creation/applications/{application.pk}/{step}/")
            self.assertEqual(told.status_code, 200, told.content)
        CharacterSheet.flush_instance_cache()
        sheet = CharacterSheet.objects.get(character__db_key="Marcus Downcoin")
        self.assertEqual(sheet.tarot_card.name, "King of Coins")
        self.assertTrue(sheet.tarot_reversed)

    def test_a_draft_with_no_beginning_says_what_comes_first(self) -> None:
        """No beginning, so no route to a family or a card yet (#5199)."""
        draft = self._create_base_draft()
        draft.selected_beginnings = None
        draft.selected_origin_template = None
        draft.save()
        self.assertEqual(self._lineage_errors(draft), ["Choose a beginning on Heritage first"])

    def test_the_ritual_reads_the_words_staff_wrote(self) -> None:
        default = self.client.get(RITUAL_URL)
        self.assertEqual(default.status_code, 200, default.content)
        self.assertIn("Mirrormask", default.json()["flavor_text"])
        self.assertIsNone(default.json()["codex_entry_id"])
        NamingRitualConfig.objects.create(flavor_text="The lamps gutter as you draw.")
        written = self.client.get(RITUAL_URL).json()
        self.assertEqual(
            written, {"flavor_text": "The lamps gutter as you draw.", "codex_entry_id": None}
        )

    def test_a_visitor_who_is_not_signed_in_is_refused(self) -> None:
        for url in (CARDS_URL, RITUAL_URL):
            self.assertEqual(self.api().get(url).status_code, 403, url)


class StaffAuthorTheDeck(AdminJourneyCase):
    """The admin refuses a card that could not give a surname."""

    def _add(self, **fields: object):
        url = reverse("admin:arxii_tarotcard_add")
        return self.client.post(url, self.change_post(url) | fields)

    def test_a_card_needs_what_its_surname_is_made_from(self) -> None:
        for fields, reason in (
            (
                {"arcana_type": ArcanaType.MAJOR, "suit": "", "latin_name": ""},
                "Major Arcana cards must have a latin_name.",
            ),
            (
                {"arcana_type": ArcanaType.MINOR, "suit": ""},
                "Minor Arcana cards must have a suit.",
            ),
            (
                {
                    "arcana_type": ArcanaType.MAJOR,
                    "suit": TarotSuit.SWORDS,
                    "latin_name": "Stultus",
                },
                "Major Arcana cards should not have a suit.",
            ),
        ):
            refused = self._add(name="The Fool", rank=0, **fields)
            self.assertContains(refused, reason)
        self.assertFalse(TarotCard.objects.filter(name="The Fool").exists())

        self._add(
            name="The Fool", rank=0, arcana_type=ArcanaType.MAJOR, suit="", latin_name="Stultus"
        )
        self._add(name="Three of Swords", rank=3, arcana_type=ArcanaType.MINOR, suit="swords")
        self.assertEqual(TarotCard.objects.get(name="The Fool").latin_name, "Stultus")
        self.assertEqual(TarotCard.objects.get(name="Three of Swords").suit, TarotSuit.SWORDS)

    def test_the_ritual_has_one_set_of_words(self) -> None:
        url = reverse("admin:arxii_namingritualconfig_add")
        blank = self.change_post(url)
        self.client.post(url, blank | {"flavor_text": "First."})
        second = self.client.post(url, blank | {"flavor_text": "Second."})
        self.assertEqual(second.status_code, 403)
        with self.assertRaises(ValidationError):  # the row itself refuses too
            NamingRitualConfig(flavor_text="Second.").clean()
        self.assertEqual(NamingRitualConfig.objects.get().flavor_text, "First.")
