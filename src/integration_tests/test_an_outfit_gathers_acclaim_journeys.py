"""Journeys for an outfit that gathers acclaim (#6160).

Seren saves four pieces as Funeral Best and shows it off. It gathers acclaim, which gives her
prestige and strengthens the menace worked into the gown while she wears it. She may change
half of it and keep the acclaim. A bigger change is a new outfit, and the old one comes back.

The numbers are ApostateCD's from the issue: every accent on the outfit gains 1 at 5 acclaim,
2 at 15, 3 at 45, 4 at 100 and 5 at 200. Each point of acclaim is 2 prestige.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

from django.test import tag
from django.utils import timezone

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import held_item, worn_by
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.events.factories import EventFactory
from world.game_clock.factories import GameClockFactory
from world.items.constants import (
    FASHION_PRESENTATION_CHECK_TYPE_NAME,
    FASHION_PRESENTATION_MODIFIER_TARGET_NAME,
    BodyRegion,
    EquipmentLayer,
)
from world.items.crafting.models import ItemAccent
from world.items.factories import (
    CraftedItemRecipeFactory,
    CraftingRecipeModifierFactory,
    ItemFacetFactory,
    TemplateSlotFactory,
)
from world.items.models import (
    AccentLevel,
    FashionPresentation,
    FashionShowing,
    ItemInstance,
    Outfit,
)
from world.items.services import fashion_presentation
from world.items.services.fashion_showcase import (
    record_showcase_showing,
    record_showing_engagement,
    settle_fashion_showings,
)
from world.items.services.outfit_acclaim import grant_outfit_acclaim
from world.items.services.usage import (
    destroy_consumed_item_instance,
    hard_delete_item_instance,
)
from world.items.tests.test_natural_weapon_refusals import claws_on
from world.magic.constants import TargetKind
from world.magic.factories import FacetFactory, ThreadFactory
from world.mechanics.factories import ModifierTargetFactory
from world.scenes.models import Persona
from world.seeds.modifier_values import seed_check_level_baselines
from world.societies.factories import SocietyFactory
from world.traits.factories import CheckOutcomeFactory

#: What a player reads of their own prestige.
RENOWN = "/api/personas/{}/renown/"

PIECES = {
    "Gown": BodyRegion.TORSO,
    "Gloves": BodyRegion.LEFT_HAND,
    "Boots": BodyRegion.FEET,
    "Veil": BodyRegion.FACE,
}


class _SerensOutfit(JourneyCase):
    """Seren wears four pieces, one of them menacing, and has saved them as Funeral Best."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Long Gallery")
        self.seren = self.make_player("Seren", room=self.hall)
        self.sheet = self.seren.sheet_data
        self.pieces = {name: self._piece(name, region) for name, region in PIECES.items()}
        self.menace = ModifierTargetFactory(name="menace", is_styleable=True)
        rung, _ = AccentLevel.objects.get_or_create(level=1, defaults={"name": "Subtle"})
        ItemAccent.objects.create(item_instance=self.pieces["Gown"], target=self.menace, level=rung)
        held_item(self.seren, "Cedar Wardrobe", is_wardrobe=True, is_container=True)
        for name in PIECES:
            self.telnet(self.seren, f"wear {name}")
        self.plain_prestige = self._prestige()
        self.telnet(self.seren, "outfit save Cedar Wardrobe as Funeral Best")
        self.outfit = Outfit.objects.get(name="Funeral Best")

    def _piece(self, name: str, region: str) -> ItemInstance:
        item = held_item(self.seren, name)
        TemplateSlotFactory(
            template=item.template, body_region=region, equipment_layer=EquipmentLayer.BASE
        )
        item.template.__dict__.pop("cached_slots", None)
        return item

    def _prestige(self) -> int:
        persona = self.sheet.primary_persona
        persona.refresh_from_db()
        return persona.prestige_from_items

    def _menace(self) -> int:
        return self.seren.equipped_items.crafted_modifier_total(self.menace)

    def _show_it_off(self, *, engaged: int = 0) -> None:
        showing = record_showcase_showing(self.sheet, scene=None, roll_success=True)
        self.assertIsNotNone(showing)
        for _ in range(engaged):
            record_showing_engagement(showing)
        settle_fashion_showings()
        self.outfit.refresh_from_db()

    def _card(self, outfit: Outfit) -> dict:
        page = self.api_as(self.seren).get(f"/api/items/outfits/?character_sheet={self.sheet.pk}")
        self.assertEqual(page.status_code, 200, page.content)
        return next(row for row in page.json()["results"] if row["id"] == outfit.pk)

    def _take_out(self, *names: str) -> str:
        said = ""
        for name in names:
            region = PIECES[name].value
            said = self.telnet(
                self.seren, f"outfit removeslot #{self.outfit.pk} region={region} layer=base"
            )
        return said

    def _pieces_of(self, outfit: Outfit) -> set[str]:
        return set(outfit.slots.values_list("item_instance__template__name", flat=True))


