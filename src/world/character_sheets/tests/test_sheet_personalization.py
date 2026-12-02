"""A sheet read shows the player's own names (spec test seam, #4099)."""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.serializers import _build_magic, get_character_sheet_queryset
from world.conditions.factories import ConditionTemplateFactory
from world.items.factories import ItemTemplateFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    PriceFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import PriceComponentRequirement, Thread
from world.magic.services.technique_forms import next_perks_by_technique
from world.magic.services.thread_rows import write_resonance_rows


class SheetPersonalizationTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        gift = GiftFactory()
        CharacterGiftFactory(character=cls.sheet, gift=gift)
        cls.resonance = ResonanceFactory()
        cls.technique = TechniqueFactory(gift=gift, name="Scorch Lash", level=1)
        price = PriceFactory(
            name="Frost on the skin",
            power_bonus=4,
            inflicted_condition=ConditionTemplateFactory(name="Frostbitten fingers"),
        )
        PriceComponentRequirement.objects.create(
            restriction=price,
            item_template=ItemTemplateFactory(name="Shard of rime"),
            quantity=2,
        )
        CharacterTechniqueFactory(
            character=cls.sheet,
            technique=cls.technique,
            custom_name="Winterbite",
            custom_description="Flame gutters to white.",
            price=price,
        )
        Thread.objects.create(
            owner=cls.sheet,
            resonance=cls.resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_technique=cls.technique,
            level=1,
        )
        cls.next_perk = ThreadPerkFactory(
            name="Rime walks with you", resonance=cls.resonance, min_thread_level=30
        )

    def _technique_entry(self):
        sheet = get_character_sheet_queryset().get(pk=self.sheet.pk)
        sheet.character.threads.invalidate()
        magic = _build_magic(sheet)
        return magic["gifts"][0]["techniques"][0]

    def test_entry_shows_the_players_name_and_description(self) -> None:
        entry = self._technique_entry()
        self.assertEqual(entry["name"], "Winterbite")
        self.assertEqual(entry["catalog_name"], "Scorch Lash")
        self.assertEqual(entry["description"], "Flame gutters to white.")

    def test_entry_shows_price_and_next_perk(self) -> None:
        entry = self._technique_entry()
        self.assertEqual(entry["price"]["name"], "Frost on the skin")
        self.assertEqual(entry["price"]["consumes"], [{"name": "Shard of rime", "quantity": 2}])
        self.assertEqual(entry["price"]["inflicts"], "Frostbitten fingers")
        self.assertEqual(entry["next_perk"]["name"], "Rime walks with you")
        self.assertEqual(entry["next_perk"]["min_level"], 30)

    def test_build_magic_query_count_holds_with_a_priced_hold_and_technique_thread(
        self,
    ) -> None:
        """#4099 fix round 1: pin the query count for the fully-personalized case.

        The original pin (``test_viewset.py``'s ``test_magic_zero_queries``) uses a
        fixture with no price and no TECHNIQUE thread, so it could not prove the
        ``price``/``early_form`` select_related actually rides the existing prefetch
        once those rows are populated. This fixture has both, and its price consumes a
        component: ``price_components_by_price`` costs one fixed query for the whole
        sheet (the price's real cost, #4099), never one per hold. #5280 adds one fixed
        query: the anima ritual is read through the character's ritual knowledge, not
        a prefetch on the shared roster entry. #4458 adds one more: the held perks of every
        technique thread, read once for the whole sheet (the signature was a cached foreign
        key on the thread), so the cap is 7. ``SheetHeldPerksTests`` pins that it does not
        grow with the number of technique threads.
        """
        sheet = get_character_sheet_queryset().get(pk=self.sheet.pk)
        sheet.character.threads.invalidate()
        with CaptureQueriesContext(connection) as ctx:
            _build_magic(sheet)
        self.assertLessEqual(
            len(ctx.captured_queries),
            7,
            f"_build_magic issued {len(ctx.captured_queries)} queries: "
            f"{[q['sql'] for q in ctx.captured_queries]}",
        )


class NextPerksByTechniqueTieBreakTests(TestCase):
    """#4099 fix round 1: several perks ahead of one TECHNIQUE thread pick deterministically.

    A thread holds one anchor (#5123), so a technique has one thread and the perks
    it can open are the ones gated on its leading resonance. The nearest wins by
    ``min_thread_level``, then name, so the pick never depends on catalog order.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        gift = GiftFactory()
        CharacterGiftFactory(character=cls.sheet, gift=gift)
        cls.technique = TechniqueFactory(gift=gift, name="Scorch Lash", level=1)
        cls.resonance = ResonanceFactory()
        cls.other_resonance = ResonanceFactory()

    def _thread(self) -> None:
        thread = Thread.objects.create(
            owner=self.sheet,
            resonance=self.resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_technique=self.technique,
            level=1,
        )
        write_resonance_rows(thread, [self.resonance])

    def test_picks_the_lowest_min_thread_level(self) -> None:
        self._thread()
        ThreadPerkFactory(name="<perk far>", resonance=self.resonance, min_thread_level=60)
        ThreadPerkFactory(name="<perk near>", resonance=self.resonance, min_thread_level=30)
        ThreadPerkFactory(
            name="<perk other resonance>",
            resonance=self.other_resonance,
            min_thread_level=10,
        )

        result = next_perks_by_technique(self.sheet.character)

        self.assertEqual(result[self.technique.pk]["name"], "<perk near>")
        self.assertEqual(result[self.technique.pk]["min_level"], 30)

    def test_ties_on_level_break_by_name(self) -> None:
        self._thread()
        ThreadPerkFactory(name="<perk zed>", resonance=self.resonance, min_thread_level=30)
        ThreadPerkFactory(name="<perk able>", resonance=self.resonance, min_thread_level=30)

        result = next_perks_by_technique(self.sheet.character)

        self.assertEqual(result[self.technique.pk]["name"], "<perk able>")


class SheetHeldPerksTests(TestCase):
    """#4458: the sheet lists every active perk a technique's thread holds, in fixed queries."""

    @staticmethod
    def _sheet_with_perked_techniques(count: int):
        """A sheet knowing ``count`` techniques, each with a live thread holding two perks."""
        sheet = CharacterSheetFactory()
        gift = GiftFactory()
        CharacterGiftFactory(character=sheet, gift=gift)
        resonance = ResonanceFactory()
        for index in range(count):
            technique = TechniqueFactory(gift=gift, name=f"<technique {index}>", level=1)
            CharacterTechniqueFactory(character=sheet, technique=technique)
            thread = Thread.objects.create(
                owner=sheet,
                resonance=resonance,
                target_kind=TargetKind.TECHNIQUE,
                target_technique=technique,
                level=10,
            )
            write_resonance_rows(thread, [resonance])
            for perk_name in ("one", "two"):
                perk = ThreadPerkFactory(
                    name=f"<perk {perk_name} {sheet.pk} {index}>",
                    description=f"<perk {perk_name} description>",
                    flat_intensity_delta=2,
                    narrative_snippet=f"<perk {perk_name} snippet>",
                )
                ThreadPerkHoldingFactory(thread=thread, perk=perk)
        return sheet

    @staticmethod
    def _build(sheet):
        sheet = get_character_sheet_queryset().get(pk=sheet.pk)
        sheet.character.threads.invalidate()
        with CaptureQueriesContext(connection) as ctx:
            magic = _build_magic(sheet)
        return magic, len(ctx.captured_queries)

    def test_every_active_perk_shows_staff_text_beside_the_players_own(self) -> None:
        sheet = CharacterSheetFactory()
        gift = GiftFactory()
        CharacterGiftFactory(character=sheet, gift=gift)
        resonance = ResonanceFactory()
        technique = TechniqueFactory(gift=gift, name="<technique>", level=1)
        CharacterTechniqueFactory(character=sheet, technique=technique)
        thread = Thread.objects.create(
            owner=sheet,
            resonance=resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_technique=technique,
            level=10,
        )
        write_resonance_rows(thread, [resonance])
        base = ThreadPerkFactory(
            name="<perk base>",
            description="<perk base description>",
            flat_intensity_delta=2,
            narrative_snippet="<perk base snippet>",
        )
        upgrade = ThreadPerkFactory(name="<perk upgrade>", requires=base)
        ThreadPerkHoldingFactory(
            thread=thread,
            perk=base,
            custom_name="<own base name>",
            custom_description="<own base description>",
            points_spent=4,
        )
        ThreadPerkHoldingFactory(thread=thread, perk=upgrade)
        ThreadPerkHoldingFactory(
            thread=thread,
            perk=ThreadPerkFactory(name="<perk refunded>"),
            refunded_at=timezone.now(),
        )

        entry = self._build(sheet)[0]["gifts"][0]["techniques"][0]

        self.assertEqual([p["name"] for p in entry["perks"]], ["<perk base>", "<perk upgrade>"])
        first, second = entry["perks"]
        self.assertEqual(first["description"], "<perk base description>")
        self.assertEqual(first["custom_name"], "<own base name>")
        self.assertEqual(first["custom_description"], "<own base description>")
        self.assertEqual(first["intensity_delta"], 2)
        self.assertEqual(first["narrative_snippet"], "<perk base snippet>")
        # An upgrade she has not named shows the text she wrote for the perk it requires.
        self.assertEqual(second["custom_name"], "<own base name>")

    def test_a_technique_without_a_held_perk_lists_none(self) -> None:
        sheet = CharacterSheetFactory()
        gift = GiftFactory()
        CharacterGiftFactory(character=sheet, gift=gift)
        CharacterTechniqueFactory(character=sheet, technique=TechniqueFactory(gift=gift, level=1))

        entry = self._build(sheet)[0]["gifts"][0]["techniques"][0]

        self.assertEqual(entry["perks"], [])

    def test_query_count_does_not_grow_with_the_number_of_technique_threads(self) -> None:
        one = self._build(self._sheet_with_perked_techniques(1))[1]
        three = self._build(self._sheet_with_perked_techniques(3))[1]
        self.assertEqual(one, three)