class FuneralBest(_SerensOutfit):
    def test_a_showing_gives_acclaim_and_acclaim_gives_prestige_while_worn(self) -> None:
        self._show_it_off(engaged=3)
        self.assertGreater(self.outfit.acclaim, 0)
        with_acclaim = self.plain_prestige + 2 * self.outfit.acclaim
        self.assertEqual(self._prestige(), with_acclaim)
        listed = self.telnet(self.seren, "outfit list")
        self.assertIn(f"Funeral Best (acclaim {self.outfit.acclaim}, worn)", listed)

        # Half of it is still Funeral Best. With one piece on, it is not.
        self.telnet(self.seren, "remove Gloves")
        self.telnet(self.seren, "remove Boots")
        self.assertEqual(self._prestige(), with_acclaim)
        self.telnet(self.seren, "remove Veil")
        self.assertEqual(self._prestige(), self.plain_prestige)
        self.assertFalse(self._card(self.outfit)["is_worn"])

        self.telnet(self.seren, "outfit wear Funeral Best")
        self.assertEqual(self._prestige(), with_acclaim)
        self.telnet(self.seren, "outfit undress")
        self.assertEqual(self._prestige(), 0)

    def test_its_card_tells_its_symbols_threads_and_last_showing(self) -> None:
        card = self._card(self.outfit)
        self.assertEqual((card["last_showcased"], card["symbols"], card["threads"]), (None, [], []))

        raven = FacetFactory(name="Raven")
        for name in ("Gown", "Veil"):
            ItemFacetFactory(item_instance=self.pieces[name], facet=raven)
            self.pieces[name].__dict__.pop("cached_item_facets", None)
        rose = ItemFacetFactory(item_instance=self.pieces["Boots"], facet__name="Rose")
        self.pieces["Boots"].__dict__.pop("cached_item_facets", None)
        thread = ThreadFactory(
            owner=self.sheet,
            target_kind=TargetKind.FACET,
            target_trait=None,
            target_facet=raven,
            name="Night's Wing",
            level=12,
        )
        # Somebody else's thread to a symbol on it is theirs, not hers.
        ThreadFactory(
            owner=self.make_player("Corvo", room=self.hall).sheet_data,
            target_kind=TargetKind.FACET,
            target_trait=None,
            target_facet=rose.facet,
            level=3,
        )
        self.seren.threads.invalidate()
        noon = datetime(1000, 12, 12, 12, tzinfo=UTC)
        GameClockFactory(anchor_ic_time=noon, anchor_real_time=timezone.now(), paused=True)
        self._show_it_off()

        card = self._card(self.outfit)
        self.assertEqual(card["last_showcased"], "Ending 12 (12/12/1000)")
        self.assertEqual(card["symbols"], ["Raven", "Rose"])
        self.assertEqual(card["threads"], [{"id": thread.pk, "name": "Night's Wing", "level": 12}])

    def test_acclaim_strengthens_the_accents_in_five_steps(self) -> None:
        bare = self._menace()
        self.assertEqual(bare, 1)
        reached = 0
        for acclaim, bonus in ((4, 0), (5, 1), (14, 1), (15, 2), (45, 3), (100, 4), (200, 5)):
            grant_outfit_acclaim(self.outfit, acclaim - reached)
            reached = acclaim
            self.assertEqual(self._menace(), bare + bonus, acclaim)
            self.assertEqual(self._card(self.outfit)["accent_bonus"], bonus, acclaim)
        self.telnet(self.seren, "remove Gown")
        self.assertEqual(self._menace(), 0)

    @tag("regression")
    def test_a_recipe_that_cancels_the_accent_still_takes_the_bonus(self) -> None:
        """Regression for #6160. A piece whose recipe took away what its accent gave was
        left out of the list, and adding the bonus to it raised an error."""
        gown = self.pieces["Gown"]
        crafted = CraftedItemRecipeFactory(item_instance=gown)
        CraftingRecipeModifierFactory(
            recipe=crafted.recipe, target=self.menace, base_value=-1, quality_scale_factor=0
        )
        gown.__dict__.pop("cached_crafted_recipes", None)
        self.assertEqual(self._menace(), 0)
        grant_outfit_acclaim(self.outfit, 15)
        self.assertEqual(self._menace(), 2)

    def test_half_may_change_and_one_more_makes_a_new_outfit(self) -> None:
        self._show_it_off(engaged=1)
        acclaim = self.outfit.acclaim
        self.assertEqual(self._card(self.outfit)["shown_count"], 4)
        self.assertIn("Slot removed.", self._take_out("Gloves", "Boots"))
        self.assertEqual(len(self._card(self.outfit)["shown_pieces"]), 4)

        said = self._take_out("Veil")
        self.assertIn("It is saved as a new outfit named Funeral Best (2).", said)
        new = Outfit.objects.get(name="Funeral Best (2)")
        self.assertEqual((new.acclaim, self._pieces_of(new)), (0, {"Gown"}))
        self.outfit.refresh_from_db()
        self.assertEqual(self.outfit.acclaim, acclaim)
        self.assertEqual(self._pieces_of(self.outfit), set(PIECES))

    @tag("regression")
    def test_each_showing_starts_the_count_again(self) -> None:
        """Regression for #6160: the second showing failed, because the first left an
        unfinished sum in place of her cachet."""
        self._show_it_off()
        self._take_out("Gloves", "Boots")
        self._show_it_off()
        self.assertIn("Slot removed.", self._take_out("Veil"))
        self.assertEqual(self._pieces_of(self.outfit), {"Gown"})
        self.assertFalse(Outfit.objects.filter(name="Funeral Best (2)").exists())

    def test_with_more_than_half_gone_it_cannot_be_worn_and_keeps_its_acclaim(self) -> None:
        self._show_it_off(engaged=1)
        self.telnet(self.seren, "outfit undress")
        for name in ("Gloves", "Boots"):
            self._lose(name)
        said = self.telnet(self.seren, "outfit wear Funeral Best")
        self.assertIn("You are not carrying: Gloves, Boots.", said)
        self.telnet(self.seren, "outfit undress")

        self._lose("Veil")
        said = self.telnet(self.seren, "outfit wear Funeral Best")
        self.assertIn("Some pieces of that outfit are missing.", said)
        self.assertFalse(worn_by(self.seren, self.pieces["Gown"]))
        acclaim = self.outfit.acclaim
        self.outfit.refresh_from_db()
        self.assertEqual((self.outfit.acclaim, acclaim > 0), (acclaim, True))

    def _lose(self, name: str) -> None:
        piece = self.pieces[name]
        piece.game_object.location = self.make_room(f"Far from the {name}")

    def test_an_entrance_shows_the_outfit_she_is_wearing(self) -> None:
        ActionTemplateFactory(name="Entrance", check_type=CheckTypeFactory())
        self.assertIn("the Funeral Best ensemble", self.telnet(self.seren, "showcase"))
        with force_check_outcome(CheckOutcomeFactory(name="Ok", success_level=1)):
            worn = self.telnet(self.seren, "entry")
        self.assertIn("You staked 1 cachet on a showcase.", worn)
        self.telnet(self.seren, "outfit undress")
        with force_check_outcome(CheckOutcomeFactory(name="Ok", success_level=1)):
            unworn = self.telnet(self.seren, "entry")
        self.assertNotIn("cachet", unworn)
        self.assertIn("You are not showcasing anything.", self.telnet(self.seren, "showcase"))
        self.assertEqual(FashionShowing.objects.get().statement_outfit, self.outfit)

    def test_a_piece_she_chose_is_shown_until_she_says_off(self) -> None:
        self.assertIn("You begin showcasing", self.telnet(self.seren, "showcase Gown"))
        self.assertIn("the piece", self.telnet(self.seren, "showcase"))
        showing = record_showcase_showing(self.sheet, scene=None, roll_success=True)
        self.assertEqual(
            (showing.statement_item, showing.statement_outfit), (self.pieces["Gown"], None)
        )
        self.assertIn("the Funeral Best ensemble", self.telnet(self.seren, "showcase/off"))
        showing = record_showcase_showing(self.sheet, scene=None, roll_success=True)
        self.assertEqual(showing.statement_outfit, self.outfit)

    def test_a_chosen_piece_she_no_longer_has_gives_way_to_her_outfit(self) -> None:
        self.telnet(self.seren, "showcase Gown")
        destroy_consumed_item_instance(self.pieces["Gown"], preserve=True, note="Burned.")
        self.assertIn("the Funeral Best ensemble", self.telnet(self.seren, "showcase"))
        showing = record_showcase_showing(self.sheet, scene=None, roll_success=True)
        self.assertEqual(showing.statement_outfit, self.outfit)

    def test_spent_cachet_comes_back_one_a_week(self) -> None:
        for left in (2, 1, 0):
            self.assertIsNotNone(
                record_showcase_showing(self.sheet, scene=None, roll_success=False)
            )
            self.assertIn(f"Cachet: {left}.", self.telnet(self.seren, "showcase"))
        self.assertIsNone(record_showcase_showing(self.sheet, scene=None, roll_success=False))
        for restored in (1, 2, 3, 3):
            settle_fashion_showings()
            self.assertIn(f"Cachet: {restored}.", self.telnet(self.seren, "showcase"))

    def test_claws_are_not_saved_with_an_outfit(self) -> None:
        claws = claws_on(self.sheet)
        self.assertTrue(worn_by(self.seren, claws))
        self.telnet(self.seren, "outfit save Cedar Wardrobe as Clawed")
        self.assertEqual(self._pieces_of(Outfit.objects.get(name="Clawed")), set(PIECES))

    @tag("regression")
    def test_a_coat_over_it_hides_its_acclaim_until_she_opens_it(self) -> None:
        """Regression for #6160. Opening the coat left her prestige as it was with it closed."""
        self._show_it_off(engaged=3)
        in_sight = self._prestige()
        coat = held_item(self.seren, "Coat")
        for region in PIECES.values():
            TemplateSlotFactory(
                template=coat.template, body_region=region, equipment_layer=EquipmentLayer.OUTER
            )
        coat.template.__dict__.pop("cached_slots", None)
        self.telnet(self.seren, "wear Coat")
        self.assertLessEqual(self._prestige(), in_sight - 2 * self.outfit.acclaim)
        for name in PIECES:
            self.telnet(self.seren, f"show {name}")
        self.assertGreaterEqual(self._prestige(), in_sight)

    def test_a_deleted_outfit_stakes_nothing(self) -> None:
        self.telnet(self.seren, "outfit delete Funeral Best")
        self.assertFalse(Outfit.objects.filter(name="Funeral Best").exists())
        self.assertIsNone(record_showcase_showing(self.sheet, scene=None, roll_success=True))

    def test_a_wardrobe_broken_up_leaves_its_outfits_wearable(self) -> None:
        self.telnet(self.seren, "outfit undress")
        destroy_consumed_item_instance(self.outfit.wardrobe, preserve=True, note="Broken up.")
        self.telnet(self.seren, "outfit wear Funeral Best")
        self.assertTrue(worn_by(self.seren, self.pieces["Gown"]))

    @tag("regression")
    def test_an_outfit_outlives_its_wardrobe(self) -> None:
        """Regression for #6160. Its outfits were deleted along with a wardrobe."""
        self._show_it_off()
        self.telnet(self.seren, "outfit undress")
        hard_delete_item_instance(self.outfit.wardrobe)
        self.outfit = Outfit.objects.get(pk=self.outfit.pk)
        self.assertIsNone(self.outfit.wardrobe)
        self.telnet(self.seren, "outfit wear Funeral Best")
        self.assertTrue(worn_by(self.seren, self.pieces["Gown"]))

    def test_prestige_follows_the_face_she_shows(self) -> None:
        grant_outfit_acclaim(self.outfit, 10)
        worn = self._prestige()
        self.assertGreater(worn, 0)
        self.telnet(self.seren, "persona create The Grey Widow")
        mask = Persona.objects.get(name="The Grey Widow")

        def shown() -> tuple[int, int]:
            """The prestige from clothes that the renown page gives each of her faces."""
            faces = (self.sheet.primary_persona, mask)
            pages = [self.api_as(self.seren).get(RENOWN.format(face.pk)) for face in faces]
            return tuple(page.json()["prestige"]["items"] for page in pages)

        self.telnet(self.seren, "persona The Grey Widow")
        self.assertEqual(shown(), (0, worn))
        self.telnet(self.seren, "persona Seren")
        self.assertEqual(shown(), (worn, 0))


class TheGalleryJudgesHer(_SerensOutfit):
    """Seren presents the outfit at an event, and the guests judge it."""

    def setUp(self) -> None:
        super().setUp()
        target = ModifierTargetFactory(name=FASHION_PRESENTATION_MODIFIER_TARGET_NAME)
        target.target_check_type = CheckTypeFactory(name=FASHION_PRESENTATION_CHECK_TYPE_NAME)
        target.save(update_fields=["target_check_type"])
        self.event = EventFactory(name="The Ashen Ball", host_society=SocietyFactory())
        self.ok = CheckOutcomeFactory(name="Ok", success_level=1)

    def _present(self) -> FashionPresentation:
        with force_check_outcome(self.ok):
            self.telnet(self.seren, "outfit present The Ashen Ball")
        return FashionPresentation.objects.latest("pk")

    def _judged_by(self, names: list[str], presentation: FashionPresentation) -> int:
        for name in names:
            judge = self.make_player(name, room=self.hall)
            self.web(judge, "judge_presentation", presentation_id=presentation.pk)
        self.outfit.refresh_from_db()
        return self.outfit.acclaim

    def _accent_points(self) -> int:
        """What her accents add to the roll when she presents the outfit."""
        roll = fashion_presentation.perform_check_with_modifiers
        with patch.object(
            fashion_presentation, "perform_check_with_modifiers", side_effect=roll
        ) as rolled:
            self._present()
        contributions = rolled.call_args.kwargs["extra_contributions"]
        return sum(row.value for row in contributions if row.source_label == "Accents")

    def test_acclaim_strengthens_each_accent_once_when_she_presents_it(self) -> None:
        # At level 1 a rank is 8 points, so one rung is 1 point and 5 rungs are 4.
        seed_check_level_baselines()
        subtle = AccentLevel.objects.get(level=1)
        ItemAccent.objects.create(
            item_instance=self.pieces["Gloves"], target=self.menace, level=subtle
        )
        self.pieces["Gloves"].__dict__.pop("cached_item_accents", None)
        self.assertEqual(self._accent_points(), 2)
        grant_outfit_acclaim(self.outfit, 200)
        self.assertEqual(self._accent_points(), 2 + 4)

    def test_an_event_gives_an_outfit_two_acclaim_at_most(self) -> None:
        first = self._present()
        self.assertEqual(first.outfit, self.outfit)
        self.assertEqual(self._judged_by(["Ada"], first), 1)
        self.assertEqual(self._judged_by(["Bren"], first), 1)
        self.assertEqual(self._judged_by(["Cass"], first), 2)
        self.assertEqual(self._judged_by(["Dov"], first), 2)
        self.assertEqual(self._judged_by(["Eda", "Finn", "Gale"], self._present()), 2)

    def test_she_presents_the_outfit_she_is_wearing(self) -> None:
        self.assertEqual(self._present().outfit, self.outfit)
        self.telnet(self.seren, "outfit undress")
        self.assertIsNone(self._present().outfit)
